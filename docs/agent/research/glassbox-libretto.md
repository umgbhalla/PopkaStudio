# Glassbox and Libretto: patterns for the watch voice agent's backend

I read both repos and ran none of their code, and no API calls were made. The keys in `../durelo` were neither needed nor read for this step, so $0 of the $50 budget is spent.

Clones (shallow, untrusted, under `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/`):
- `glassbox` is at commit `6ba8e4c` (2026-06-15). It is about 39k lines of Python in `glassbox/`.
- `libretto` is at commit `b51b733` (2026-11-14). `cashew-labs/libretto` clones fine, but `packages/browser-tools/package.json` names `saffron-health/libretto` as the canonical repo, and the README credits Saffron Health.

## Licences
- **glassbox: MIT**, "Copyright (c) 2026 yoyicue" (`LICENSE`). Heavy icon detectors are AGPL. They are deliberately kept out of the repo as git-ignored drop-ins under `glassbox/cognition/icon_backends/` (README "Pluggable seams" and `.gitignore`), which keeps the core MIT-clean. Don't pull those in.
- **libretto: MIT**, "Copyright (c) 2026 Libretto contributors" (root `LICENSE` and `packages/libretto/LICENSE`). `libretto-browser-tools` v0.1.2 is MIT (`package.json`).
- The libretto CLI sends telemetry by default (`packages/libretto/src/cli/core/telemetry.ts`). `LIBRETTO_TELEMETRY_DISABLED=1` or `DO_NOT_TRACK=1` turns it off.
- MIT lets us copy patterns and code as long as we keep the copyright notice.

---

## 1. Glassbox: controlling an iPhone/iPad from outside the device

**Setup.** The phone's screen comes in over HDMI to a Luckfox PicoKVM. Input goes back as USB HID: absolute mouse, keyboard and wheel. There is no code on the device, no WebDriverAgent/XCUITest, no jailbreak (README, "Why this approach"). The iPhone needs AssistiveTouch so a pointer works; iPadOS uses its native USB pointer. Everything runs on a Mac.

### Pipeline (README "Architecture"; seams in `glassbox/boundaries.py`, contract v2)
`frame → Perception → Cognition → Action → Effector → device`, with Verification and Screen memory (UTG) closing the loop.

| Stage | Where | What it does |
|---|---|---|
| Perception | `glassbox/perception/` (`source.py`, `stable.py`, `letterbox.py`, `picokvm_source.py`) | Pulls frames, crops off the HDMI letterbox, and waits for a stable frame. `picokvm_source.py` reads the H.264 `GET /video/stream` continuously "like a browser". Their 2026-06-15 root-cause note says stalls happened when they didn't. |
| Cognition | `glassbox/cognition/` | Apple Vision OCR with temporal voting (`ocr_vote.py`), set-of-marks (`som.py`), icon detection, and an optional VLM (Moonshot/Kimi via an Anthropic-compatible client, `vlm_kimi.py`). Output is a `Scene` of elements with a box, type, text, `suggested_actions` and `intent_label`. |
| Action | `glassbox/action/` (`orchestrator.py` is 3,889 lines; also `semantic_plan.py`, `recovery.py`, `stuck.py`) | Turns an intent into actuations, with retry budgets, recovery seeds and stuck detection. |
| Effector | `glassbox/effector.py` (`Effector` Protocol L265–306) and `glassbox/effectors/picokvm/` | Each backend declares a `BackendCapabilities` (L168: coordinate space, `scroll_strategy` wheel/drag/unsupported, validated flags). It also has a `preflight()`. |
| Verification | `glassbox/verification/` | Checks the semantic effect of an action, not the transport ACK (below). |
| Memory | `glassbox/memory/` | A UI Transition Graph (UTG) (below). |
| Observability | `glassbox/obs/` | A recorder (`events.jsonl`), replay, and VLM/OCR caches. |

Backends are plugged in as Python entry points (`pyproject.toml` L52–91): frame sources, effectors, OCR, VLM, verifiers, platforms, crawl policies.

