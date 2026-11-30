# Driving a USB iPhone with no app: what the control repos teach agent3

Written 2026-11-30. I read the local clones in `/Users/zeus/hub/iphone-agents` and executed nothing from them. The iPhone was not touched.

Target setup: iPhone 16 Pro, iOS 27.2 (24B119), Developer Mode plus DDI, USB to a Mac. The model is `claude-sonnet-5-5` at effort low. The client is `agent/iphone/agent3.py`, which drives Poki's MCP (`run_code`, `batch_commands`, `list_elements`, `take_screenshot`) and then runs a second-model verifier.

Commits read: poki 1772435, ipb 8c227a1, iphone-use-flows b1d1c0c, XDeviceBridge 181c0cb, inner-coordinates b04bb2e. The other clones were read at whatever revision was already on disk.

Citations are `repo/path:line`, relative to `/Users/zeus/hub/iphone-agents`. "Ours" means `PopkaStudio/agent/iphone`.

## 0. Verdict

1. **Keep Poki as the hands and eyes.** Among the no-app stacks it is the only one with all of these together:
   - an AX tree with frames and no iOS pin;
   - paste with the clipboard restored;
   - a JS program sandbox;
   - delivery receipts that are never re-sent.

   ipb is faster on the tree read but refuses anything other than iOS `27.*` with AX API 26. actell is pinned to build 24A437, so it would refuse our 24B119. iphone-use and Mobile Next install an app on the phone.
2. **The next wins are in agent3, not the transport.** Last run cost $0.31: 142,794 uncached input tokens against 31,330 cache reads (`runs/code-20261130-185801/run.json`). Five changes account for most of that:
   - caching the conversation incrementally;
   - not rewriting old messages;
   - compact `run_code` receipts;
   - an exact API sheet in the prompt;
   - a no-model flow replay.

   Together they should bring a repeat task from ~$0.31 / 199 s to ~$0.00–0.02 / ~15–30 s, and a first-time task to roughly $0.06–0.10.

## 1. Who does what (no-app relevance)

| Repo | Phone side | Observation | Input | Licence | Usable for us |
|---|---|---|---|---|---|
| **poki** | nothing (DDI services) | `remoteAXService` over DTX, frames | UniversalHID + DisplayService gate, paste | AGPL-3.0 | **yes, run beside** |
| **ipb** | nothing | same service, one batched DTX request (attr 52) | HID; text = devicectl clipboard + Cmd-V | MIT | yes, ideas and code; pinned to iOS 27.*, AX API 26 |
| pymobiledevice3 | nothing | `...remoteserver` focus walk, **no frames** | `touch_session` + media stream | **GPL-3.0+** | what `session.py` imports today |
| go-ios | nothing | `remoteserver`, no frames on device | UniversalHID 257, Indigo digitizer with edge | MIT | library ideas |
| XDeviceBridge | nothing | screenshots, 60 fps HEVC, **no AX** | HID, ASCII typing only | LGPL-3.0 | protocol notes |
| actell | **app on phone** (VPN loopback) | video frames → JPEG; AX pinned to 24A437 | HID + paste | GPL-3.0 | ideas only |
| iphone-use | **XCTest runner app** | XCAX snapshot, 0.08–0.135 s | synthesized keystrokes | PolyForm Shield | ideas only (do not copy) |
| iphone-use-flows | — | — | flow JSON | MIT | **format + data reusable** |
| esp32-iphone-agent | app or AssistiveTouch | mirrored video | BLE/USB HID mouse | MIT (+GPL fw) | no |
| inner-coordinates | macOS iPhone Mirroring | screenshots | cliclick on the mirror window | MIT | replay idea only |
| cua-driver | macOS/Linux/Win; no iOS | AX tree + screenshot, `since:` diffs | element/pixel ladder | MIT | **API design to copy** |
| libretto | browser | CDP AX snapshot + diff | `browser_exec` | MIT | snapshot-diff and codegen ideas |
| glassbox | HDMI capture + PicoKVM | screenshots | HID via KVM | MIT | screen-graph idea |

Sources:
- iphone-use installs a runner (`iphone-use/docs/guide.md:13-17,70-76`, `skills/iphone-use/SKILL.md:8-11`).
- actell runs on the phone (`actell/coredevice/README.md:3`).
- cua lists no iOS support (`cua/docs/content/docs/cua-driver/reference/mcp-tools/index.mdx:56-228`).
- inner-coordinates goes through Mirroring (`inner-coordinates/README.md:7,35-36`).
- Mobile Next MCP is WDA-based (`esp32-iphone-agent/README.md:375`).

Among the "real iPhone, nothing installed" entries on the Awesome-CUA list, the only ones with an AX path are ipb (`Awesome-CUA/docs/environments/ios.md:116`), pymobiledevice3 (`:131`) and XDeviceBridge (`:140`, which has no AX).

