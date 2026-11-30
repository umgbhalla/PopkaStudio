# PopkaWatch Voice Agent: the plan (2026-11-30)

Every claim below traces to one of the 8 reports: [poki], [e3a] (esp32-iphone-agent), [gl] (glassbox/libretto), [api] (Anthropic API), [cf] (Cloudflare), [var] (iPhone control variants), [voice] (esp32-voice), [shr] (shrink audit). Where reports disagree it is marked **CONFLICT**. I checked one thing myself, the key-variable names (names only, no values). The result is under "Keys".

---

## 1. Executive verdict

**Build first: a push-to-talk "Talk" app.** The watch sends 16 kHz PCM16 over `wss://` to our own Cloudflare Worker, which runs one Durable Object per device. The Worker does batch STT on release, then runs the Claude Messages API loop (`claude-sonnet-5-5`, `output_config.effort:"low"`, streaming), then streams PCM TTS back sentence by sentence. Phase 1 has no iPhone control. Its tools live on the server (web, time, notes) or on the watch (volume, timer, show text).

Why this order:
- **Phase 1 needs no BLE.** Wi-Fi + TLS + I2S already run together in Radio (`radio_net.h`, TLS ≈47 KB internal, gated at `RN_TLS_MIN` 100 KB free) [voice].
- **Every iPhone-control path that runs on the watch (ANCS, HID) needs BLE and Wi-Fi at the same time.** That is blocked by `bt.h:8-13` (`#error`: BT ~71 KB + Wi-Fi ~65 KB against 103 KB free) [var][shr][e3a]. That is a spike, not a day-1 feature.
- **The iPhone control that needs no firmware is Poki's relay MCP behind our Worker** [poki]. It depends on the user's iOS version and on accepting a sideload, and neither is known yet. It slots into the same Claude loop as a server-side `mcp_servers` entry, so Phase 1 costs nothing toward it.
- **Use our own Messages loop, not Managed Agents, for voice.** `agent.message` is buffered per model call, there is a container hop, the computer-use toolset isn't available there, and it costs $0.08 per session-hour [api].

**Latency estimate, release to first sound: ≈1.5–2.5 s** (*est.*, nothing measured).

| Stage | Time | Source |
|---|---|---|
| Uplink tail | 0.05–0.1 s | [voice] |
| Batch STT on a 3–8 s clip | 0.2–0.5 s (*est.*; CF publishes no latency) | [cf] |
| Claude TTFT to first sentence, effort low, `thinking:{type:"between_tools"}` | 0.6–1.2 s | [voice][api] |
| Aura first audio | 0.2–0.3 s | [voice] |
| Worker→watch + 250 ms prebuffer + DMA | ≈0.35 s | [voice] |

A phone-control task takes 10–60 s, because a Poki tool call can take up to 25 s, or about 140 s with an approval [poki]. It needs a "working" state and earcons.

**Cost per voice turn ≈ $0.006–0.012:**
- Claude, text only, cached prefix: ≈$0.0035, or ≈$0.007 with one tool round trip [api].
- Nova-3 HTTP STT at $0.0052/min, for 10 s of speech: ≈$0.0009 [cf].
- aura-1 at $0.015 per 1k chars, for a 200-character reply: $0.003 [cf].

**CONFLICT:** [voice] says $0.015 per turn because it priced aura-2 at 2× aura-1. [cf] says skip aura-2. I follow [cf].

**Phone-control tasks:**
- Poki element lists, `picture:false`: ≈50k input tokens per task [poki], so ≈$0.05–0.10 with caching.
- Computer-use screenshot loops: ≈$0.10–0.25 per 15-step task [api].

**$50 buys** ≈4,000+ voice turns, or 200–400 phone tasks.

**Keys (resolved by a names-only check today):**
- `/Users/zeus/hub/durelo/.env` holds `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` only.
- `/Users/zeus/hub/PopkaStudio/.env` holds `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `ANTHROPIC_EFFORT`, `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
- **CONFLICT:** [api] and [cf] say "no Anthropic key anywhere". They searched durelo only. [shr] is right that PopkaStudio's `.env` already has one.
- So the user's "keys in ../durelo" are the Cloudflare ones. The durelo token is "Workers-scoped" (durelo `AGENTS.md`) and may lack Workers AI, AI Gateway and D1 permissions [cf]. That is experiment #1.

