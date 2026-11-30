# esp32-iphone-agent ("Manina AI" / Handsy): deep read, and what our watch can take from it

Source: `onehumanbeing/esp32-iphone-agent` @ `2b15622` (2026-11-30), shallow-cloned to `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/esp32-iphone-agent`. I read it and ran none of its code. I made no changes to PopkaStudio. Paths below are relative to that clone. `H/` means `hardware/hid_bridge/`.

## 1. Architecture

```
iPhone ──AirPlay Screen Mirroring (Wi-Fi)──▶ ESP32-S3 (AirPlay receiver, H.264 passthrough, no decode)
   ▲                                              │ TCP :7201 (or UDP :7200 / BLE notify)
   │                                              ▼
   └── USB HID or BLE HID (mouse+kbd+consumer) ◀── BLE GATT cmd ◀── iOS app "ESP32 Agent" (decode → VLM → actions)
```
(README.md "How it works")

- **The brain lives on the phone**, in a SwiftUI app distributed through TestFlight. It calls any OpenAI-compatible vision endpoint. The board does only three jobs: receive the mirrored screen, act as a HID device, and carry BLE control.
- **iOS 27+ can skip AirPlay.** The app can capture its own screen with ScreenCaptureKit, and the board then only moves the pointer (`docs/screen-recording-device-test.md`).
- **A CLI on a computer can drive the board directly**, with no phone app: `esp32agent` is a Go CLI and a stdio MCP server, talking BLE service `...0010` or TCP 7202 (`cli/`, `docs/cli-protocol.md`).

## 2. Boards

- **Main board:** Seeed XIAO ESP32S3 (plain, 8 MB flash, 8 MB OPI PSRAM). FQBN `esp32:esp32:esp32s3:USBMode=default,CDCOnBoot=cdc,FlashSize=8M,PSRAM=opi,PartitionScheme=default_8MB` (`hardware/flash.sh`). Core 3.3.x, NimBLE-Arduino 2.5.1.
- **M5Stack StopWatch: the one that matters for us.** It is a round 466×466 ESP32-S3 watch with an ES8311 codec, mic, IMU, vibration and battery. Build `--stopwatch`, 16 MB, `app3M_fat9M_16MB`, M5Unified 0.2.29 / M5GFX 0.2.36.
  - It runs AirPlay, BLE HID, a face UI and push-to-talk voice in one image.
  - BLE HID only; USB mode is not used on it.
  - Shipped on the "experimental" channel `ESPA:stopwatch`.
  - Sources: `H/board_support.cpp:16-25`, `docs/ble-protocol.md` "StopWatch screen".
- **Zectrix Note 4:** an e-paper board, BLE HID.

## 3. Receiving AirPlay mirroring on an ESP32-S3

**Library.** A custom port of UxPlay's `lib/` (from RPiPlay and playfair) to ESP-IDF, in `H/src/airplay/`:

| File | What it is |
|---|---|
| `rtsp.c` | httpd/raop |
| `handlers.c` | raop handlers, with their own binary-plist encoder in `src/bplist` |
| `pairing.c` | legacy pair-setup/verify, using **libsodium** ed25519 plus mbedTLS SHA-512/AES instead of OpenSSL |
| `fairplay.c` + `playfair/` | FairPlay SAP. Lookup tables were made `const` so they stay in flash |
| `mirror.c` | mirror data channel: 128-byte headers, AES-128-CTR decrypt, AVCC→Annex-B, SPS/PPS extraction, minimal NTP client, AAC-ELD audio port |
| `mdns.c` | the IDF mdns component |

Licence: `H/src/airplay/LICENSE-GPL.md`.

**H.264 handling.** The board never decodes anything.
- It keeps the **whole GOP since the last IDR** in PSRAM, because iOS may send one IDR per session for a still screen. Any client can join or resume from it.
- Units go out as `[seq u16][flags][payload]` chunks with START/END/IDR/CONFIG/RESUME flags (`docs/ble-protocol.md` "video").
- Video mode is iPhone 480×1040 advertised (the phone streams 718×1560), **≤5 fps** (`res`, `fps` commands, NVS).
- AirPlay audio (AAC-ELD 44.1k) is decrypted and forwarded, then transcribed on the phone ("hears the phone").

**RAM cost** (mostly PSRAM, from the source):