## 2. Observation

### 2.1 Accessibility tree with frames

| | Service / protocol | Frames | Latency | Pinning |
|---|---|---|---|---|
| poki | `com.apple.accessibility.axAuditDaemon.remoteAXService` via RSD over a userspace CoreDeviceProxy tunnel; DTX; `clientNeedsAccessibility:true` subscription (`poki/native/bridge/src/ax.rs:77-101`; `main.rs:621-638`) | AX attr 21 = frame, attr 1 = activation point (`ax.rs:366-379`) | full tree 1106–1218 ms after subscribe; 10 of 12 empty during keyboard animation, fixed by resubscribing every 2 s (`poki/NATIVE.md:74`; `ax.rs:28,48-67`) | **none**; claims iOS 18+ (`poki/README.md:78`) |
| ipb | same service; one type-2 request for attr 52 with native attrs `[2001…3003]`, maxDepth 48, maxChildren 512 (`ipb/Sources/ipb_ax.py:22,36-41,603`) | in the batch reply | **481 ms vs 1578 ms** for a per-element walk (`ipb/docs/ax-deep-snapshot.md:101-102`); 3 s per request (`ipb_ax.py:502`) | rejects iOS ≠ 27.* (`ipb_ax.py:1248`) and AX API ≠ 26 (`:488`) |
| actell | same service, raw DTX, 512 nodes / depth 32 (`actell/coredevice/rust/src/ax_snapshot.rs:11-12`) | yes | none published | **iOS 27.0 / 24A437 / AX 26 only** (`actell/coredevice/docs/ACCESSIBILITY.md:18`) |
| pymobiledevice3 | `...remoteserver(.shim.remote)` (`pymobiledevice3/services/accessibilityaudit.py:338-339`) | **no**; a VoiceOver-style focus walk at 1 s per event (`:757-810`) | O(n) seconds | none |
| go-ios | `remoteserver` via lockdown (`go-ios/ios/accessibility/accessibility.go:10-15`) | **no** on device (`ax_audit.go:11-29`) | — | tested on iOS 14–18 |

**Takeaway.** The fastest no-app tree is ipb's single batched attr-52 request at ~0.5 s. Poki's subscription takes ~1.1 s. Porting ipb's MIT request shape into Poki or into our own reader would save ~0.6 s per read. That is worth an upstream issue to Poki, not a fork.

### 2.2 Screenshots

| Path | Cost |
|---|---|
| `screencaptureservice` `capturescreenshot` → PNG | 450–900 ms (`XDeviceBridge/docs/coredevice.md:337-338`); 0.32 s in our held session (README.md:24) |
| devicectl screenshot | ~1.4 s (`ipb/docs/video-stream.md:63`) |
| DisplayService HEVC stream | 46–61 fps; command to visible change ≈ 256 ms (`ipb/docs/video-stream.md:336`; `XDeviceBridge/docs/VALIDATION.md:692-699`) |
| Poki `take_screenshot` | JPEG q90 at `max_width` (`poki/src/device.mjs:570-577`); the cua profile uses 300 px q60 (`poki/src/cua.mjs:40,122`) |
| iphone-use | `max_side=1200` ≈ 0.9k image tokens vs ~1.5k full (`iphone-use/docs/agent-reference.md:389`) |

A 300 px JPEG costs only ~150–250 tokens, but images in history break caching (§6). The rule should be: attach no images by default, and only on request.

### 2.3 Change and settle detection

| Repo | Rule |
|---|---|
| poki | `settleMs=600` after input; "stable" = two identical AX signatures within 2500 ms, polled every 100 ms; an "unchanged" result is confirmed again at +700 ms (`poki/src/device.mjs:33,443-446`; `interaction.mjs:10,245-253,337-347`). Signature = foreground + type/label/value/focus/selected/enabled/frame (`device.mjs:363-366`). Every tap reports `screen_change: changed/unchanged/unknown` (`poki/src/data/tools.json:178`). |
| iphone-use | on-phone grayscale frame diff every 50 ms; quiet = 150 ms, minimum 80 ms, device cap 2.5 s (`iphone-use/crates/server/src/http.rs:16978-17000,16726`) |
| libretto | 400 ms DOM-quiet, minimum 800 ms, 100 ms poll, no pending fetch (`libretto/packages/browser-tools/src/snapshot/wait-for-page-stable.ts:3-6`) |
| cua | `verify_state`: 1–8 AND predicates, `stable_samples=2`, 5 s; `unknown` ≠ success (`cua/docs/content/docs/cua-driver/reference/mcp-tools/apps-windows-and-screen.mdx:583-594`) |

### 2.4 Compaction for the model

