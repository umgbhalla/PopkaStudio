# iPhone control and observation from the PopkaWatch (ESP32-S3) or a backend: the options ranked (2026-11-30)

Repos I cloned and read, without running any of their code, are under `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/repos/`. Below, `REPOS/` stands for that folder.

## 0. Hard constraint in our own firmware (read first)

`/Users/zeus/hub/PopkaStudio/firmware/PopkaWatch/bt.h:8-13`:
> Bluetooth keeps ~71 KB of internal memory, Wi-Fi needs ~65 KB to start, and next to the panel's buffers there are 103 KB free — both on crashed at the first frame
> `#error "Bluetooth and Wi-Fi don't fit in internal memory together"`

The core is 3.3.11 (`.tools/esp32-platform-3.3.11.txt`). Its prebuilt sdkconfig (`.tools/arduino-s3/toolchain/esp32s3-libs/qio_opi/include/sdkconfig.h`) has these settings:
- `CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_INTERNAL 1`, `CONFIG_BT_NIMBLE_MAX_CONNECTIONS 3`, `MSYS_1_BLOCK_COUNT 12`
- `CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM 8`, `DYNAMIC_RX 32`, `SPIRAM_MALLOC_ALWAYSINTERNAL 4096`
- `CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP` is **not** set, so all Wi-Fi and lwIP buffers sit in internal RAM.
- SW coexistence is enabled (`CONFIG_ESP_COEX_SW_COEXIST_ENABLE 1`).

So any variant that needs BLE (HID, ANCS) and Wi-Fi (backend audio) at the same time first needs about 35–40 KB of internal RAM freed. These levers come from a working S3 project that runs BLE and Wi-Fi together, `REPOS/esp32-iphone-agent/hardware/hid_bridge/nimble_cfg.h`:
- Use **NimBLE-Arduino**, which compiles its own host. Force-include a config header (`-include nimble_cfg.h`) that `#undef`s the core's `CONFIG_BT_NIMBLE_*` values. Plain `-D` flags get redefined back by sdkconfig.h.
- `CONFIG_BT_NIMBLE_EXT_ADV 0`. They measured that extended advertising costs "~9 KB of internal RAM in all".
- `CONFIG_BT_NIMBLE_ROLE_OBSERVER 0` (we never scan). Logs off: `CONFIG_BT_NIMBLE_LOG_LEVEL 5`, `CONFIG_NIMBLE_CPP_LOG_LEVEL 0`.
- Keep MSYS small. Their 64×320 pool cost "~22 KB internal RAM" and was sized for video; HID plus ANCS needs the default 12 blocks or fewer. Set `MSYS_2_BLOCK_COUNT 0`, which saves "~8 KB of dead RAM".
- Move our own buffers to PSRAM. They keep frame buffers in PSRAM (`cli_link.cpp:33`).
- Ours: drop the panel to `cfg.buffers = 2` (already done for the Radio, `PopkaWatch.ino:135`) or move one band buffer to PSRAM.
- Untested idea: `CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL` through the same force-include. Only the host's mempools would follow; the controller is prebuilt and stays internal. A full fix (Wi-Fi/lwIP in PSRAM) needs a custom sdkconfig via esp32-arduino-lib-builder or pioarduino hybrid compile.
- Measure with `heap_caps_get_free_size(MALLOC_CAP_INTERNAL)`, as `bt.h:27-35` already logs.

Fallback if the RAM can't be found: time-multiplex. BLE runs while idle (ANCS/AMS/HID). Wi-Fi comes up only for a voice turn. That costs a 1–3 s Wi-Fi association on each turn.

---

## 1. BLE HID from the ESP32 to the iPhone (no app on the phone)