| Item | Size | Source |
|---|---|---|
| GOP arena | **4 MB** | `H/video_link.cpp:14-17`, `GOP_CAP_KB 4096`; `--small-gop` = 256 KB |
| AU index | 16384 entries | `MAX_AUS` |
| Tail ring | 2 MB → 1 MB → 512 KB, sized by free PSRAM, keeping 1.5 MB reserve | `video_link.cpp:25-28` |
| Scratch | 512 KB (largest AU) | `video_link.cpp:29` |
| Wi-Fi resend window | 1024 slots, ~1.4 MB | `H/wifi_video.cpp:12` |
| Mirror packet buffer | up to `MAX_PAYLOAD 2 MB` on demand | `mirror.c:200,237,377` |
| RTSP task | 12 KB stack in PSRAM | `rtsp.c:221` |
| Mirror task | 8 KB stack in PSRAM | `mirror.c:425` |

Total: about **6–9 MB of PSRAM** for the full video path. On an 8 MB PSRAM part that leaves almost nothing for anything else. It is tunable down to roughly 1–1.5 MB (`--small-gop`, smallest tail, fewer slots), at the cost of freeze and resume robustness.

**Flash cost.** The repo publishes no size numbers. I counted 89,136 table bytes in `playfair/omg_hax.h`, so about 90 KB of rodata. The rest of the AirPlay C is about 70 KB of source, plus libsodium and bplist. My estimate (not measured) is **about 250–400 KB of app flash** for AirPlay. Our `app5M_fat24M_32MB` has room.

**Internal RAM, the real limit.** The StopWatch build has only **about 15 KB of internal RAM free** with AirPlay, BLE HID and the UI all running:
- The mic's I2S DMA had to shrink to 4×128 because 8×128 took 11.5 KB (`H/stopwatch_ui.cpp:56-58`).
- The mic is only switched on once a hold becomes a recording, because it costs about 9 KB internal and starved BLE and mirroring (`stopwatch_ui.cpp:441-442`).
- OTA refuses to start under 11 KB free (`docs/ble-protocol.md`).

## 4. HID: BLE vs USB, absolute vs relative

- **USB HID** (TinyUSB). Needs `USBMode=default` (OTG) and `CDCOnBoot=cdc`. Interfaces must exist before `setup()`, so a static constructor reads the mode from NVS through raw IDF calls (`docs/hid-mode-switch.md`, `H/hid_dual.cpp`).
- **BLE HID** (NimBLE `NimBLEHIDDevice`), `H/ble_hid.cpp:51-80`:
  - Report IDs: 1 = mouse, 2 = keyboard (`TUD_HID_REPORT_DESC_KEYBOARD`), 3 = consumer.
  - PnP uses their own VID/PID 303A:841F (`usb_id.h`). Battery Service is fed from `board_battery_percent()`.
- **Relative mouse:** `TUD_HID_REPORT_DESC_MOUSE`, a 5-byte report (buttons, dx, dy, wheel, pan).
- **Absolute mouse, now the default:** same report ID 1, and a 6-byte report `{buttons, X lo/hi, Y lo/hi, wheel}`. The descriptor, verbatim (`ble_hid.cpp:58-68`, identical to `H/abs_mouse.h:57-68`):
  ```
  05 01 09 02 A1 01 85 01 09 01 A1 00 05 09 19 01 29 03 15 00 25 01 75 01 95 03 81 02
  95 05 81 03 05 01 09 30 09 31 15 00 26 FF 7F 35 00 46 FF 7F 75 10 95 02 81 02
  09 38 15 81 25 7F 35 00 45 00 75 08 95 01 81 06 C0 C0
  ```
  With AssistiveTouch on, iOS maps X/Y 0–32767 straight to screen fractions, so there is no homing or calibration.
- **Absolute-mouse rules** (`H/abs_mouse.h` header comment, `H/hid_bridge.ino:51-55,231-243`):
  - iOS ignores X/Y in a report that changes a button. So: move, wait `ABS_SETTLE_MS = 60` ms, then press.
  - Drags must glide (`ABS_STEP 245` units per 8 ms report), or iOS treats the jump as a flick.
  - Home and back need fast flicks (`flickStep 2000`).