| Repo | Format |
|---|---|
| **ours** | `compact()` (agent3.py:60-77): `e12 Button "label = value" [x,y,w,h] *sel`. **Bug: joining label and value with " = " produced `tap_text({text:"Notes = 112 Notes"})` in the last run (run.json turn 11).** It also passes `run_code` JSON through uncompacted. |
| poki | drops off-screen elements, caps at 400 (`poki/src/device.mjs:329-331`); post-action `screen.text` capped at 80 lines (`interaction.mjs:10`); the cua profile drops unlabeled elements and caps at 120 lines (`cua.mjs:40,56-62`) |
| iphone-use | `#N [Kind] "label" id= value=`, labels clipped at 80, ≤200 rows / 32 KiB, decorative rows and SF-symbol names dropped, ids only when ambiguous; after an action, a `+`/`~` delta plus removed/unchanged counts (`iphone-use/crates/mcp/src/compact.rs:27,31-58,83-127,160-230,427-530`) |
| cua | rows `[N]` = token `<snapshot>:N`; `max_elements` 250; `query` filter returns matches plus ancestors; `since:` gives `+`/`~`/`-` only, or "no change; focused is …" (`apps-windows-and-screen.mdx:416-437,420`). **Measured: uncached input 71,088 → 12,251 tokens** (`cua/docs/content/docs/cua-driver/guides/local-models.mdx:63-65`) |
| libretto | tab-indented XML, ≤4 children per parent shown, labels ≤140; diff matched by position → key → fingerprint (`libretto/packages/browser-tools/src/snapshot/render-snapshot.ts:9-14,227-243`; `diff-snapshots.ts:268-327`) |

## 3. Action surface

### 3.1 Targeting

- **Poki.** A ref is `e<N>` and is never reused. **Every input clears all refs, and a ref older than 30 s is refused** with "Element ref is stale…" (`poki/src/device.mjs:126,331,488`; `interaction.mjs:361`). Inside a program, target by text (`tap_text`, `fill({field})`) or re-list after each action.
  - `tap_text` waits 5 s for the target and requires two stable reads (`interaction.mjs:10-13,115-169`).
  - Ambiguous matches are refused without tapping (`tools.json:208`).
- **ipb.** Exact selectors on `identifier/label/value/className`. Before a press it checks the frame-centre hit and re-checks the PID (`ipb/docs/ax-deep-snapshot.md:51-54`). Coordinates are normalised 0..1 (`ipb/Sources/ipb_mcp_adapter.py:36-66`).
- **cua `run_steps`.** `{role,name,nth}` resolved fresh with a 3 s wait; a stale token is retried once only if exactly one element matches (`cua/docs/content/docs/cua-driver/reference/mcp-tools/batch-recording-and-settings.mdx:51,55`).
- **iphone-use.** A stale snapshot token is re-bound by kind + identifier + label + ancestors, or refused with 409 (`iphone-use/docs/agent-reference.md:436-442`). It also refuses occluded targets (`:1089-1091`).

**Use labels in programs. Use refs only for a single immediate tap. Use coordinates last.**

### 3.2 Text entry

| | Method | Notes |
|---|---|---|
| poki `type_text` / `fill` | pasteboardservice (RemoteXPC) snapshot → SET → Cmd-V → AX verify ×3 at 400 ms → restore only if the clipboard still holds our text (`poki/native/bridge/src/pasteboard.rs:21-250,665-682`) | auto-taps "Allow Paste" up to 2 times (`:191-196`); `fill` replaces text and refuses ambiguous fields (`tools.json:643`) |
| ipb | devicectl clipboard + held Cmd-V, ≤4096 characters (`ipb/README.md:310-318`) | does not restore the clipboard |
| actell | paste ≤8192 bytes, ~1.9 s of fixed sleeps (`actell/coredevice/rust/src/lib.rs:732-740`) | overwrites the clipboard |
| pymobiledevice3 / ours `session.type` | HID key per character, ASCII map (`session.py:60-67`) | ASCII only; slow on long text |
| XDeviceBridge | HID typing, US ASCII only (`XDeviceBridge/docs/API.md:487-503`) | |

Paste with verify-and-restore (Poki) is the best of these. Keystroke typing is only for keys and shortcuts.

### 3.3 Scroll, waits, batches, programs

- **`scroll_to(text, direction?, max_scrolls?, container?)`.** Loop: read (AX, then OCR) → scroll ±15% over 350 ms → wait 200 ms. It stops when the text is found or the content stops changing. Default 10 scrolls, hard cap 50 (`poki/src/interaction.mjs:405-447`).
- **`wait_for(text, gone?, timeout_seconds?)`.** Polls every ≤400 ms, default 10 s, maximum 60. `gone` requires a complete read (`interaction.mjs:658-673`).
- **`batch_commands(commands[{tool,arguments}], stop_on_error?, verify?)`.** **Up to 30 steps** (`tools.json:1362-1370`; our README says 20).
  - All steps are validated before any runs. It stops on the first error or on an `unknown` receipt.
  - It pauses when steps follow a tap that changed nothing (`unchanged_step`) and returns `remaining_steps` (`poki/src/batch.mjs:49-106`).