---

## 2. Architecture

```
┌──────────────────────── PopkaWatch (ESP32-S3, amoled175) ─────────────────────────┐
│ talkapp.h (upager page, accent+tonal; rim ring = state)                           │
│   hold BOOT / Talk pill = PTT ──► halo_mic_read (bus 22 050, fixed per boot)      │
│     HP filter (RC_HP) ► resample 22050→16000 (rn_out stepper) ► PSRAM send ring   │
│   tk_fill in snd_fill chain ◄── PSRAM play ring (2 s) ◄── resample 16000→22050    │
│ talk_net.h: tk_net task (core 0, 8 KB stack in PSRAM)                             │
│   hand-rolled RFC6455 over NetworkClientSecure + halo_http_lookup                 │
│   token in NVS (from pairing) ── Authorization: Bearer                            │
│ [phase 3] hid.h / ancs.h on NimBLE-Arduino (after the RAM spike)                  │
└──────────────┬──────────────────────────────────────────────────▲──────────────────┘
   JSON ctrl + │ binary PCM16 16k mono, 100 ms frames              │ JSON state/stt/say/cmd
               ▼                                                   │ + binary PCM16 16k
┌──────── Cloudflare Worker  agent/  (wrangler) ────────────────────────────────────┐
│ fetch(): /pair/* /p/:code  → Registry DO (SQLite: pair codes TTL 600 s,           │
│                               sha256(token)→device_id, revocation)                 │
│          /v1/watch          → check token BEFORE waking → WatchDO(device_id)       │
│ WatchDO (Durable Object, hibernating WS API, SQLite history)                       │
│   listen stop ─► STT  @cf/deepgram/nova-3 HTTP linear16 (alt: whisper-turbo)       │
│              ─► Claude loop  POST /v1/messages (AI Gateway BYOK, or a Worker       │
│                  secret)  sonnet-5-5, effort low, stream, between_tools,           │
│                  cached system+tools, fallbacks:"default"                          │
│                  tools: watch_cmd(…) · web_search_20260209 · note/timer ·          │
│                         [ph2] mcp_toolset "phone" → user's Poki relay              │
│                         [ph3] phone_key/run_shortcut → forwarded to watch HID      │
│              ─► text_delta → sentence splitter → @cf/deepgram/aura-1               │
│                  {encoding:linear16, container:none, sample_rate:16000} → WS bin   │
│   events.jsonl-style trace per turn → DO SQLite (cost, ms, tool outcomes)          │
└──────────────┬──────────────────────────────────┬──────────────────────────────────┘
               │ MCP (Streamable HTTP, OAuth)     │ (ph4) Cloudflare Tunnel
               ▼                                  ▼
   user's Poki relay Worker → iPhone (XCTest      home Mac: pymobiledevice3 relay
   in-process, look/do, owner approvals)          (iOS 27: screenshot + UniversalHID)

Pairing (device-code, RFC 8628 shape) [cf §7]:
 watch POST /pair/start{hw_id} → {device_code, user_code K7QM-2XPA, url, interval 5}
 watch shows code + QR; polls /pair/poll every 5 s
 phone opens /p/K7QM2XPA → Cloudflare Access (owner email OTP) + Turnstile → Confirm
 poll returns token once → NVS; server stores sha256(token) only
```

**Design choices and the conflicts they settle:**

- **Our own DO, not the Agents SDK `withVoice` mixin.**
  - [cf] recommends `withVoice` + Flux. But it is beta, Flux is WebSocket-only, and an outbound WS keeps the DO awake for up to 15 min [cf].
  - Push-to-talk gives an explicit end of turn [voice], so batch STT is simpler and cheaper: Nova-3 HTTP at $0.0052/min, or Whisper-turbo at $0.0005/min [cf].
  - Flux plus `withVoice` stays the Phase-4 hands-free option. Our wire protocol keeps xiaozhi's vocabulary [voice], so the server can be swapped without touching firmware.