### HID protocol to the PicoKVM (`glassbox/effectors/picokvm/rpc.py`, `effector.py`)
- Every call is JSON-RPC 2.0 over HTTP: `POST {base}/api/rpc` with header `X-Session-ID`. Auth is optional, via `POST /auth/login-local`, which returns an `authToken` cookie (rpc.py L60–90). A 401 triggers one re-login; a session-invalidated error triggers one session refresh. Timeouts are 3 s with 1 retry (`config.py` L26–28).
- Methods:
  - `absMouseReport {x, y, buttons}`, with coordinates on 0..32767 (`abs_logical_max`, config L38). Frame pixels are mapped through a calibrated linear fit: `_point_to_logical`, effector.py ~L505.
  - `keyboardReport {modifier, keys:[usage]}`, always followed by an empty release report.
  - `wheelReport {wheelY: ±1}`, ticks then `{wheelY:0}`.
  - `ping`.
- A tap is: move, wait at least 250 ms (`click_move_settle_ms`, config L103–107), press for 100 ms, release. A long press needs at least 1,500 ms.
- Home is Cmd+H (`_MOD_META_LEFT=0x08`, `_KEY_H=0x0B`), sent twice (effector.py L892–903). Back is Cmd+[. Both are gated behind `keyboard_home_enabled`/`keyboard_back_enabled` because iOS sometimes accepts the HID and ignores it.
- `reset_hid_state()` releases any latched keys or buttons after an error.
- Their own measurements on input reliability (`docs/design/computer_use_success_rate.md` §"Where success rate leaks", item 2):
  - "HID pointer is not a touch digitizer": home-indicator swipes get missed, and `Cmd-H` is "accepted by the device but ignored by iOS".
  - Reliability ranking (rule 6): `tap > AssistiveTouch menu > keyboard combo > HID gesture/wheel`.
  - The wheel does work on iPadOS after a UDC bounce, with ≥30 min activation lifetime (`docs/reference/picokvm_ipad_wheel.md`).

### Screen-graph memory (`docs/design/screen_memory.md`, `glassbox/memory/`)
- **Data model** (`schema.py`, UTG schema v2): `UTG{bundle_id, app_version, nodes{screen_id→ScreenNode}, edges[ScreenEdge]}`.
  - A node stores the remembered elements: key, smoothed box, `volatile`, `visit_count`, `present`/`missing_count`.
  - An edge stores `(from_id, action_op, element_key, to_id)` plus `count`, `success_count`, `no_progress_count`, `overshoot_count`, `success_rate` and `last_outcome`.
- **Screen identity is structural, not a pixel hash** (`signature.py`):
  - `stable_texts` is the normalized text with status bar and volatile items (list rows, clocks, counts) removed.
  - `type_histogram` counts element types.
  - `phash` is a 64-bit dhash.
  - `similarity = 0.55·Jaccard(texts) + 0.30·hist + 0.15·hamming`, or `0.65/0.35` when there is no phash. The same-screen threshold is `0.82` (L23, L104–119).
- **API** (`graph.py`): `observe(scene, last_action)` builds the graph passively after every perceive. Also `recognize`, `locate(screen_id, element_key)`, `expected_elements`, `path(from,to)` (BFS), and `path_to_page`.
- **Build modes:** online during runs, or offline with `build_from_recording(run_dir)` from saved `events.jsonl`.
- **Persistence:** one JSON file per app and version under `memory/utg/<bundle_id>.json`. A version change means a cold start.
- **Honesty note:** cross-run warm-start navigation **is still off by default** because there is "no task-level benefit evidence yet" (screen_memory.md header). The README says `goto()` tries the memory path first for page-id-shaped labels.
- **Rule:** remembered positions are only a prior. Always act on the current frame (§4).

### Checking the semantic result (`verification/verifiers.py`, `registry.py`, `diff.py`)
- `VerifierInput` carries: the action, the before scene (`before_requested`/`before_command`), a list of after scenes, a frame diff (ratio and bbox), a scene diff, the command result, a risk entry and the platform.
- `SemanticOutcome` carries: status `succeeded|failed|unknown`, confidence, matched/missing evidence, the frame/scene id that matched, `deterministic`, `retry_allowed`, `disqualifying_state`, and a verifier version and hash.
- **Disqualifying states are checked first** (L84–186, `detect_disqualifying_state`): power-off/SOS, lock screen, permission prompts, app crash, unexpected Home. These stop the action. They never trigger auto-recovery (success_rate.md rule 4).
- Verifiers are chosen per action, highest priority first, and can be overridden per call through `metadata.verifier` or `policy_action` (registry.py L60–72). Built-ins: `scene_progressed`, `tap_target_effect`, `navigation_back`, `foreground_app`, `text_inserted`, `ios_home_screen`, `ios_control_center`, …
- **Key policy** (`docs/design/public_api.md`, "Semantic Status"):
  - `ActionOutcome.ok` only means the transport succeeded; `semantic_status` is the result to trust.
  - A frame-only pixel change gives `unknown`, not success, unless the caller passed `expect_visible`/`expect_page` and it matched.
  - `compute_frame_diff` returns `None` when the before/after shapes differ, i.e. a garbled decode (diff.py L76–90, "CUQ-1.7").
- **Stuck-loop detector** (`action/stuck.py`): N=3 near-identical (signature, failure reason) pairs trigger `recover_to_home_then_renavigate`. Near-identical uses the same 0.82 similarity, because OCR jitter breaks exact equality.

### MCP and agent surface (`glassbox/mcp/server.py`, `ai.py`, `ai_session.py`)
- It is a hand-rolled stdio JSON-RPC MCP with no SDK, protocol `2024-11-05`.
- **8 tools**, and the list includes discovery tools: `tool_search`, `describe_tool`, `observe_summary`, `explore(goal, max_steps=12)`, `execute_task(task_id)` (pre-registered scripts), `run_script` (**off by default**; needs `--allow-run-script`), `get_artifact`, `list_runs`.
- **Auth on every call:** `auth_token`, `session_id` and `client_id` are required arguments. The token is compared with `secrets.compare_digest`. A missing token is generated into a 0600 file.
- Every call is written to an audit log (`mcp_audit.jsonl`). Artifact reads are confined to the run directory: no `..`, no hidden files, no symlinks (L470–490).
- `run_script` runs in a child process with a scrubbed env. Variables containing PASSWORD/TOKEN are dropped. The README says outright that this is not a sandbox.
- `observation_payload()` (`ai.py` L87–127) is the shared wire format for the JSONL session and MCP:
  - top level: summary, page_id, scene_type, visible_texts, actions, can_scroll, viewport;
  - per element: id, type, text, box/center, confidence, suggested_actions, preferred_tap_point.
- Author-mode facade `ai-api-v1` (`public_api.md`): `observe`, `tap(text)`, `tap_xy`, `swipe_xy`, `launch_app`, `goto`, `back`, `home`, `scroll(until=)`, `expect_visible`, `expect_page`, `explore`, `save_path_as`, `save_report`. Its guidance is to use text-targeted actions first and raw coordinates only as an escape hatch.
- **Lessons they wrote down** (success_rate.md): measure success rate before optimizing; treat `unknown` as failure; give each semantic action an ordered list of strategies (for example, `home()` tries keyboard, then the AssistiveTouch menu, then a drag on the home indicator) instead of retrying the same action; always have a known anchor (Home) to recover to.

## 2. Libretto: browser control for agents (`packages/browser-tools`)

### Six tools in total (`src/create-browser-tools.ts`)
`browser_open`, `browser_connect`, `browser_exec`, `browser_snapshot`, `browser_status`, `browser_close`. The same tool objects are adapted to AI SDK, Pi, MCP and the CLI (`src/adapters/*`).

- **Uniform return envelope** (`src/tool.ts`):
  - `{ok:true, ...payload}`, or `{ok:false, error, stdout?, stderr?}` for errors the model can fix;
  - host failures throw;
  - error strings say what to call next. For example, a bad session gives "Call browser_open to get a session ID…" (`tools/snapshot.ts`, `tools/exec.ts`).
- **`browser_snapshot {sessionId, screenshot?, pageId?}`** (`tools/snapshot.ts`):
  - waits for the page to be stable, then captures the CDP accessibility tree and renders it as compact pseudo-XML with `ref="lN"` handles (refs are assigned in `capture-snapshot.ts` L604–612);
  - the screenshot is opt-in;
  - the AI SDK adapter sends the text tree, plus the image only if one was asked for (`adapters/ai-sdk/snapshot-to-model-output.ts`).
- **Snapshot compression** (`render-snapshot.ts` L9–14, L16–123):
  - `MAX_CHILDREN_PER_PARENT=4` and `MAX_LABEL_CHARS=140`;
  - wrapper roles are flattened or skipped, and single-child chains are folded;
  - interactive roles (button, link, textbox, switch, slider…) and their states (checked, disabled, expanded, value…) are kept;
  - truncated children become one summary line: `[Truncated N more elements. Text snippet: "…". Interactive elements: …]` (L227–243). The model still sees what it could act on.
- **`browser_exec {sessionId, code, pageId?, diffSnapshot?, timeoutMs?}`** (`tools/exec.ts`, `exec/exec-engine.ts`):
  - the model writes the body of a Playwright async function, TypeScript allowed, stripped with sucrase;
  - nothing persists between calls ("the browser itself is the only state");
  - stdout/stderr are captured, with a 10 s default timeout;
  - with `diffSnapshot:true` it snapshots before, runs, waits for stability, snapshots after, and returns `snapshotDiff`. This is the **act + verify in one call** pattern.
  - I found no code that turns a `ref` into a locator: the model writes its own `getByRole` and similar locators, and refs serve for orientation, scoping (`scopeSnapshotToRef`) and diffing.
- **Snapshot diff** (`snapshot/diff-snapshots.ts`):
  - it is structural: a page-level change on title or URL, then per-frame and per-node added/removed/modified, matched by `ref` or position;
  - `ref` itself is ignored as a low-signal attribute (L15) and hrefs are normalized;
  - capped at 4 changed children per parent, and empty when nothing changed.
- **Stability wait** (`wait-for-page-stable.ts` L3–6): wait for `domcontentloaded` and `load`, then for mutations to go idle for 400 ms, at least 800 ms total, 10 s maximum.
- **Domain policy** (`domain-policy.ts`): allow/block lists with `*.` wildcards. A violation throws `DomainPolicyRestricted`, which carries the policy and the attempted URL. The code states it is "not a sandbox for browser_exec".
- **Provider abstraction** (`src/provider.ts`): every provider reduces to `createSession() → {sessionId, cdpEndpoint, liveViewUrl?, recordingUrl?}` plus `closeSession()`.
  - Implementations: local, Browserbase, Kernel, Steel, Browser Use, Libretto Cloud (`src/providers/`).
  - Auth profiles (persisted sign-in state) are a capability flag (`supportsAuthProfiles`).
  - The model provider is a separate concern: `"provider/model-id"` strings (`packages/libretto/src/cli/core/resolve-model.ts`, supporting anthropic/openai/google/vertex/openrouter through the AI SDK).
- **Fallback when code fails** (`packages/libretto/src/runtime/recovery/`): `attemptWithRecovery(fn)` runs a vision agent on failure, which looks at a screenshot and returns a typed `BrowserAction` (click, type, keypress, scroll…), for at most 3 steps (`DEFAULT_RECOVERY_MAX_STEPS=3`, agent.ts L382–384). It then retries `fn` once.
- **Measured results** (`benchmarks/RESULTS.md`, 26 live sites):
  - Kernel run, 2026-07-29: **23/26 passed, $2.78 total, 1.59M tokens, 239 tool calls, 88.6 s average**. The three failures were anti-bot.
  - Agents opted into `diffSnapshot` on only 15 of 137 exec calls: the diff is useful but optional.

---

## 3. Patterns to copy, whatever the effector

1. **Observe → act → verify, with verification built into the act tool.** Each action takes an optional expectation (`expect_visible`/`expect_page` in glassbox; `diffSnapshot` in libretto) and returns `{transport_ok, semantic_status, diff, evidence}`. Never report "done" on a transport ACK or a pixel change alone; `unknown` means re-observe.
2. **Small tool surface plus a code or task escape hatch.** About six tools: observe/snapshot, act (structured), exec/task (powerful and gated), status, open/close. Errors name the next tool to call. Glassbox's `tool_search`/`describe_tool` loads schemas lazily, which keeps the prompt small.
3. **Compact text first, image on request.** A pruned tree with element ids, caps per parent, truncation summaries that keep the interactive elements, and labels of at most 140 characters. Screenshots go to the model only when asked for, which matters for cost on the $50 budget.
4. **Screen identity by structure.** Hash the stable texts plus an element-type histogram, use a similarity threshold (about 0.82), and leave out volatile regions. The same signature drives the stuck detector (3 repeats triggers recovery to a known anchor) and graph memory.
5. **A graph memory of transitions, used as a prior.** Edges carry success counts and rates. `path()` replans routes to screens already reached, and a mismatch between expected and actual transition counts as a failure. It is keyed by app and version. Glassbox itself couldn't yet show a task-level win from it, so ship it only after a success-rate harness exists.
6. **Capability-declaring effectors.** `capabilities()` and `preflight()` per backend (wheel validated? home works?). The planner picks one strategy after another from an ordered list.
7. **Stop at safety states before any recovery.** Lock screen, permission dialog, payment or power-off: stop and ask the user by voice, never auto-continue.
8. **Session-scoped auth plus an audit log.** A token on every call, session/client ownership of artifacts, a JSONL audit, and arbitrary code off by default.
9. **Provider seams.** A session is just an endpoint, plus capability flags. Keep the LLM provider/model string separate.

## Recommendations for us

- **Backend (Cloudflare Worker + Durable Object per paired watch):** copy libretto's envelope and about six tools almost verbatim, renamed for our domain:
  - `phone_observe {screenshot?}`
  - `phone_act {action, target_id|text, expect?}`, returning `{ok, semantic_status, diff}`
  - `phone_task {task_id}` for vetted macros
  - `phone_status`
  - `say {text}` (watch TTS)
  - `watch_cmd` (local watch actions)
  
  Leave out raw code exec at first, as glassbox does.
- **Verification policy, day one:** every `phone_act` returns a before/after text diff, in libretto's structural-diff style, capped at 4 per parent. Disqualifying states (lock, permission, payment, crash) end the turn with a spoken question. Treat `unknown` as not done, so the agent never says "done" unless verified. This matters more on a voice UI because the user can't see the phone.
- **Cost control (claude-sonnet-5-5, effort low):** a text tree by default, screenshots only on demand or on a verify failure, a cap of about 12 steps per goal (glassbox `explore` default), and a 3-repeat stuck detector. Libretto's measured $2.78 across 26 tasks (GPT-5.6 Sol, not Sonnet) suggests the $50 budget covers a few hundred agent turns if screenshots stay opt-in.
- **Choosing the effector:**
  - Variant (c), glassbox-style PicoKVM, needs HDMI capture hardware. The iPhone also needs a USB-C video adapter, and the rig is tethered to a desk, which doesn't fit a wrist front-end.
  - Variant (b), the watch as BLE HID through AssistiveTouch, faces the same input-reliability problems glassbox documents (no touch digitizer, Cmd-H ignored, the 250 ms settle before a click) but *without* a screen feed: we would act blind unless the iPhone streams its screen somewhere.
  - So whatever runs the loop needs an observation channel. Variant (a), an on-phone app with an accessibility tree (like poki), gives libretto-style snapshots directly. If we go with (b), borrow glassbox's ordered-strategy ladder, `reset_hid_state` after errors, and the Voice Control "Show Names/Numbers" overlay idea (`docs/design/glassbox_a11y_channels.md`) for semantic labels through OCR.
- **Firmware side (ESP32):** keep the watch thin: mic capture, speaker output, a pairing token, and at most a BLE HID report sender. All perception, memory and verification stay in the backend. If we add a HID effector, mirror PicoKVM's protocol semantics: absolute coordinates on 0..32767, an explicit release report after every press, and preflight/capabilities.
- **Later, not now:** a UTG-style graph memory per iPhone app (signature plus an edge success rate). Start by logging `events.jsonl`-style traces from day one so the graph can be built offline later, as glassbox's `build_from_recording` does.
- **Licensing:** both repos are MIT, so we can lift `diff-snapshots.ts`/`render-snapshot.ts` logic or `signature.py` with the notice kept. Avoid glassbox's AGPL icon backends, and turn off libretto telemetry if we ever run its CLI.