- **`run_code(code, input?, timeout_seconds≤120, max_tool_calls≤60)`.**
  - Runs in a Node `worker_threads` worker (256 MB) with a `node:vm` context; string codegen and wasm are off. Globals: `tools` (a Proxy), `input`, `console`. There are no timers, so `await tools.wait({seconds})` stands in for `sleep` (`poki/src/run-code.mjs:43-53`; `run-code-worker.mjs:2-66`).
  - It returns `{completed_calls, calls[{tool,elapsed_ms,isError,receipt≤2000ch}], logs, result|script_error|stop_reason, next}` and **drops images** (`run-code.mjs:57,98-117`).
  - It stops on `sent===false` or `outcome==='unknown'` (`:101-106`).
  - It is not in the default `tools/list` (`poki/src/tools.mjs:8-14,89-96`), but agent3 calls it by name, so that is fine.
- **cua `run_script`.** QuickJS, 30 s, 100 calls; `app.query/waitFor/verify/click/typeText`. Errors name the script line (`batch-recording-and-settings.mdx:42-98`).
- **cua `run_steps`.** ≤64 steps; per-step `wait_for` and `expect` (≤4 predicates); failures name the phase (`wait_for|find|action|expect`); one diff observation at the end (`:51-73`).
- **libretto `browser_exec`.** No sandbox: `new AsyncFunction(page,…)`, 10 s timeout (`libretto/packages/browser-tools/src/exec/exec-engine.ts:7,46-52,109-118`). It optionally returns `snapshotDiff` (`libretto/packages/browser-tools/src/tools/exec.ts:124-146`).
- **iphone-use batch.** ≤24 steps, a 75 s deadline, and `after_ms` ≤3 s (`iphone-use/crates/mcp/src/server.rs:4156-4171`; `http.rs:11545-11561`). Measured on the same task: median 2.17 s as one batch vs 3.06 s as single calls (`iphone-use/docs/measurements/agent-loop-ab-2026-10-07/README.md:47-51`).

### 3.4 Receipts (sent / not_sent / unknown)

- **Poki.** The bridge has three outcomes (`poki/native/bridge/src/main.rs:168-181,973`; `remote.rs:290-304`; `poki/src/remote.mjs:131,139`):
  - `sent` = the HID report was written; the device does not acknowledge reports.
  - `not_sent` = the failure happened before the service opened.
  - `unknown` = any later exception, or the socket dropped.

  The helper retries only `not_sent` or reads, and only on a fresh tunnel. Rule for us: **`sent` is not "happened"; `unknown` is never re-sent.** The same rule appears in actell (`actell/coredevice/docs/IOS-AGENT-TOOLS.md:20-22,38-44`), iphone-use (`retry_safe`, `agent-reference.md:830-856`), ipb (exit 6, never retried, `ipb/README.md:35-36`) and XDeviceBridge (`XDeviceBridge/README.md:262-263`).
- **cua** adds a semantic layer: `effect: confirmed|partial|unverifiable|suspected_noop|refused`, and only `confirmed` may print ✅ (`cua/libs/cua-driver/docs/action-result-contract.md:17-53`).

## 4. Programs and flows (record once, replay with no model)

| | Unit | Recorded how | Replay | On failure |
|---|---|---|---|---|
| iphone-use flows | JSON v1: `name, app, risk(read_only/navigation/side_effect), inputs{type,description,required}, steps[], verified_on[{device,ios,date,app_version}], app_version_min, outputs` (`iphone-use/crates/mcp/src/flow.rs:24-99`) | browser Flow panel, or `flow draft` from the action trail (taps → locators; typed text → inputs; ≤120 steps, 15 min idle) (`iphone-use/crates/server/src/flows.rs:36-41`; `agent-reference.md:1712-1715`) | `flow run <id>`: no model, no tokens | stops at the first failed step, no internal retries; returns `failed_step` + a diagnosis; hands back to the model (`iphone-use-flows/README.md:80`; `flow.rs:852-856`) |
| iphone-use-flows registry | `<app>/app.json` + `<app>/<flow>.json`, `index.json` with sha256, CI validator, nightly canary (`iphone-use-flows/README.md:39-43,84-93`) | — | — | `side_effect` needs `--confirm` (`:60`) |
| libretto | a generated TypeScript `workflow()` (`libretto/packages/libretto/skills/libretto/references/code-generation-rules.md:9-40`) | written by the agent; the action log is "not a replay trace" (`action-logs.md:3-6`) | `npx libretto run`, no model | LLM recovery ≤3 steps, retried once (`page-fallbacks.ts:208-276`) |
| cua | `run_steps` / `run_script` | `start_recording` writes before/after state per turn | coordinate `replay_trajectory` **deprecated as "blind"** (`batch-recording-and-settings.mdx:200-203`) | — |
| glassbox | screen graph: node = signature, edge = `(from, element_key, op) → to` + success counts (`glassbox/glassbox/memory/schema.py:118-177`) | every action updates the graph | BFS over reliable edges, `tap_text` then stored xy, re-recognise each hop (`glassbox/glassbox/action/recovery.py:152-240`) | falls back to a home anchor; cross-run reuse is **off by default, no evidence it helps** (`glassbox/docs/goals/project_health_snapshot.md:122-123`) |
| inner-coordinates | JSON flowmap of states, buttons [x,y], transitions; a shell script with fixed sleeps (`inner-coordinates/README.md:80-93`; `lib/meituan-order.sh:21-51`) | `lib/record.py` | coordinate replay on the mirror window | patch one coordinate |