- **Bus rate.** **CONFLICT:** [cf] says run the I2S bus at 16 kHz during a call. [voice] shows the bus rate is fixed for the whole boot: the RX channel owns MCLK and is never deleted, and `snd_begin` runs at 22 050 for Music. Follow [voice]: keep 22 050 and resample on the watch both ways.
- **Downlink rate: 16 kHz, not 24 kHz** ([voice] suggested 24 kHz). It halves the bandwidth and reuses one resampler ratio pair. Experiment E4 checks the quality.
- **Half-duplex, no AEC, no wake word.** The AFE costs ≈19 % of a core, 60 KB internal and 740 KB PSRAM, and needs a 4 MB model partition. The core ships only "Hi ESP" [voice][cf].
- **Deploy with wrangler, not Alchemy:** [cf] §8, to avoid stacking two betas. The Cloudflare env is read from `../durelo/.env` at deploy time and never copied [shr].

---

## 3. iPhone-control variant matrix

| Variant | Sees | Acts | Watch firmware | iPhone setup | Reliability / latency | Blocker | Source |
|---|---|---|---|---|---|---|---|
| **A. Poki relay MCP** (on-device XCTest/AX) | AX tree with numbered elements, JPEG on request | tap, type, swipe, launch, buttons, `path` scripts, skills | **none** | sideload (free ID, 7-day re-sign), Dev Mode, DDI, loopback VPN, passcode once per boot, automation banner always on | medium; 25 s per call, ≈140 s with approval; `sent ≠ happened` | tested only on physical iOS 27; AGPL relay deployed in the user's own CF account | [poki] |
| **B1. ANCS + AMS + CTS** | notifications, now-playing, time | notification actions (answer/decline), media | NimBLE client, ~few KB | pair once | very high, <100 ms | BLE+Wi-Fi RAM (`bt.h`) | [var] |
| **B2. BLE HID keyboard → FKA-mapped Shortcuts / Spotlight / media keys** | – | named Shortcuts, open app, type ASCII | NimBLE HID, ~300 lines | pair, Full Keyboard Access on, map combos | high, 0.5–2 s | same RAM blocker; a paired keyboard hides the on-screen keyboard (advertise only on demand) | [var][e3a] |
| **B3. BLE HID absolute mouse + AssistiveTouch** | blind, unless an app supplies screenshots | tap anywhere (0–32767, 60 ms settle) | same as B2 | AssistiveTouch, pair under AT › Devices | open-loop; **iPhone + BLE + absolute "Not yet" verified** | needs an observation channel | [e3a][var][gl] |
| **C. USB HID / KVM** | via HDMI capture | full | `USBMode=default` breaks hwcdc, `flash.py`, `drive.py` | cable | high | not wearable | [var][gl][e3a] |
| **D. Shortcuts "webhooks"** | – | shortcuts | – | Pushcut server needs a dedicated phone | – | no native inbound webhook | [var] |
| **E. Host-side pymobiledevice3 (iOS 27)** | screenshots + AX | native tap/swipe/buttons | none | Dev Mode, DDI, Mac on 24/7 + tunnel | med-high, 0.1–0.5 s per step | always-on Mac | [var] |
| **F. Browser automation (libretto pattern)** | web pages | web tasks | none | none | 23/26 sites, $2.78 per 26 tasks (GPT model) | not phone control | [gl] |

**CONFLICT on the phone strategy:**
- [poki] says "spend no firmware on iPhone control".
- [var] ranks ANCS and HID keyboard first.
- [e3a] pushes the absolute pointer.
- [gl] warns that any pointer path is blind without an observation channel.

**Resolution:** the paths are complementary. A gives deep control with no firmware but heavy phone setup. B1 and B2 are watch-native and need no app, but are blocked on RAM.