- **Only one mouse in the descriptor.** With both present, iOS took no clicks from the relative one (iPhone 15, 2026-11-23).
- **iOS keeps the report map it read at pairing.** A changed map needs a Service Changed indication or a re-pair (`hid-mode-switch.md`).
- **Home over BLE.** iOS ignores consumer AC Home (0x0223) over BLE, so Home is a swipe up from the home bar. Over USB, `homescreen` sends AC Home (`hid_bridge.ino:268-275`).
- **Eject.** Consumer Eject 0x00B8 toggles the on-screen keyboard (`key eject`).
- **Keyboard:** US layout (`H/hid_keys.h`), ASCII only.
  - `type` sends one byte at a time with 8 ms down/up, within a 4 s budget, because of the 8 s watchdog (`hid_bridge.ino:62,282+`).
  - Chinese is typed as pinyin, with ctrl+space to switch keyboards.
- **Single-phone binding.** HID input goes to only one trusted, subscribed peer per session, and the session's generation counter is bumped on disconnect (`H/ble_hid_target.h`). A stuck press auto-releases after 5 s unless `press_for` was used (`ble_hid_poll`).
- **NimBLE tuning** (`H/nimble_cfg.h`, force-included with `-include`):

  | Setting | Value / effect |
  |---|---|
  | msys_1 | 64×320 B (about 22 KB internal) for notify throughput |
  | msys_2 | 0 |
  | ATT MTU | 517 |
  | Max bonds | 8 |
  | Extended advertising | **off** (saves about 9 KB internal) |
  | Observer role | off |
  | Max connections | 5 |
  | Logs | off |

## 5. Pointer calibration and re-homing (relative mode; the absolute mode needs none)

All of this runs in the iOS app: `ios/IPhoneAgent/Agent/Pointer.swift` and `App/AutoCalibrator.swift`.

**Firmware side** (`hid_bridge.ino:51-55,217-228`):
- Moves are paced at a constant `STEP = 10` units per report every `STEP_MS = 8` ms, which keeps iOS pointer acceleration predictable.
- `home` sends 25 × (−127, 0) reports to the left, then up along the left edge. Going up first rode the top edge and opened Control Center.

**App side:**
- **Tracking.** The app tracks the pointer in mouse units and re-homes every `rehomeEvery = 10` gestures (`Pointer.swift:14`), not every tap, which opened Control Center. It also re-homes after a miss larger than `maxMiss 0.06`.
- **Automatic calibration** is "auto bed levelling":
  1. A white grid board covers the app (`AutoCalibrator.swift` header).
  2. Home, then click at 150 and 350 units (`calibrationStops`).
  3. `TouchProbe` catches the taps and fits a per-axis line, landed = a·units + b. The span is 1/a; the offset b is the corner the home position really reaches, about x 0.14 because of the rounded corner.
  4. Fallbacks, in order: pixel-diff the mirrored video after a 12-unit wiggle (`nudge`), then the vision model, then a manual tap.
- **Sanity checks.** Spans outside `100...12000`, or with an aspect off by more than 0.5–1.6× the screen's, are rejected. So is a check miss over `rejectAbove 0.06`, and recalibration happens above `tolerance 0.015`.
- **Aiming.** Before "precise" taps the app wiggles, finds the pointer and corrects if the miss exceeds `aimTolerance 0.008` (about 0.3 s). Every landing is a sample for a learned per-axis linear correction.
- **Speed ratios.** iOS accelerates by speed, so short moves fall short. The app measures distance ratios at lower speeds and pre-scales moves (`paced`, `Pointer.swift:389`).
- **Separate calibrations are needed for:**
  - each link: a Bluetooth calibration differs from USB, 606×1262 vs 510×1085 units on an iPhone 15;
  - each iPad orientation;
  - the firmware's pace version (`pace` command).

## 6. BLE GATT protocol (`docs/ble-protocol.md`)

The board advertises as `ESP32 Agent XXXX`, using LE Secure Connections, bonding and Just Works. Service `6e400001-a9e8-4b1b-9c39-6d6f8a3c0000`:

| Characteristic | UUID suffix | Properties | Use |
|---|---|---|---|
| cmd | 0001 | write, write-no-rsp | text line `<id> <command>` |
| reply | 0002 | notify | `<id> ok` or `<id> err <reason>` |
| status | 0003 | notify every 1 s, read | short-key JSON: heap, psram, usb, net, ap, fps, ble{mtu,phy,kbps,drop}, hid, hidm, ptr, abs… |
| video | 0004 | notify | `[seq u16 LE][flags u8][Annex-B]`; START chunk begins with a u32 ms timestamp |
| net | 0005 | read/write, **encrypted** | `{"mode":"ap|sta",ssid,pass,ip,vtok}` |