**Evidence for replay.** libretto's 27-task benchmark (`libretto/evals/references/public-website-benchmarks.md:286-305`):

| | Pass | Avg time | Cost |
|---|---|---|---|
| Agent building the workflow | 77.8% | 390 s | $22.15 |
| Cached script, no model | 85.2% | 38.5 s | $0 |

That is **~10× faster and free** once the script exists. The source itself calls the comparison apples-to-oranges.

**Computer-Use 2.0 (cua)** is a framing, not a product. The agent you already run owns the task and calls the GUI only when it needs it, moving "between code, APIs, and graphical interfaces within the same task" (`cua/README.md:63`; `cua/blog/computer-use-2-ai-engineer-worlds-fair.md:29,41`). For us this means: use API routes first (`launch_app`, `open_url`, `open_settings`, `set_clipboard`, `get_clipboard`) and use HID only for the remaining GUI work. No speed or success numbers are published for it.

**How to add record/replay to agent3** (iphone-use-flows shape, Poki `run_code` as the body):

```jsonc
// agent/iphone/flows/notes.add-note.json
{"version":1,"name":"notes.add-note","app":"com.apple.mobilenotes","risk":"side_effect",
 "match":["add a note *","new note *"],
 "inputs":{"text":{"type":"string","required":true}},
 "code":"await tools.launch_app({bundle_id:'com.apple.mobilenotes'}); ... return {proof}",
 "expect":[{"tool":"wait_for","arguments":{"text":"{{text}}"}}],
 "verified_on":[{"device":"iPhone17,1","ios":"27.2","build":"24B119","poki":"1772435","date":"2026-11-30"}],
 "stats":{"runs":1,"pass":1}}
```

- **Save.** On a PASS that the verifier agreed with, take the last successful `run_code` program, or the concatenation of the successful programs. Ask the model in one extra cheap call (no images) to turn literal task text into `input.*` parameters. Save only programs with no coordinates, or with coordinates already confirmed by a labeled element.
- **Replay.** `flow = match(task)`, using a glob or exact slug; ambiguous tasks go to Haiku-class matching. Then `mcp.call_tool("run_code", {"code": flow.code, "input": params})`, then the `expect` checks with no model. Skip the verifier model when every expect passes for `read_only` and `navigation` flows. Keep it for `side_effect` flows, text only.
- **Fallback.** On `script_error` or `stop_reason`, start the model loop with the replay receipt and the current screen as the first user message ("flow X failed at call k: …"). Never resume past an `unknown` receipt.
- **Pin.** Store the iOS build and Poki commit. A different build means the flow can still replay, but always gets the verifier.

## 5. Reliability

### 5.1 The media-session gate

**What it is.** `dtuhidd` (DDI) registers `com.apple.coredevice.hid.universalhidservice` / `.indigo` (`ipb/docs/protocol.md:84`). pymobiledevice3 documents that without a running DisplayService media stream, the touch surfaces are `authenticated: NO`, and backboardd drops every injected touch (`pymobiledevice3/pymobiledevice3/remote/core_device/hid_service.py:108-117`). actell's vendored idevice says the same: the event is decoded and logged, then dropped (`actell/coredevice/rust/vendor/idevice/src/services/core_device/hid.rs:3-11`).

**The sources conflict.** XDeviceBridge re-tested on 2026-09-25 and saw touches land with no stream, and in a process that never started one (`XDeviceBridge/docs/coredevice.md:398-424`). That was not on 27.2, so treat it as unverified for us.