**Ranked pick:**
- **Phase 1 (today):** none on the phone. Server tools plus `watch_cmd`. F (web) only as `web_search` and `web_fetch` server tools.
- **Phase 2 (this week):** **A (Poki MCP)** through the Messages API `mcp_servers` [api §11], *if* the user's iPhone is on iOS 27 and they accept the sideload. In parallel, run the **NimBLE + Wi-Fi RAM spike**. That spike is the gate for B.
- **Phase 3:** **B1 + B2** on the watch: ANCS context ("read my last message"), AMS ("pause music"), CTS (which also fixes the open boot-clock-blank bug [var]), and FKA→Shortcut actions as a closed tool set.
- **Phase 4 (optional):** vision loops via E, or Poki `picture:true`. B3 only if a screen source exists. Never C or D.

---

## 4. Wire protocol: watch ↔ worker (v1)

**Transport**
- URL: `wss://<worker>/v1/watch`, with header `Authorization: Bearer <device token>`. Also accept `?token=` for the browser simulator [cf].
- TLS from the watch, plus plain `ws://` against `wrangler dev` on the LAN for development [voice].
- WS ping every 25 s. The watch closes 30 s after the last turn; the DO hibernates [cf][voice].

**Binary frames** use a 4-byte header, modeled on xiaozhi v3 [voice]:

```
[u8 type][u8 flags][u16 seq LE] payload
type 0x01 audio  — PCM16 LE, mono, 16 000 Hz; flags bit0 = last of utterance/sentence
uplink:   100 ms = 1600 samples = 3200 B payload (DO bills incoming msgs 20:1; 100 ms batching per [cf])
downlink: ≤ 8 KB payload per frame (250 ms); server paces ≤ 1.5× realtime
reserved: 0x02 opus (future, negotiated in hello), 0x03 adpcm
```

**CONFLICT:** [voice] proposed 40 ms frames and [cf] proposed 100 ms. 100 ms wins on billing, and the 64 KB send ring absorbs it.

**JSON control frames**

Watch → Worker:

```json
{"type":"hello","v":1,"fw":"<git sha>","board":"amoled175",
 "audio":{"up":{"fmt":"pcm16","rate":16000,"ch":1,"frame_ms":100},"down":["pcm16@16000"]},
 "tz":"Asia/Kolkata","bat":82}
{"type":"listen","state":"start","mode":"ptt"}     // then audio frames
{"type":"listen","state":"stop"}                   // release = end of turn
{"type":"text","text":"what time is it"}           // serial `cmd talk "…"`, no mic needed
{"type":"abort","reason":"tap"}                    // barge-in: server stops TTS + Claude stream
{"type":"cmd_result","id":"c7","ok":true,"result":{"volume":60}}
```

Worker → Watch:

```json
{"type":"welcome","session":"…","audio_down":"pcm16@16000","max_utt_s":30}
{"type":"state","s":"listening|thinking|working|speaking|idle"}
{"type":"stt","text":"what time is it","final":true}
{"type":"say","seq":3,"text":"It's 4:05."}          // sentence_start: show text, then audio seq 3
{"type":"tts","state":"start|stop"}                 // stop = drain ring then idle
{"type":"progress","label":"Opening Messages","frac":0.4}   // rim ring
{"type":"alert","kind":"approve_on_phone|your_turn_on_phone|phone_offline|unlock_phone|passcode","text":"…"}
{"type":"cmd","id":"c7","name":"volume|timer|show|haptic|hid_key|hid_text","args":{…}}  // 5 s timeout
{"type":"error","code":"auth|budget|stt|llm|rate","msg":"…"}
```

**Rules**
- **Half-duplex.** The watch sends no audio while `state=="speaking"`. It drains `halo_mic_read` and discards the samples, as `rc_drain` does [voice].
- **Bounds.** The server buffers at most 30 s of audio (960 KB). Hello timeout is 10 s [voice].
- **Never auto-retry an action.** A `cmd` or Poki `do` whose outcome is `unknown` is never replayed; re-observe instead [poki][gl].
- **Alert kinds** map Poki's states one to one [poki §8].

---

## 5. Codebase shrink + config solidification cut list

**Headline:** flash is not the constraint; internal RAM is [shr]. The current build is 3,538,720 B of a 4,718,592 B slot (75 %), leaving 1.18 MB free. The agent needs ≈0.3–0.5 MB (*est.*).