**Libraries for core 3.x**
- **NimBLE-Arduino 2.5.x/2.6.0.** Tags 2.5.1, 2.5.2 and 2.6.0 exist; master is `3.0.0-dev` (`REPOS/nimble-arduino/library.properties`). Two working iPhone-agent firmwares pin it: esp32-iphone-agent on 2.5.x (`android/firmware/hid_bridge/ble_link.cpp:1`), and iphone-agent-harness on core 3.3.11 + NimBLE 2.5.1 + ArduinoJson 7.4.3 (`REPOS/iphone-agent-harness/firmware/IPhoneAutomationHarness/README.md`). Core 3.3.11 is exactly our core.
- `NimBLEHIDDevice` API: `setReportMap`, `getInputReport(id)`, `setPnp`, `setHidInfo`, `setBatteryLevel` (`REPOS/nimble-arduino/src/NimBLEHIDDevice.h:47-61`).
- Not recommended:
  - T-vK/ESP32-BLE-Keyboard: last commit 2024-03, needs `USE_NIMBLE` set by hand, written for the 1.x API.
  - blackketter/ESP32-BLE-Combo: Bluedroid-era.
  
  Both are fine as report-map references only, e.g. `KEY_MEDIA_*` in `REPOS/blecombo/BleComboKeyboard.h:63-78`.

**Report maps proven on iOS**
- **Absolute mouse (report 1)**: 3 buttons, X/Y 0–32767, wheel, with keyboard as report 2 and consumer as report 3. Source: `REPOS/esp32-iphone-agent/hardware/hid_bridge/ble_hid.cpp:56-71`.
  - Taps land where aimed with AssistiveTouch on, no calibration (iPad Air M3, 2026-11-26).
  - Their notes say the **iPhone over BLE with the absolute map is "Not yet"** verified (`docs/hid-mode-switch.md`, "Checked on"). The relative map works on iPhone.
- **Variant**: absolute X/Y 0..10000 plus AC Pan, keyboard, and consumer report 3, where "Core accepts only release and Home usage 0x0040". Source: `REPOS/iphone-agent-harness/firmware/IPhoneAutomationHarness/src/HidReportMap.h` (27 lines, drop-in).
- **Digitizer/pen descriptor (0x05 0x0D)**: works on Android only (`android/firmware/hid_bridge/ble_hid.cpp:53-56`). For iOS, use the absolute *mouse* plus AssistiveTouch.
- **Gotchas from those repos:**
  - iOS ignores AC Home over BLE. Go home with the swipe up from the home bar (`docs/bluetooth-hid.md:52`).
  - iOS caches the report map at pairing. Changing it needs a Service Changed indication or re-pairing (`hid-mode-switch.md`).
  - A dropped link must release held keys and buttons (`ble_hid.cpp` session logic).
  - **A paired BT keyboard hides the iPhone's on-screen keyboard** (`hid-mode-switch.md`, USB mode note). This is a real UX cost on the user's daily phone. Register HID only while an action runs, or advertise HID only on demand.
  - Raise bonds: the core default left too few slots; they use 8 (`nimble_cfg.h`).