**Why audio pauses and the camera/mic are blocked.**
- Poki opens an **audio stream first, then video** (`poki/native/bridge/src/stream.rs:19-22,43-145`). It spoofs `device_type:"Mac17,7"` and `os_version:"25F71"` (`:88-96`). Only the video stream holds the gate (`:115-118`).
- An audio-route change can pause a player (`XDeviceBridge/docs/API.md:628-630`). That matches what we saw: churning sessions paused the music.
- While mirroring runs, camera and mic apps record silence or black. Mirroring refuses to start while the camera or mic is active (error 9022) (`pymobiledevice3/pymobiledevice3/remote/core_device/display_service.py:21-39`). The daemon stops streams on sensor activity (`ipb/docs/video-stream.md:9`). Poki notes that the mic is muted while it sends input (`poki/docs/poki-mcp.md:80`).
- actell requests **video only, no audio session** (`actell/coredevice/swift/Sources/CCoreDeviceBackend/include/coredevice_backend.h:101`).

**Holding and releasing.**
- Poki warms up 1000 ms on open and holds the touch connection 300 ms after each action (`poki/native/bridge/src/main.rs:157,976`).
- It releases after `INPUT_MEDIA_IDLE_TIMEOUT=1 s`, and also after every tool, batch or `run_code` (`poki/native/bridge/src/remote.rs:427-428`; `poki/src/device.mjs:86-97`).
- Stop streams by SSRC on a new connection, never with stopAll (`actell/docs/CONTROL-SESSION-TEARDOWN.md:5-9`; `XDeviceBridge/docs/coredevice.md:92`).
- The device idles a stream out after 20 s without RTCP (`XDeviceBridge/docs/coredevice.md:446`).

**Implication.** One `run_code` holds one session, so the gate opens once per program, not once per tap. That is a further reason to prefer programs. A video-only gate (actell) would probably stop the music pausing, but that is a Poki-side change: file it upstream.

### 5.2 Locked phone

- Nobody's model types a passcode. iphone-use (`agent-reference.md:40`), actell (`actell/ios-app/PhoneAgent/Skills/Builtin/ios-operation/SKILL.md:22`) and esp32 (`esp32-iphone-agent/CHANGELOG.md:193`) all refuse to.
- Poki has an out-of-band unlock skill: the passcode comes from `POKI_IPHONE_PASSCODE` via stdin, with Home 80 ms then 2000 ms, and digit taps held 150 ms / 450 ms apart (`poki/agent/skills/iphone-unlock/SKILL.md:9-13`; `poki/native/bridge/examples/unlock_iphone.rs:393-398`).
- Detection:
  - Poki prompt rule `passcode` → `screen.prompt` (`poki/src/data/interaction.json:585-592`);
  - Poki cua profile: a dark, uniform screenshot means locked (`poki/src/cua.mjs:77-82`);
  - ipb: RemotePairing error 1016 `unlockRequired`, or `devicectl lockState` (`ipb/README.md:487-490`).
- Keep-awake: iphone-use presses F13 every 10 s while active (`iphone-use/crates/server/src/keep_awake.rs:1-34`).
- In our last run the model spent turns 1–7 on a locked phone. It eventually made six coordinate taps at (201,628) in a program (run.json turn 7).

### 5.3 Dropped touches, retries, timing

- **Dropped touches.** Poki measured 3 of 44 and 2 of 70 taps lost when the connection closed immediately, and **0 of 94 with a 300 ms hold** (`poki/NATIVE.md:63-70`). Sub-millisecond taps register as a side-button long press (`XDeviceBridge/docs/coredevice.md:83`). System alert buttons acknowledge a tap but ignore it; use `handle_alert` (`iphone-use/skills/iphone-use/SKILL.md:271-273`).
- **iOS 27.2 trap.** Each tunnel allows one RSD peer UUID. A new UUID re-attaches the device and closes every service port, so use a stable HostID (`XDeviceBridge/docs/coredevice.md:179-182`). Poki's single helper avoids this; mixing in `session.py` alongside it would not.
- **Timing constants:**

| | Tap hold | Swipe | Key | Settle |
|---|---|---|---|---|
| poki | 50 ms (`main.rs:331-333`) | scroll 350 ms; swipe 300 ms | 50 ms chords; keyboard attach 150 ms | 600 ms, stable within 2.5 s |
| ipb | 80 ms + 250 ms (`ipb/Sources/action_sender.m:970-977`) | 12 steps / 300 ms | Power 0.4 s (0.7 s = Siri) | 700 ms |
| pymobiledevice3 | 50 ms | 30 steps / 0.6 s | 0.3 s keyboard attach | 0.5 s gate settle (0.3 s dropped the first touch) (`hid_service.py:150`) |
| XDeviceBridge | 30 ms | 12–20 ms per point | — | — |

## 6. Speed and token cost