| # | Action | Saves | Risk | When |
|---|---|---|---|---|
| R1 | Move Radio statics to PSRAM: `rn_dec_loop::pcm` 4,608, `rn_stream::meta` 4,081, `rn_src` 2,306, `rn_stream::buf` 2,048, plus `mu_buf`/`live_q` | ≈15–20 KB **internal** | low-med (no DMA/ISR buffers) | Phase 1, if E2 is tight |
| R2 | Custom sdkconfig core libs (lib-builder or pioarduino hybrid): NimBLE external, `SPIRAM_TRY_ALLOCATE_WIFI_LWIP`, mbedTLS external/dynamic | tens of KB internal; **needed for BLE+Wi-Fi+TLS** | med-high (toolchain for all 5 boards) | Phase 2 spike |
| R2′ | Cheaper first try: NimBLE-Arduino 2.6.0 + force-included `nimble_cfg.h` (EXT_ADV 0 ≈9 KB, OBSERVER 0, CENTRAL 0, logs off, MSYS_2 0 ≈8 KB, bonds 3) + panel `cfg.buffers=2` [var][e3a] | ≈20–40 KB *est.* | medium | Phase 2 spike, before R2 |
| F2 | Build-time choice of Radio or Agent+BLE (`studio.py:1885` already forces BT off when Radio is present) | ≈1.05 MB flash + 13 KB internal, unblocks FN_BT | loses Radio in that build | fallback if R2/R2′ fail |
| F1 | Latin-only Radio fonts (`gl_ra_*`, `gl_rpg_*`, `font5-7`); Nunito fallback | ≈550–650 KB flash | low | any time |
| F3 | sclock looks 9 → 2–3 (`FN_SCLOCK` bits; `font20` alone is 65 KB) | ≤205 KB | low (user's choice) | ask |
| F4/F5 | Drop the snake games and scenes; Latin-only `gl_mu_track` | ≈77+20–30 KB; ≈40 KB | low | ask |
| F6 | O3 → O2/Os off the draw path | ≈50–100 KB *est.* | fps (measure per the fps memory) | later |
| G1 | Delete untracked scratch wasm dirs + old `build/*-out` | 5.5 MB + ≈600 MB local | none | now (local only) |
| G2/G3 | Re-encode the `docs/references` GIFs/PNGs (≈100 MB of working tree); wasm via LFS or release assets (stops ≈1 MB per commit of growth) | — | conflicts with the CLAUDE.md wasm flow and "references are the target" | **ask the user** |
| G5 | History rewrite | ≈200 MB `.git` | **high**: shared `main` | skip |

**Config solidification** [shr]:
- **One tracked default project.** Promote `projects/kolkata-full-watch.json`, without Wi-Fi, to `studio/default-project.json`, which is orphaned today and still named "Mumbai Full Watch". Add `functions.talk`. Have `flash.py`, `build_all.py` (amoled175) and `engine/build.sh round` read it when no project is given. `default_project()` stays the editor's "New".
- **Secrets.**
  - Anthropic key: only via `wrangler secret put` or AI Gateway BYOK.
  - Cloudflare token: read from `../durelo/.env` at deploy time (`CLOUDFLARE_ENV_FILE=../durelo/.env` in `.env.example`).
  - Device token: in NVS; a dev token in the gitignored `agent_net.h`, written like `wifi_net.h`.
  - The watch never holds an API key.

---

## 6. Phased implementation

### Phase 0: plumbing proof (≈1 h, ≈$0.05)

**Files to create:**
- `agent/package.json`, with `wrangler` and `@anthropic-ai/sdk`.
- `agent/wrangler.jsonc`:
  - `compatibility_flags:["nodejs_compat"]`
  - `ai:{binding:"AI"}`
  - DOs `WatchDO` and `Registry`, with `migrations:[{tag:"v1",new_sqlite_classes:["WatchDO","Registry"]}]`. DO SQLite instead of D1 and KV, to sidestep the D1 permission gap [cf].
- `agent/src/index.ts` (route stubs).
- `agent/scripts/deploy.sh`. It sources `../durelo/.env` for the Cloudflare variables and `../.env` only for `wrangler secret put ANTHROPIC_API_KEY`, and never echoes either.
- `agent/.gitignore` (`.dev.vars`, `node_modules`, `.wrangler`).
- Edit `.env.example`: add `CLOUDFLARE_ENV_FILE`, `AGENT_URL`, `PAIR_ADMIN_EMAIL`.

**Tests today:**
1. `npx wrangler whoami`, then `wrangler deploy` of a hello Worker.
2. `curl /v1/models` with the Anthropic key, to validate the key type [api §13].
3. One `/v1/messages` call with `output_config.effort:"low"`, `thinking:{type:"between_tools"}`, no `temperature`/`top_p`/`top_k`, no forced `tool_choice`, no prefill (each returns a 400 on `2026-10-21`) [api].
4. A Worker route that runs aura-1 with `linear16@16000` and returns a WAV to `afplay`.

### Phase 1: Talk end-to-end (1–2 days, ≈$3–5)

**Worker (`agent/src/`):**
- `watch_do.ts`: hibernating WS, protocol §4, per-turn trace rows (stt_ms, ttft_ms, first_audio_ms, usage, cost).
- `stt.ts`: Nova-3 HTTP `linear16`, `keyterm:["Popka"]`, `smart_format`. Whisper-turbo is behind a flag.
- `tts.ts`: aura-1 PCM; sentence splitter on `text_delta`.
- `claude.ts`: Messages SSE loop.
  - Byte-stable system prompt and tools, padded past the 512-token cache minimum.
  - Clock in the user turn.
  - Append-only history, passing thinking blocks back unchanged.
  - Max 6 tool rounds.
  - Handle `stop_reason:"refusal"`.
  - `fallbacks:"default"` with beta `server-side-fallback-2026-07-01` [api].
- `tools.ts`: `watch_cmd` (relayed as `cmd`), `web_search_20260209` with `max_uses:2`, `note`.
- `pair.ts` + `registry.ts`: device-code flow (§2), Access + Turnstile on `/p/:code`. Day-1 shortcut if Access isn't configured: a confirm page gated by an owner OTP emailed via Access, or temporarily a `PAIR_ADMIN_SECRET`.
- `agent/test/sim-watch.mjs`: a Node client that streams a WAV in 100 ms frames and writes received PCM to a WAV, printing latencies.

**Firmware:**
- **Create `firmware/PopkaWatch/talk_net.h`:**
  - RFC 6455 client (masking, opcodes 1/2/8/9/A) on `NetworkClientSecure` + `halo_http_lookup`.
  - `tk_net` task with an 8 KB PSRAM stack via `xTaskCreatePinnedToCoreWithCaps`.
  - Wi-Fi via `hclk_hold`.
  - Refuse to connect under 100 KB internal free; pause Radio.
- **Create `firmware/PopkaWatch/talkapp.h`:**
  - upager page with states on the rim ring and `stt`/`say` text in `gl_row_lab`/`gl_row_sub`.
  - Hold to talk; tap to abort.
  - Pairing screen with user code + QR.
  - Serial `cmd talk "…"` and `talkstat` (heap, underruns, ms).
- **Edit `sound.h`:** `snd_talk` between `snd_alert` and `snd_video` [voice].
- **Edit `PopkaWatch.ino`:** include after `radioapp.h` under `HAS_TALK`.
- **Edit `recorder.h`:** reuse `rc_mic_sync`/`RC_HP`; factor them out if needed.
- **Edit `studio/studio.py`:** `functions.talk`, then `FN_TALK` in `config.h`; `AGENT_URL`; gitignored `agent_net.h` for the dev token. Add the function toggle to `studio/web/js/state.js` only if it has a functions UI. Talk is not a layer kind.
- The `__EMSCRIPTEN__` mic stub follows `recorder.h`.

**Tests:**
1. `node agent/test/sim-watch.mjs ws://localhost:8787 fixtures/hello.wav` against `wrangler dev`. The AI binding is billed even in dev.
2. `studio/engine/build.sh amoled175 build-x round` + `render.mjs "… shot talk; cmd upcheck"` to check the UI.
3. On the device:
   - `lsof /dev/cu.usbmodem*`
   - `.venv/bin/python tools/watch/flash.py`
   - `drive.py "c:open Talk" "c:talk what time is it" w:5 s:/tmp/talk.png`
   - read `talkstat`.
   
   Target: first sound under 2.5 s, 0 underruns, internal heap stays above 25 KB.
4. Per CLAUDE.md: commit and push each iteration; rebuild `studio/web/build` and `git add -f` the wasm before committing firmware the editor shows.

### Phase 2: Poki MCP + RAM spike (2–4 days, ≈$10–15)

**Worker:**
- `agent/src/phone_poki.ts`: `mcp_servers:[{type:"url",url:<user relay>,name:"phone",authorization_token}]` + `{type:"mcp_toolset",mcp_server_name:"phone"}` (beta `mcp-client-2025-11-20`) [api §11].
- Allowlist `status`, `look`, `do`, `skills`.
- System rules: `picture:false`, `intent` on every `do`, batched actions, `finish:true`, verify by `screen_changed`, never replay `unknown` [poki].
- Map `-32001`, approval-pending and `handoff` to `alert` kinds.
- Store the connector URL and OAuth refresh token (30 days) encrypted in the device's DO [poki].
- **Do not copy AGPL `deploy/cf-relay` code** [poki].

**Spike branch `spike/nimble`:**
- `firmware/PopkaWatch/nimble_cfg.h`, force-included through `studio.py` build flags.
- Port `bt.h` to NimBLE-Arduino 2.6.0 (2.5.1 is the fallback) [var].
- Log `heap_caps_get_free_size(MALLOC_CAP_INTERNAL)` with Wi-Fi + TLS + WS + mic up.

**Tests:**
- 20 scripted phone tasks through `sim-watch.mjs`'s `text` mode. Log cost per task, `unknown` outcomes and `touch effect: unconfirmed`.
- The spike passes if ≥25 KB internal is free with BLE advertising and Talk active.

### Phase 3: watch-native phone hands (3–5 days, ≈$5)

Only if the Phase 2 spike passes; otherwise F2 or time-multiplexing [var].

**Create:**
- `firmware/PopkaWatch/ancs.h`: ANCS/AMS/CTS from the `NimBLE-Arduino/examples/ANCS` pattern.
- `firmware/PopkaWatch/hid.h`: keyboard + consumer report map, an absolute-mouse report kept for later, a single-peer binding, a 5 s stuck-press release, and paced `type`. MIT, with the notice "Based on ESP32 iPhone Agent by Henry Yuan" [e3a].

**Worker:** tools `run_shortcut(name)`, `open_app(name)`, `media(cmd)`, `type(text)`, `notifications(n)`, all relayed as `cmd`. HID advertises only while a command runs, so the on-screen keyboard isn't hidden all day [var].

**Test:** `drive.py "c:talk pause the music"` changes the AMS state; "run my Leaving shortcut" fires the FKA combo; boot shows the CTS time before NTP.

### Phase 4 (optional)

- Vision: pymobiledevice3 relay via Cloudflare Tunnel (iOS 27), or Poki `picture:true`, using `computer_toolset_20260801` semantics. Sonnet 5.5 accepts only that version, about 4.5k tokens [api].
- Flux + `withVoice` hands-free.
- UTG memory built offline from the traces [gl].

### Budget against $50

| Phase | Spend | What it covers |
|---|---|---|
| 0 | $0.05 | |
| 1 | $3–5 | ≈300 turns plus cold-cache writes |
| 2 | $10–15 | 20–60 Poki tasks at $0.05–0.25 |
| 3 | $5 | |
| **Total** | **≈$25** | stop at $45 |

**Guards:**
- Console spend limit of $50 on the key.
- AI Gateway rule at $45 *only if* Analytics shows a price for `claude-sonnet-5-5`; BYOK spend limits need a known price [cf].
- The DO keeps a running cost from `usage` and returns `error{code:"budget"}` past a configured cap.
- Workers AI's free 10k neurons a day (≈14 Flux minutes, or far more Nova-3 HTTP) covers most Phase 1 speech [cf].

---

## 7. Open risks: FAFO experiments, in order

1. **CF token scope (5 min).** Can the durelo token deploy a DO + `AI` binding, and does `wrangler dev` reach Workers AI? Without AI Gateway Edit and Secrets Store permissions, use a plain Worker secret for the Anthropic key. **CONFLICT:** [cf] prefers BYOK; a Worker secret is fine for testing.
2. **Internal heap during Talk.** Measure Wi-Fi + TLS (≈47 KB) + WS + mic + speaker + the PSRAM rings with Radio compiled in. Is it ≥25 KB free? If not, do R1, then pause Radio. Run `talkstat` on the device.
3. **Latency budget, measured.** Nova-3 HTTP vs Whisper-turbo on 3/8 s clips; Claude TTFT at effort low with `between_tools` vs adaptive; aura-1 first-byte time. Drives the §1 estimate. Use `sim-watch.mjs`.
4. **Audio quality.** 22 050→16 000 uplink resample with a 2-tap low-pass vs STT accuracy on the user's accent (add `keyterm`). 16 k downlink through the speaker vs 24 k. PA pop at the 150 ms auto-off [voice].
5. **Half-duplex on a shared bus.** The recorder already runs the bus full-duplex [voice][cf]. Confirm speaker bleed doesn't reach the next turn's first 100 ms; drop it if it does.
6. **Prompt-cache hit.** `cache_read_input_tokens > 0` on turn 2. The prefix must be ≥512 tokens and byte-stable [api].
7. **User's iPhone iOS version.** It decides Poki (physically tested only on iOS 27 [poki]) and pymobiledevice3 CoreDevice (iOS 27+) [var]. Ask the user; it's a 1-minute question.
8. **NimBLE + Wi-Fi coexistence (R2′ then R2).** Their StopWatch reached ≈15 KB internal free with everything on [e3a], which is lower than our 25 KB target. **CONFLICT:** `bt.h` names NimBLE's 71 KB under core `BLEDevice`; [shr] says the core BLE is already NimBLE, while [var] treats the switch to NimBLE-Arduino as the win. Measure; don't argue.
9. **Poki via the MCP connector.** OAuth consent flow from our Worker, the 180 s relay timeout against our WS, and whether image tool results reach the model (unchecked [poki]).
10. **BLE absolute mouse on iPhone.** Unverified per [var] (`hid-mode-switch.md` "Not yet"), while [e3a] ships it as the default. Test only in Phase 4.
11. **AI Gateway cost tracking for `claude-sonnet-5-5`.** If no price is known, gateway spend limits are inert; rely on the Console limit plus the DO counter [cf].
12. **Licences.** No AGPL (Poki relay, glassbox icon backends) or GPL (UxPlay AirPlay) code goes into firmware or the Worker. MIT ports keep their notices [poki][e3a][gl].

---

## Recommendations for us

1. **Today:** Phase 0, then Phase 1 Worker + `sim-watch.mjs`, then `talk_net.h`/`talkapp.h` on the device. Push-to-talk, half-duplex, PCM16 16 kHz both ways over our xiaozhi-shaped protocol, our own DO with batch STT, Sonnet 5.5 at effort low, streaming, aura-1 PCM.
2. **Keys:** deploy with `../durelo/.env` (Cloudflare) and push `ANTHROPIC_API_KEY` from PopkaStudio's `.env` into `wrangler secret`. Nothing secret goes into the repo, the firmware or logs.
3. **Ask the user two things now:** the iPhone's iOS version, and whether a Poki sideload is acceptable. Those decide Phase 2's phone path.
4. **Run the NimBLE RAM spike in parallel.** It is the single gate for every watch-native iPhone feature (ANCS, AMS, CTS, HID). If it fails, offer the Radio-or-Agent build switch (F2).
5. **Deletions and history:** delete no apps for flash. Do G1 locally; ask before F1/F3/G2/G3; never G5 on the shared `main`.
6. **Logs:** log every turn's ms, cost and tool outcomes from day one; they are both the latency truth and the future UTG and success-rate harness.