**What it can do (keyboard path, no vision needed)**
- With Full Keyboard Access: Tab / Shift-Tab to move, Space to activate, Fn-H for Home, Fn-↑ for the App Switcher, plus a Control Center shortcut (support.apple.com, "Control iPhone with an external keyboard", https://support.apple.com/guide/iphone/ipha4375873f/ios).
- FKA → Commands lets you **map key combos to system actions, including running a Shortcut** (https://blog.ieasyclick.com/en/blog/ios-shortcuts-keyboard-control/). This is the deterministic "watch → keystroke → named Shortcut" bridge, with no screen reading.
- Cmd-Space then type "Spotify" then Enter opens apps through Spotlight. Media and volume go through consumer keys.
- Typing arbitrary text into the focused field works.

**Pointer path**: AssistiveTouch on, absolute mouse. Blind unless you have a screen source (see §4/§5).

**Voice Control**: on-device and offline. Driving it through our speaker is possible but fragile in noise; not worth it next to HID.

**Summary**
- Sees: nothing without a screen source; HID output report only (LEDs).
- Does: keys, shortcuts, Spotlight, FKA, mapped Shortcuts, and pointer taps or swipes with AssistiveTouch.
- Setup: one-time pairing in Settings → Accessibility → Touch → AssistiveTouch → Devices (for the pointer), or the plain Bluetooth list (keyboard). Turn on FKA and map commands.
- Latency: one report per BLE connection interval (about 15 ms on iOS). A Spotlight-launch macro takes about 1–2 s.
- Reliability: high for keyboard macros; pointer without vision is open-loop.
- iOS 18/26/27: works on all. AC Home is ignored over BLE.

## 2. ANCS + AMS + CTS: "real smartwatch" with no app

- **ANCS** (UUID `7905F431-…`) gives notifications and actions.
  - Example code: `REPOS/nimble-arduino/examples/ANCS/ANCS.ino`, with the Notification Source / Control Point / Data Source UUIDs at lines 5-8 and category decode below that.
  - Full library: `REPOS/esp32-ancs` (Smartphone-Companions, last commit 2025-10; uses the core BLE, needs porting to NimBLE).
  - The watch is a GAP peripheral and a GATT *client*. It must **bond**, solicit the ANCS UUID in its advertising, and iOS then shows "Share System Notifications" for the device.
  - It can read title, message and app id, and **perform positive/negative actions**: answer or decline calls, dismiss, and app-defined actions.
- **AMS** gives now-playing (track, artist, elapsed) and remote commands (play/pause, next, volume, repeat). Spec: https://developer.apple.com/library/archive/documentation/CoreBluetooth/Reference/AppleMediaService_Reference/Specification/Specification.html. NimBLE client code: https://github.com/Barbedx/NimBLE-AMS-CNTRL-01/blob/master/src/apple_media_service.cpp.
- **CTS (0x1805)** is exposed by the iPhone to bonded accessories. That gives exact time over BLE, which **would fix our open "boot clock blank until NTP 20-30 s" bug** without Wi-Fi.
- iOS 26.3 adds EU-only "Notification Forwarding" for third-party wearables (https://9to5mac.com/2025/12/15/ios-26-3-beta-notification-forwarding; rules: https://macrumors.com/2026/03/31/apple-sets-privacy-rules-live-activities-alerts). ANCS still works worldwide and needs no app.

**Summary**
- Sees: every notification, now-playing, time.
- Does: notification actions, media control.
- Setup: one pairing. Reliability: very high; this is what Garmin and Pebble use. Latency: under 100 ms.
- RAM: shares the same NimBLE stack and connection as HID, so it costs almost nothing extra.
- For the agent: notifications become context ("read my last message"), and a pushed notification's action can be fired from the watch.

## 3. USB HID (TinyUSB) from the S3

- Our board's FQBN uses `USBMode=hwcdc,CDCOnBoot=cdc` (`boards/amoled175/board.json`), which is the USB-Serial-JTAG block. HID needs `USBMode=default` (the TinyUSB OTG controller).
- A CDC + HID composite device then works. esp32-iphone-agent ships it, with a catch: "the core runs `USB.begin()` in `app_main()` before `setup()`, and TinyUSB refuses an interface added later". So the descriptor must be fixed in a static constructor (`docs/hid-mode-switch.md`, `hid_dual.cpp`).
- Costs to us:
  - We lose the JTAG serial that `flash.py`, `drive.py` and the watchdog-reset flow depend on.
  - A crash kills the CDC.
  - **The watch has to be cabled to the iPhone**, which rules it out on the wrist.
- Same iOS behaviour as BLE (absolute mouse plus AssistiveTouch). USB lets AC Home work.
- **Rank: last for us.** Only useful as a desk "dock" mode.

## 4. iPhone-side approaches

- **Shortcuts as the action API.**
  - Personal automations fire on device-local triggers: time, NFC, **Bluetooth device connects/disconnects** (our watch can be that device), Wi-Fi, Focus, message received.
  - There is no native inbound webhook.
  - **Pushcut Automation Server** runs shortcuts from a web API with no confirmation, but needs a *dedicated* iOS device with Pushcut in the foreground (https://pushcut.io/support/automation-server). It is a poor fit for the user's daily phone.
  - Plain Pushcut notifications with actions plus ANCS "perform action" from the watch is a possible combination. Whether a notification action can run a shortcut without opening the phone is **unverified**.
  - Scriptable cannot be triggered remotely.
  - Net: put the actions in Shortcuts and **trigger them with an FKA key combo over BLE HID (§1)**. That is the cheapest reliable route.
- **Custom app with accessibility.** iOS has no public cross-app accessibility API.
  - **Poki** (`REPOS/poki/docs/iphone-guide.md`): an on-device agent app.
    - iOS 27+: uses native CoreDevice services.
    - iOS 18–26: uses an XCTest session ("UI Automation" switched on in Developer settings), untested by them on physical iOS 18–26.
    - Requires a one-time Mac or Windows install, Developer Mode, a loopback VPN (LocalDevVPN routing `10.7.0.1`), and a 7-day re-sign on a free account.
  - **Actell** (`REPOS/actell/README.md`, `coredevice/docs/ACCESSIBILITY.md`): CoreDevice over a VPN loopback (`10.7.1.1/10.7.0.1`) or an ESP32-S3 USB-NCM route. It reads the AX tree through `com.apple.accessibility.axAuditDaemon.remoteAXService` raw DTX and is pinned to iOS 27.0 build 24A437. Screenshot and tap are verified; it needs Developer Mode and a personalized DDI. Prototype quality.
- **Screen observation without AirPlay.**
  - **iOS 27 ScreenCaptureKit** inside your own app, with the `screen-capture` background mode and Xcode 27 (`REPOS/esp32-iphone-agent/docs/screen-recording-device-test.md`). An app records its own phone's screen; pair that with BLE HID pointer clicks from the watch.
  - Before iOS 27: ReplayKit broadcast extension (user-started, 50 MB extension limit) or AirPlay.
  - AirPlay to the ESP32 is what esp32-iphone-agent does: an H.264 passthrough receiver on the S3 that forwards to the app over TCP 7201 (README "How it works"). Our watch can't spare the Wi-Fi throughput or RAM next to the panel, so skip it.

## 5. Host-side (Mac or Linux box on the LAN, or the Worker through a relay)

- **pymobiledevice3** (`REPOS/pymobiledevice3`, commit 2026-11-30).
  - iOS 17+ developer services over a no-root userspace tunnel (`docs/guides/ios17-tunnels.md`).
  - **iOS 27+**: `developer core-device display serve-web` gives live video plus tap, swipe, keyboard, hardware buttons (Home, Lock, Siri), audio and clipboard. `universal-hid-service tap/drag` is scriptable (`docs/guides/screen-mirroring.md`).
  - Screenshots: `remote/core_device/screen_capture_service.py:31`.
  - AX focus and press: `services/accessibilityaudit.py:541-685`.
  - Needs Developer Mode, a mounted DDI (`mounter auto-mount`), pairing over USB once, then Wi-Fi.
  - **This is the strongest see-and-act path with no extra hardware**: real screenshots plus native touch, about 100–300 ms per action on the LAN.
- **go-ios** (`REPOS/go-ios`, 2026-11-20): `ios tunnel start`, `screenshot` (also MJPEG), `ax`, `runwda`.
- **WebDriverAgent / Appium** (`REPOS/wda`, 2026-11-20): an XCTest runner listening on `:8100` that serves the full element tree, tap and type. It needs Xcode signing, re-signs every 7 days on a free account, works over Wi-Fi once paired, and its sessions drop after reboot or lock. Fine for development, brittle for daily use.
- **idb**: effectively unmaintained for current iOS. **`xcrun devicectl`**: install, launch, files, and process listing only; no taps or screenshots.
- All host paths need a host that stays on and is reachable from the Worker. Cloudflare can't speak usbmux or RemoteXPC, so a small relay daemon on the Mac would expose pymobiledevice3 to the Worker over a Cloudflare Tunnel or outbound WebSocket.
- **Browser automation (libretto and similar)**: drives web services from the backend instead of the phone. Good for "book / buy / search" tasks with no iPhone involvement. Complementary, not phone control.

---

## Ranking (our case: voice agent on the wrist, the user's own stock iPhone)

| # | Variant | Sees | Acts | Setup | Reliability | Latency | Fit |
|---|---|---|---|---|---|---|---|
| 1 | **ANCS + AMS + CTS** (watch) | notifications, now-playing, time | notification actions, media | pair once | very high | <100 ms | ★★★★★ |
| 2 | **BLE HID keyboard → FKA-mapped Shortcuts / Spotlight / media keys** | – | named Shortcuts, open apps, type text | pair, FKA on, map combos | high | 0.5–2 s | ★★★★☆ |
| 3 | **pymobiledevice3 CoreDevice (iOS 27) via home relay** | full screenshots, AX | native tap, swipe, buttons, type | Dev Mode + DDI + Mac relay | medium-high | 0.1–0.5 s/step plus the model | ★★★★☆ for "do anything" |
| 4 | Poki/Actell on-device CoreDevice | screen + AX | taps | Dev Mode, LocalDevVPN, 7-day re-sign | medium (prototype) | seconds | ★★★ |
| 5 | BLE HID absolute pointer + AssistiveTouch + vision (iOS 27 ScreenCaptureKit app) | needs the app | taps anywhere | app + pairing | medium (AT overlay, keyboard hidden, iPhone-BLE-abs not verified) | 2–5 s/step | ★★☆ |
| 6 | WDA/Appium | tree + screenshot | full | Xcode, re-sign | low-medium | 0.3–1 s | dev only |
| 7 | Pushcut server / Scriptable | – | shortcuts | dedicated phone | – | – | ✗ for the daily phone |
| 8 | USB HID / KVM | – | full | cable to phone, lose JTAG | high | low | ✗ on the wrist |
| 9 | AirPlay → ESP32 | screen | – | heavy Wi-Fi + RAM | – | – | ✗ on our watch |

---

## Recommendations for us

1. **Fix the RAM blocker first.** Nothing below works with Wi-Fi and BLE together until it is fixed.
   - Replace core `BLEDevice` in `bt.h` with NimBLE-Arduino 2.6.0 (2.5.1 is the pinned fallback) plus a force-included `nimble_cfg.h` that sets `EXT_ADV 0`, `ROLE_OBSERVER 0`, `ROLE_CENTRAL 0`, logs off and MSYS_2 at 0. Try `MEM_ALLOC_MODE_EXTERNAL`.
   - Panel `cfg.buffers = 2`.
   - Re-measure internal free RAM with `bt: free internal` logging and Wi-Fi up. Target ≥ 25 KB headroom for TLS and the audio stream.
   - If it doesn't fit, time-multiplex: Wi-Fi only during a voice turn.
2. **Phase 1 (no app, about 1–2 days):** ANCS + AMS + CTS on the watch.
   - CTS closes the boot-clock bug.
   - ANCS notification text goes to the agent as context ("what did X say").
   - AMS lets the agent say "pause the music".
   - Start from `REPOS/nimble-arduino/examples/ANCS/ANCS.ino`.
3. **Phase 2 (action layer, about 1 day):** add the HID keyboard plus consumer report map, taken from `iphone-agent-harness/src/HidReportMap.h` without the mouse.
   - The agent's iPhone tools are a closed set: `run_shortcut(name)` (an FKA-mapped key combo, or Cmd-Space + name + Enter), `open_app(name)`, `media(cmd)`, `type(text)`.
   - The user builds Shortcuts for Messages, Reminders, HomeKit and so on, once.
   - Register the HID service only while a command runs, so the iPhone's on-screen keyboard isn't hidden all day.
4. **Phase 3 (optional "do anything"):** only if the user's iPhone is on **iOS 27**. Run pymobiledevice3 on a home Mac as a relay (screenshot, `universal-hid-service tap`, AX). The Worker calls it as a tool through a Cloudflare Tunnel; Claude does screenshot→act loops. Skip WDA. Don't build the BLE-pointer-plus-vision path unless Phase 3's host requirement is unacceptable.
5. **Skip:** USB HID (the wrist rules it out, and it breaks our flash/serial tooling), AirPlay to the watch, Pushcut server, Voice Control.
6. **API budget ($50 today):** Phases 1–2 are tool-call-only turns, a few hundred to a few thousand tokens each, so the budget covers hundreds of tests. Phase 3 screenshot loops cost much more per step, so cap the image size and keep the step count low. The keys in `../durelo` can be wired into the Worker as secrets. I did not open that folder, and nothing secret is in this report.
7. **Licences:** esp32-iphone-agent is MIT and asks for credit ("ESP32 iPhone Agent by Henry Yuan") if any code is ported (`NOTICE`, `AGENTS.md`). For report maps, take the pattern rather than the file, or keep the notice.