| Measure | Number | Source |
|---|---|---|
| Our CLI per action (v1) | ~1.8 s tap / 1.9 s screenshot | ours README.md:24 |
| Our held session | 0.05 s tap / 0.32 s screenshot | ours README.md:24 |
| Poki AX tree | 1.1–1.2 s | `poki/NATIVE.md:74` |
| Poki one-shot tap process | 1777 ms median | `poki/NATIVE.md:68` |
| ipb batched AX | 0.48 s; Settings observe 1.83 s | `ipb/docs/ax-deep-snapshot.md:77-78,101-102` |
| iphone-use (app on phone) tree / tap+settle / tap-by-label | 0.08–0.135 s / 1.0 s / 1.9 s | `iphone-use/README.md:285-292` |
| esp32 look | 10–20 s | `esp32-iphone-agent/prompts/actor.md:14-18` |
| cua bounded tree + batching | 71k → 12k uncached input | `cua/docs/content/docs/cua-driver/guides/local-models.mdx:63-65` |
| libretto cached replay | 38.5 s, $0 vs 390 s, $22.15 / 27 tasks | `libretto/evals/references/public-website-benchmarks.md:286-305` |
| **agent3 last run** | 14 calls, 199 s, **$0.31**; in 142,794 / cache_read 31,330 / cache_write 2,410 / out 1,465 | `runs/code-20261130-185801/run.json` |

**Cost anatomy of our run** (Sonnet 5.5 at $2 / $0.10 / $2.50 / $10 per MTok, agent3.py:35): uncached input $0.286 = **92%** of the cost; output $0.015.

There are two causes:
- Only the system prompt and tools carry `cache_control` (agent3.py:138,154). Nothing marks the growing message list.
- `trim_images()` rewrites old messages (agent3.py:91-105), which invalidates any cache after the earliest edited message.

Model "think" time was ~1.1–1.6 s per turn (run.json). Most of the 199 s was device time plus wasted turns:
- 6 of 14 calls were wrong guesses: `{app:}`, `x2/y2` for swipe, string numbers, `Object.keys(tools)` on a Proxy, and `"Notes = 112 Notes"`.
- Turns 1–7 were spent on the locked phone.

## 7. Licences for a public MIT-style repo

| Code | Licence | Copy into our repo? | Depend on? |
|---|---|---|---|
| poki | AGPL-3.0-only (`poki/LICENSE`); bear artwork reserved (`poki/BRAND.md`) | **No.** Copied code makes the file AGPL. | **Yes, as a separate process over MCP/stdio (an aggregate).** If we *modify* Poki and let remote users interact with it (the planned Cloudflare Worker → Mac box), AGPL §13 requires offering those users its source. Unmodified use is fine. Quoting tool names and schemas in a prompt sheet is interface information, not code. |
| iphone-use | PolyForm Shield 1.0.0: any use except providing a product that competes, "even when provided free of charge"; no sublicensing (`iphone-use/LICENSE:54-70,105-110`) | **No.** | Avoid. A public phone-agent repo could be read as competing, and it needs an app on the phone anyway. Ideas such as refs, receipts and flow replay are not copyrightable. Write our own flow spec; don't paste theirs. |
| iphone-use-flows | MIT (`iphone-use-flows/LICENSE`) | Yes, with the notice. Flow JSON can be reused. | — |
| actell | GPL-3.0-only (`actell/THIRD_PARTY.md:3`) | **No** (it would make the work GPL). Take the same protocol code from its MIT upstreams: idevice (`vendor/idevice/Cargo.toml:8`) and ipb (`THIRD_PARTY.md:48-51`). | No need. |
| pymobiledevice3 | **GPL-3.0-or-later** (`pymobiledevice3/pyproject.toml:6`) | No. | **`session.py` and `iphone.py` import it.** In the FSF view, distributing them as one program makes the combination GPL. Either mark them as optional GPL-dependent tools in a separate folder/package, or retire them in favour of Poki (process boundary) or MIT ipb/go-ios code. |
| ipb, go-ios, inner-coordinates, cua, libretto, glassbox, esp32 (non-firmware) | MIT | Yes, with notices. cua's OmniParser extension is AGPL (`cua/libs/cua-driver/README.md:16-24`). | Yes. |
| XDeviceBridge | LGPL-3.0-only (`XDeviceBridge/README.md:271-276`) | Only under LGPL. | Over its loopback RPC (no linking), or by dynamic linking. |

Wire formats, report layouts and timing constants are facts and can be re-implemented freely.

## 8. Ranked change list for agent3.py

1. **Cache the conversation incrementally; stop rewriting history.** Expected saving ~70–80% of cost.
   - Each turn, before `messages.create`, put `{"cache_control":{"type":"ephemeral"}}` on the **last content block of the last user message**, and remove it from the previous one. That keeps ≤4 breakpoints: system, tools and the newest message.
   - Delete `trim_images()`. Instead, never put images in tool results by default:
     - drop `take_screenshot` from WANT, or keep it but return only on explicit request with `max_width:300`;
     - in `to_blocks`, keep only the image from the most recent call, and do not edit earlier messages.
   - Estimate: the last run's 176k prompt tokens become ~20k written at $2.50 and ~150k read at $0.10, about $0.07 instead of $0.31.