**Commands:**
- Input: `ping, home, move DX DY [speed], abs X Y [step], press, press_for MS, release, click, flick DX DY [speed], scroll A B, type TEXT, key COMBO, homescreen, reset`.
- Video: `stream on|off, snap, res W H, fps N`.
- Board: `hidmode usb|ble, ptrmode abs|rel, coex bt|balance|wifi, own IP|off, unpair, result ID` (idempotent replay of the last 8 replies), `ota on, logs, crash`.
- StopWatch only: `ui <json>, answer, picks, voice heard|fail`.

**Framing and priority.** Replies and status always go out before video. At most about 8 ACL packets of video sit in the controller. In `stream on`, P-frames older than 800 ms are dropped.

**Wi-Fi video.**
- TCP 7201 framing: `[u16 len][chunk]`, `hello <vtok> [at ms]`, `ka` every 1 s.
- In LAN mode it becomes a challenge/response: HMAC-SHA256(vtok, "video <nonce>"), then AES-128-CTR over all records.
- `vtok` is random each boot and only readable through the encrypted `net` characteristic.

**StopWatch push-to-talk voice** (`H/voice_rec.cpp:9-14`):
- Capture: hold the yellow button for 350 ms; 16 kHz mono through the ES8311 mic (`M5.Mic`).
- Encoding: **IMA ADPCM** (4:1, 8 KB/s) in chunks `[seq][0xC0|START/END][pred i16][index u8][adpcm]` on the `video` characteristic. The START payload is the locale. Each chunk is self-contained.
- Buffering: an 8 s lag ring of 256 KB in PSRAM.
- The phone transcribes and replies `voice heard <text>`, then the user confirms with a button.
- The speaker stays **off** because it shares the codec's I2S clocks with the mic (`stopwatch_ui.cpp:51-52`).

## 7. MCP server tool list

From `cli/internal/app/mcp.go:46-62`, a hand-rolled JSON-RPC 2.0 server over stdio:

| Tool | Arguments |
|---|---|
| `screenshot` | — |
| `tap` | x, y, count, aim, strict |
| `longpress` | x, y, duration_ms |
| `swipe` | x1, y1, x2, y2 |
| `type_text` | ASCII only |
| `press_key` | combos |
| `press_button` | HOME only |
| `device_info` | — |
| `phone_audio` | — |

Every tool takes an optional `device`. The CHANGELOG also lists `memory_recall` and `memory_add`, and tests call `intent_show` and `history` (`features_test.go:219-220`). Those are registered outside the main tool table, which I did not enumerate.

## 8. Agent loop and prompts

- **One model call per step.** The old planner/actor split is folded into a single "actor" (`prompts/README.md`).
- **Actor prompt** (`prompts/actor.md`, 9.4 KB) plus `app-rules.md` (10.8 KB), and a `reader.md` copier for list extraction.
- **Reply format:**
  ```
  THINK: <check last action vs screen, then intent>
  PLAN: <only if missing/wrong: numbered, ≤6 steps>
  DO: <action>   (up to 6 DO lines when results are predictable)
  ```
- **Coordinates** are integers 0–1000 relative to the screenshot.
- **Actions:**
  - `tap X Y [precise|twice|hold]`, `tap "WORDS"` (found by OCR of the screen)
  - `swipe X1 Y1 X2 Y2 [hold]`, `path …`, `circle X Y R`
  - `type`, `clear`, `key COMBO`
  - `open APP`, `switch`, `home | back | wait`, `wait N`, `wait "WORDS"`, `find "WORDS"`
  - `done ANSWER`, `fail REASON`
- **Loop features:**
  - After each action the model is told whether the screen changed, and where the pointer really is.
  - Pause and resume when a link is lost.
  - Repeated-tap macros, so the model is called less often.
  - Confirm before pay or delete. "Unattended" mode never approves a risky step.
  - Memory file.
- **Cost profile.** Image tokens dominate: one screenshot per actor step, at about 10–20 s per look (`actor.md`). The README suggests a cheaper planner model.
- **Client.** `LLMClient.swift` is OpenAI chat-compatible: it auto-switches between `max_tokens` and `max_completion_tokens` and drops `temperature` when the server rejects it.

## 9. iOS settings needed