2. **Put the API sheet in SYSTEM** (exact names from `poki/src/data/tools.json`; numbers are numbers):
   ```
   Inside run_code: `await tools.NAME({args})`. Globals: tools, input, console. No setTimeout: use
   `await tools.wait({seconds})`. Limits: 120 s, 60 calls. An unknown or unsent receipt stops the program.
   Refs (e12) die after ANY input and after 30 s: target by text in programs.
   launch_app({bundle_id, fresh?})                tap_text({text})  // exact label; ambiguous = error
   tap({ref} | {x, y})                            fill({text, field? | ref? | x?,y?, submit?})
   type_text({text, clear?, submit?})             press_key({key:'return'|'delete'|..., modifiers?, count?})
   swipe({from_x, from_y, to_x, to_y, duration_ms?})
   scroll({direction:'up'|'down'|'left'|'right', container?, pages?})
   scroll_to({text, direction?, max_scrolls?, container?})
   wait_for({text, gone?, timeout_seconds?})      // default 10, max 60
   list_elements({max_elements?})  -> {foreground, width, height, elements:[{ref, role, label, value, frame}]}
   go_back({})   hide_keyboard({})   handle_alert({action?:'accept'|'dismiss', button?})
   press_button({button:'home'|'lock'|...})   get_foreground_app({})   open_url({url})   wait({seconds})
   batch_commands({commands:[{tool, arguments}], stop_on_error?}) // ≤30 steps
   ```
   Also make the `tap` result's `screen_change: changed|unchanged|unknown` explicit in the prompt.
3. **Compact receipts.**
   - `compact()` must handle `run_code` JSON: emit `call k tool 0.4s ok|ERR|stop` lines plus `result` (the JSON, cut at 1.5k), `stop_reason`, `next`, and the final `screen.text`. Recursively run the element compaction on any embedded `elements`.
   - Fix the label/value join: `e12 Button "Notes" val="112 Notes" [x,y,w,h]`, so a label can be pasted straight back into `tap_text`.
   - Drop elements with no label and no value, and Application rows. Cap at 120 lines (Poki's cua profile), noting how many were omitted.
4. **Preflight: lock and foreground.** Before turn 1, call `get_foreground_app` + `list_elements`.
   - If the foreground is SpringBoard with a `passcode` prompt, or the screen is dark: call `request_human_action({reason:"Unlock the iPhone"})` or exit with `LOCKED`.
   - The optional out-of-band unlock reads `POKI_IPHONE_PASSCODE` from the env and runs a fixed program with no model. Digits are tapped via `tap_text`, never shown to the model.
5. **Flows: record and replay** (§4).
   - Add `flows/` with the JSON shape and `replay(task)`: first, no model; then expects; fall back to the model loop with the failure receipt.
   - Save on verified PASS, recording `verified_on` with the build and Poki commit.
   - Measure it: we expect repeat tasks in ~15–30 s for $0, in line with libretto's 10× result.
6. **Diff observations** (cua `since:`, libretto, iphone-use delta).
   - Keep the last element set in agent3, keyed by `(role, label)` with a frame tiebreak.
   - After each tool, send only `+`/`~`/`-` lines, or `no change; focused=…`. Send a full list only on app change or on request.
7. **Cheaper verification.**
   - If the program returned `proof` and a no-model `wait_for({text: proof})` passes on a fresh read, run the verifier on text only (no image) with `max_tokens` 200.
   - Skip it for `read_only` flows.
   - Keep it mandatory for `side_effect` actions.
8. **API-first actions (Computer-Use 2.0).** Prefer `launch_app({bundle_id, fresh:true})`, `open_url` (deep links) and `open_settings` over navigation. Add these to WANT only behind approval; they need operator approval by default (`tools.json` descriptions).
9. **Media hygiene.** Do one program per turn, which means one gate open per program. Never run `session.py` alongside Poki: a second RSD peer UUID re-attaches the device on 27.2. Upstream asks for Poki: a video-only gate option (actell), and ipb's batched attr-52 AX read (~0.6 s saved per read, MIT).
10. **Licence hygiene.** Move `iphone.py` and `session.py` (pymobiledevice3, GPL) to `agent/iphone/legacy-gpl/` with a note, or delete them. Document Poki as an external AGPL service, and the AGPL §13 duty if a modified Poki is served remotely. Quote no iphone-use text.

**Copy vs depend:**
- Depend on Poki unmodified, as a process.
- Copy freely (MIT, with notices): cua-driver's `run_steps`, `expect` and receipt vocabulary; libretto's diff matcher; iphone-use-flows' JSON shape and data; ipb's AX request shape; glassbox's signature formula, if we later want screen-graph memory, which is unproven per its own docs.
- Read only, don't copy: iphone-use, actell, pymobiledevice3.