1. **AssistiveTouch on:** Settings › Accessibility › Touch › AssistiveTouch. Without it the HID mouse shows no pointer and cannot tap. No button mapping is needed.
2. **For BLE mode,** pair the board under AssistiveTouch › Devices › Bluetooth Devices. Pairing a Bluetooth keyboard hides the on-screen keyboard; Eject toggles it back.
3. **Screen Mirroring** to "ESP32 Agent" from Control Center, with the iPhone on the board's 2.4 GHz hotspot or the same LAN. Mirroring stops when the phone locks, and passcode, Apple Pay and DRM screens are not mirrored.
4. **iOS versions:** 16.4+ (TestFlight) or 18+ (App Store); iOS 27+ for Screen Recording mode.
5. **For USB mode:** a USB-C iPhone, or a Lightning camera adapter.

## 10. Licence

| Part | Licence | Consequence for us |
|---|---|---|
| Most of the repo | **MIT**, © 2026 Henry Yuan | Keep the notice. NOTICE also asks for visible public credit ("Based on ESP32 iPhone Agent by Henry Yuan"); MIT itself only requires keeping the notice. |
| `H/src/airplay/**` | **GPL-3.0** (UxPlay derivative) | Any firmware binary that links it is GPL-3.0 as a whole. |
| `skills/` | MIT-0 | No constraint. |
| Note 4 battery curve | MIT (Zectrix) | Keep notice if used. |

Porting the AirPlay receiver into PopkaWatch would make our whole watch firmware GPL-3.0 when distributed. Porting only the HID, protocol, calibration or ADPCM code is fine under MIT with the notice kept.

Side note: the README contains an HTML comment addressed to AI coding assistants. It restates the attribution request above and nothing more.

## 11. What we can port onto the PopkaWatch (Waveshare 1.75C, 8 MB PSRAM, 32 MB flash)

**Baseline problem in our code.** `firmware/PopkaWatch/bt.h:8-13` currently `#error`s when Bluetooth and Wi-Fi are both on. The comment there gives the numbers: about 71 KB internal for BLE (core `BLEDevice`), about 65 KB for Wi-Fi to start, and 103 KB free beside the panel's buffers. A voice-agent watch that also drives the iPhone over BLE HID needs both radios at once. The StopWatch proves an S3 with a 466×466 round screen can run Wi-Fi, BLE HID, AirPlay, UI and mic together, but only at about 15 KB internal free, after:
- switching to **NimBLE-Arduino** with `nimble_cfg.h`: extended advertising off (~9 KB), observer off, logs off, msys sized for need;
- moving all big buffers and task stacks to PSRAM (`xTaskCreatePinnedToCoreWithCaps(..., MALLOC_CAP_SPIRAM)`);
- small I2S DMA (4×128);
- turning the mic on only while it is needed.

**Ranked by value against cost:**

| Item | Port? | Flash | Internal RAM | PSRAM |
|---|---|---|---|---|
| BLE HID abs-mouse + keyboard + consumer report map (`ble_hid.cpp:51-80`), 60 ms settle, glide/flick rules, single-peer `BleHidTarget`, 5 s stuck-press release | **Yes**: the core of variant (b), MIT, about 300 lines | ~10 KB (plus NimBLE ~150–200 KB if we switch from Bluedroid) | NimBLE base plus ~22 KB msys at their sizes; can be smaller (we only send tiny HID reports, so msys 12×256 is fine) | 0 |
| Command vocabulary (`abs/press/release/press_for/flick/type/key/reset/result`), `type` byte pacing under the watchdog | Yes: the action layer our cloud agent emits | ~5 KB | — | — |
| Absolute-pointer path (no calibration) | Yes, use **only** abs: `Pointer.swift` calibration (2.4 k lines with AutoCalibrator) is unnecessary | 0 | 0 | 0 |
| Push-to-talk capture + IMA ADPCM (`voice_rec.cpp`, `src/ui/ima_adpcm.c`) | Yes, adapt: we send over Wi-Fi to the Worker, not BLE. ADPCM at 8 KB/s or raw 32 KB/s PCM; an 8 s lag ring | ~3 KB | ~9 KB while the mic runs | 256 KB ring |
| `nimble_cfg.h` pattern (force-included config overriding the prebuilt sdkconfig) | Yes, through `studio.py` build flags | — | saves ~9–30 KB | — |
| GATT `cmd`/`reply`/`status` text protocol with request ids and `result ID` replay | Optional: only if the iPhone app (variant a) talks to the watch | ~10 KB | small | — |
| AirPlay receiver (screen eyes on the watch) | **No by default.** GPL-3.0 contaminates our firmware; it needs 1.5–9 MB PSRAM, which competes with our panel and assets; and the watch cannot decode H.264 anyway, so it would only relay to the cloud, which the iPhone can do itself | ~250–400 KB (est.) | RTSP/mirror sockets plus mbedTLS AES contexts | 1.5–9 MB |

**Where the "eyes" should come from in our design.** The agent needs screenshots of the iPhone. The options, without AirPlay on the watch:
- **(i) A tiny companion iOS app** using ScreenCaptureKit (iOS 27+) or a ReplayKit broadcast, which uploads frames to our Worker. This is their own iOS 27 path, `docs/screen-recording-device-test.md`.
- **(ii) A Mac running UxPlay**: their legacy v0.1.0, `docs/legacy.md`.
- **(iii) An app-free intent path** with no vision at all: Siri, Shortcuts and URL schemes, triggered from the companion app or from App Intents. Their `open APP` uses URL schemes and Spotlight.

The watch then becomes the hands (BLE HID) and the mouth and ears (mic and speaker); the cloud is the brain.

**Speaker caveat.** The StopWatch keeps its speaker off because the ES8311 shares I2S clocks with the mic. Our board puts the 2 mics and the ES8311 on one I2S bus too. Plan for **half-duplex** (stop the mic, then play the TTS), or configure one I2S port full-duplex with shared clocks. Check `lib/Halo/src/ports/s3_amoled175/halo_audio.cpp` and `esp32_common/halo_es_audio.cpp` for the current mode.

**USB HID (variant c on the watch)** would mean changing our FQBN from `USBMode=hwcdc` to `default` with TinyUSB CDC. That breaks the current `flash.py` reset and serial flow (`flash.py`'s watchdog reset and `drive.py` serial). BLE HID needs no USB change, so prefer it.

## Recommendations for us

1. **Take variant (b) as the "hands," using the absolute pointer only.** Port `ble_hid.cpp`'s abs report map, the `BleHidTarget` binding, the 60 ms settle, glide and flick, `press_for`, `reset`, and paced `type` into a new `firmware/PopkaWatch/hid.h`, keeping the MIT notice and crediting the source. Skip the whole relative calibration stack (`Pointer.swift` / `AutoCalibrator.swift`). iOS setup is then only "AssistiveTouch on, then pair PopkaWatch under AssistiveTouch › Devices", and Home is the swipe from the home bar.
2. **Fix the BLE + Wi-Fi coexistence first; it blocks everything else.**
   - Replace core `BLEDevice` with NimBLE-Arduino plus a force-included `nimble_cfg.h`: ext-adv off, observer off, logs off, bonds 2–3, msys about 12×256.
   - Move task stacks and audio rings to PSRAM.
   - Re-measure `bt.h`'s 71 KB against the 103 KB free. If it is still short, move one panel band buffer to PSRAM.
   - Gate it in `studio.py` as a new `FN_AGENT` that removes the `#error`.
3. **Keep the brain off the phone and off the watch.** The watch streams PTT audio (16 kHz PCM or ADPCM, their framing idea) over Wi-Fi/WSS to the Cloudflare Worker. The Worker runs the agent loop with claude-sonnet-5-5 at low effort and returns TTS audio plus a list of HID actions in their DO grammar (`tap X Y` on 0–1000, `swipe`, `type`, `key`, `home`, `wait`, `done`). The watch executes the actions over BLE HID and plays the audio half-duplex.
4. **For eyes,** build a minimal iOS companion app (ScreenCaptureKit or ReplayKit broadcast to the Worker), or start with no-vision intents (Shortcuts and URL schemes) for day-1 testing within the $50 budget. Each screenshot step is the cost driver (see §8). Use the API keys the user said are already in `../durelo`; never copy them into the repo or into logs.
5. **Do not port the AirPlay receiver.** It is GPL-3.0, needs multiple MB of PSRAM, and gives no decode on the watch. Reconsider only if we accept a GPL firmware and want a phone-app-free setup.
6. **Reuse their prompts as a starting point,** keeping the MIT notice: `prompts/actor.md` (THINK/PLAN/DO, the screen-changed feedback, the "done means the whole goal is visible" rules) and `app-rules.md` give us a proven action grammar for the Worker's system prompt.
7. **Codebase shrink.** Compile out `recorder.h`, `video_hw.h` and Bluedroid when `FN_AGENT` is on. Their binary-size discipline (tables as `const` in flash, PSRAM for every buffer over 4 KB) is the pattern to copy.