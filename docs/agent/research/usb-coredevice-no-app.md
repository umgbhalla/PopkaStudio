# Can a USB-attached device alone see and control an iPhone through Apple's developer services (no app on the phone)?

Sources: pymobiledevice3 at `f6ddc0e` (2026-11-30) and go-ios at `ce32dae` (2026-11-20) in `/Users/zeus/hub/iphone-agents/`, both read only, never run. Also the actell and esp32-iphone-agent docs, and Apple's Device Hub docs. Paths below are relative to each repo.

## 0. The point that decides everything: which end is USB host

- **ESP32 as USB device (iPhone is host).** This is actell's ESP32 route: the ESP32 exposes CDC-NCM, and "pairing identity, authentication, CoreDevice requests, media handling and the Agent run in the iPhone App" (`actell/devices/esp32/README.md`, top). iOS does not serve lockdownd/usbmux to a USB peripheral, so this topology always needs an app on the phone.
- **ESP32 as USB host (iPhone is device), the Mac's role.** This is the only no-app path. The ESP32 must:
  - supply VBUS / present as DFP (Rp on CC);
  - drive the iPhone's usbmux vendor bulk interface;
  - do lockdown TLS with a pairing record;
  - run the tunnel, RSD (HTTP/2 + RemoteXPC) and DTX.

  The ESP32-S3 OTG port is **full-speed only (12 Mbit/s)**. It shares one PHY with USB-Serial-JTAG, so the watch loses USB serial debugging (`actell/devices/esp32/docs/HARDWARE.md`). Whether the Waveshare 1.75 board can source 5 V VBUS on its USB-C needs a check of its schematic. I did not verify it.

## 1. What each service gives with no app, by iOS version

| Capability | iOS 16 | iOS 17.0–17.3 | iOS 17.4–18.x | iOS 26 | iOS 27 |
|---|---|---|---|---|---|
| Transport to dev services | lockdown/usbmux | RSD over RemotePairing **QUIC** tunnel on USB-NCM | lockdown `CoreDeviceProxy` TCP tunnel; QUIC removed in 18.2 | same as 18 | same; cryptex DDI needs RSD |
| DDI | shared signed DMG, no TSS | personalized DMG + TSS | personalized + TSS | personalized + TSS | **Cryptex1 DDI via cryptexd** + TSS |
| Screenshot | screenshotr; DVT `takeScreenshot` | DVT screenshot | DVT screenshot | DVT screenshot | DVT, plus `coredevice.screencaptureservice` (PNG) |
| Live video | none | none | none | stream starts but never sends a frame (black) | `coredevice.displayservice` HEVC/AVC RTP |
| AX tree read | axAuditDaemon (focus walk) | `.shim.remote` | same | same | same, plus `remoteAXService` deep snapshot |
| Tap / drag / swipe | none | none | none | none (see note) | `hid.universalhidservice`, needs a live media stream |
| Typing | none | none | none | none | virtual HID keyboard (`createService`) + `pasteboardservice` |
| Hardware buttons | none | none | none | none | `hid.indigo` (home, lock, volume, action) |
| App list / launch / kill | installation_proxy (no DDI); DVT processcontrol launch/kill | `coredevice.appservice` | appservice | appservice | appservice |

Note on iOS 26 touch: none is my inference. Touch needs a live display stream, and on 26 the stream never sends frames.

Evidence:
- **Service availability comes from the DDI, not from iOS.**
  - `pymobiledevice3/remote/ddi_services.py:~33-55` lists `coredevice.displayservice`, `hid.indigo`, `hid.universalhidservice`, `screencaptureservice`, `pasteboardservice`, `devicecontrol` and `locationservice` as first shipped in DDI build **27A5194q**, the Xcode 27 DDI. `appservice` dates from 15A5160n.
  - go-ios `ios/hid/hid.go:1-2,26-29`: "iOS 27+: an iOS 18 device answers CoreDeviceError 9021, and below 27 the service is not in RSD at all. The Developer Disk Image must be mounted, because dtuhidd ships in the image."
  - go-ios `ios/screencapture/screencapture.go:7`: "provided by the developer disk image of iOS 27 and later".
- **Video gate:** `remote/core_device/display_service.py:~45-55`, `VIDEO_STREAM_MIN_VERSION = Version("27.0")`: "Older versions accept the start request and the HID input, but never send a frame."
- **Touch needs a live stream:** `remote/core_device/hid_service.py:~95-110` says: "**Authentication gate — an active media stream is required.** Without one, dtuhidd publishes our HID surfaces as `authenticated: NO … eventSource: externalAccessory` and backboardd silently drops every digitizer event… Firing `action.mediastreamstart` flips those flags to YES."
  - So even a "tap only" agent must keep the RTP stream running and carry it over the link, though the frames can be thrown away. pymobiledevice3's own notes measure Device Hub's stream at about 5.5 Mbit/s (`remote/core_device/MOTION_TEAR_FINDINGS.md`). That is a large share of what full-speed USB can carry; see section 2.
- **Report formats** (`hid_service.py:40-95`):
  - Touchscreen: `_ServiceID 257`, 58-byte report, rid 0x09, up to 5 contacts.
  - Gesture surface: 1281.
  - Virtual keyboard: rid 0x01, needs `createService`, `KEYBOARD_SURFACE_DEFAULT_SERVICE_ID = 0x100002001`.
- **AX press/activate** (`services/accessibilityaudit.py:545-602`, selector `deviceElement:performAction:withValue:`, action `AXAction-2010`). The docstring says it "can only be used for processes that carry the `task_for_pid-allow` entitlement". In practice that means debuggable apps, not arbitrary App Store or system apps, so it is not a general control path.
  - go-ios `ios/accessibility/accessibility_control.go:188-196`: on iOS 27, while inspector selection mode is active, the AX daemon swallows touches. Disable selection mode before injecting taps.
- **AX read:** inspector focus traversal (`accessibilityaudit.py:658-790`, `move_focus`, `iter_elements`). It walks focusable elements one at a time and is slow; it is not a full tree dump.
  - Service names: `com.apple.accessibility.axAuditDaemon.remoteserver` and `.shim.remote` (`accessibilityaudit.py:314-315`).
  - actell reads a deep snapshot over `com.apple.accessibility.axAuditDaemon.remoteAXService`, but limits it to "iOS 27.0, system build 24A437, AX API 26" (`actell/coredevice/docs/ACCESSIBILITY.md`). It is private and tied to one build.
- **Screenshots:**
  - screenshotr is a developer service, so it needs the DDI (`services/screenshot.py:16-19`).
  - DVT `com.apple.instruments.server.services.screenshot` (`services/dvt/instruments/screenshot.py`; go-ios `ios/instruments/screenshot.go:18`). It goes over `com.apple.instruments.dtservicehub` on 17+ (go-ios `ios/instruments/helper.go:16-18,43`).
  - The CoreDevice PNG path is `remote/core_device/screen_capture_service.py` (iOS 27).
- **Apps:** `remote/core_device/app_service.py:19` (`com.apple.coredevice.appservice`) provides `list_apps` (:24), `launch_application` (:58), `list_processes` (:98) and `send_signal_to_process` (:195, which is kill). Before 17, use DVT `launch`/`kill`/`applist` (`cli/developer/dvt/__init__.py:187,269,341`).

## 2. CLI equivalents (what a host would run)

**pymobiledevice3** (`cli/developer/core_device.py`):
- Screenshot: `developer core-device screen-capture screenshot out.png` (:595).
- Touch and keys: `universal-hid-service tap|drag|swipe|multi-tap|type|key|session` (:864, :886, :966, :1055, :1125, :986).
- Buttons: `hid button` (:712).
- Video: `display serve-web` / `serve-vnc` (:1232, :1381).
- Apps and state: `launch-application`, `list-apps`, `list-processes`, `send-signal-to-process`, `get-lockstate`, `paste` (:301, :495, :346, :365, :413, :421).
- Other services:
  - DVT screenshot: `developer dvt screenshot` (`dvt/__init__.py:482`).
  - Accessibility: `developer accessibility list-items|element-attributes` (`accessibility/__init__.py:140,156`).
  - Setup: `mounter auto-mount`, `amfi reveal-developer-mode|enable-developer-mode`, `lockdown start-tunnel` (17.4+, `cli/lockdown.py:351`), `remote tunneld`.

**go-ios** (`main.go`): `ios screenshot [--stream]` (:146), `ios hid button …` (:98), `ios ax` (:75), `ios image auto` (:104), `ios devmode enable|get|reveal` (:87), `ios tunnel start [--userspace]` (:164).

**ESP32 bandwidth.** A full-speed link probably moves about 8–9 Mbit/s in practice. That is my estimate, not measured here; actell sized its video around NCM bandwidth (`actell/coredevice/docs/COMPATIBILITY.md`). So the stream that touch needs is workable at best. A PNG screenshot of about 1–3 MB takes roughly 1–3 s.

## 3. Requirements in detail

- **Pairing / trust.** The host sends lockdown `Pair`, which brings up the "Trust This Computer?" dialog. On iOS 17+ the user must also enter the passcode. No Mac is needed; the ESP32 or a relay can do this.
  - The resulting record holds HostID, SystemBUID, the host cert and key, and the escrow bag.
  - It persists across reboots until the user resets Location & Privacy or "Reset trusted computers".
  - Services that need the pairing record also generally need the phone to have been unlocked once since boot (BFU/AFU). That comes from general knowledge of iOS; I did not check it in this code.
- **Developer Mode** (iOS 16+, `lockdown_service_provider.py:13`, `DEVELOPER_MODE_MIN_VERSION = 16.0`):
  - `amfi` action reveal (`services/amfi.py:44-56`) makes the toggle appear in Settings › Privacy & Security.
  - action enable (`amfi.py:58-121`) works **only if no passcode is set**. Otherwise AMFI returns "Device has a passcode set", which maps to `DeviceHasPasscodeSetError` (:88-91).
  - Flow: enable → automatic reboot → post-restart accept (:130-141). With a passcode: reveal, then the user flips the toggle, reboots and confirms with the passcode.
  - **Developer Mode survives reboots.** No Xcode is needed.
- **DDI:**
  - iOS 16: shared signed DMG, no TSS.
  - 17.0–26: personalized DMG (`mobile_image_mounter.py:357`). The host asks the device for ECID, nonce and personalization identifiers, then gets an IM4M from **Apple's TSS server, so internet is required** (`get_manifest_from_tss`, :454).
  - 27+: only the Cryptex1 DDI via `cryptexd`, and only over an RSD tunnel (:364 `CRYPTEX_IMAGE_MIN_VERSION = 27.0`, :733-770; `services/cryptexd.py:559 auto_install_ddi`). The images download from the DeveloperDiskImage repo, so no Mac or Xcode is needed.
  - **The DDI does not survive a reboot.** It must be re-personalized and re-mounted after every boot, with a fresh TSS ticket.
- **Tunnel:**
  - 17.0–17.3: RemotePairing over the USB-NCM interface (SRP pairing + QUIC), the hardest to embed.
  - 17.4+: `com.apple.internal.devicecompute.CoreDeviceProxy` over lockdown (`remote/tunnel_service.py:1395-1396`). This carries raw IPv6 over the lockdown TLS stream, so the host needs a userspace IPv6/TCP stack (go-ios `ios/tunnel/userspace_tunnel.go`, `tunnel_lockdown.go`).
  - 18.2+: QUIC removed, TCP only (`tunnel_service.py:730`).
- **Over Wi-Fi after pairing on USB:** possible. You create a RemotePairing record (`lockdown remotepairing --pair`, `cli/lockdown.py:373`). The phone then advertises `_remotepairing._tcp` on the LAN, which `tunneld` picks up (`tunneld/server.py:381`).
  - The host has to be on the same LAN.
  - A Cloudflare Worker cannot accept inbound connections, so an on-LAN relay (the ESP32 or a box) is still needed.
  - The DDI still has to be mounted every boot.
- **Locked phone:**
  - AX reports no elements while locked (`cli/developer/accessibility/__init__.py:60-67`).
  - "A locked device won't start a fresh DisplayService session" (`remote/core_device/screen_stream.py:873-878`), so touch, which needs the stream, is unusable when locked. pymobiledevice3 keeps a power assertion to stop auto-lock during a session.
  - You cannot unlock a passcode-locked phone this way.
- **Visible side effects:** while streaming, iOS shows a screen-sharing indicator and blocks the camera and microphone ("observed remotely", `display_service.py:265-272`). Error 9022 means an app is already holding the camera or mic (:20).

## 4. A feasible design for this watch

Do not port pymobiledevice3 to the ESP32. Make the watch a **USB-host relay**:
- The iPhone's usbmux vendor interface is bridged to a WebSocket over the watch's Wi-Fi.
- On the other end, a stateful process runs the stack: lockdown TLS, the tunnel, RSD/XPC, DTX, TSS, DDI streaming and the HID reports. That could be pymobiledevice3, go-ios, or jkcoxson/idevice (Rust), in a Cloudflare Container or Durable Object, or on any server.
- pymobiledevice3 already accepts a remote usbmux address (`usbmux_address`, seen in `services/amfi.py`).
- Claude in the Worker then calls screenshot, tap, type and launch as RPCs.

This also explains why actell put an app on the phone: it avoids the USB-host, VBUS and per-boot DDI problems.

## Verdict

- **Seeing the screen without an app: yes on iOS 16–27.**
  - Screenshots via screenshotr or DVT, and on iOS 27 a PNG capture service plus live video.
  - AX focus-walk read.
  - App list, launch and kill.
- **Controlling it without an app (tap, type, swipe, buttons): yes only on iOS 27 or later.** It goes through the Xcode-27 DDI's `dtuhidd`: `universalhidservice`, the virtual keyboard and `indigo` buttons. Conditions:
  - Developer Mode is on.
  - The phone is trusted and paired.
  - The DDI was mounted since the last reboot, which needs internet for TSS.
  - A display media stream is kept running.
  - The phone is unlocked.
  - The user can see the screen-sharing indicator, and the camera and mic are blocked while it runs.
- **iOS 16–26: no general control without installing something.** Typing and touch injection need XCUITest/WebDriverAgent, which is an app install. AX press only works on processes with `task_for_pid-allow`.
- **The developer-free alternative on any recent iOS** is the esp32-iphone-agent route: ESP32 as USB/BLE HID mouse and keyboard with AssistiveTouch on, plus AirPlay Screen Mirroring to the board for the picture. It needs a one-time Settings change and the user starting mirroring; no app is required if the brain is off-phone.
- **With the watch as a USB device (its current mode): no**, whatever the iOS version.

## Exact requirements list

1. The iPhone runs **iOS 27+** for control. iOS 16+ is enough for screenshots, AX read and app launch/kill.
2. The watch's ESP32-S3 runs as a **USB OTG host**, giving up USB-Serial-JTAG. It supplies VBUS / DFP role on USB-C (check the board's power path). Lightning iPhones also need a camera adapter.
3. A host-side stack on the watch or behind a relay:
   - usbmux;
   - lockdown TLS (RSA pair record);
   - 17.4+ `CoreDeviceProxy` TCP tunnel with a userspace IPv6/TCP stack (QUIC only for 17.0–17.3);
   - RSD + HTTP/2 RemoteXPC;
   - DTX/NSKeyedArchiver for DVT and AX;
   - RTP receive (it can discard the frames).
4. **Trust pairing once**: tap Trust on the phone and enter the passcode. The pairing record must be stored securely.
5. **Developer Mode on**, once; it persists:
   - with no passcode: `amfi enable`;
   - with a passcode: `amfi reveal`, then the toggle in Settings, reboot, confirm with the passcode.
6. **DDI after every boot**:
   - iOS 27: Cryptex1 DDI via `cryptexd` over the RSD tunnel;
   - iOS 17–26: personalized DMG.
   - Either way the TSS ticket comes from Apple, so internet is needed and the image bytes must be streamed to the phone.
7. The phone is **unlocked** (and unlocked once since boot), with auto-lock held off by a power assertion during sessions.
8. For touch and typing, a **live DisplayService media stream**, plus AX selection mode disabled on iOS 27.
9. Optional Wi-Fi operation: a RemotePairing record and the phone on the same LAN as the relay. Still subject to items 6 and 7.
10. No Mac and no Xcode are needed at any step. Every one of these services is private and undocumented; one interface (`remoteAXService`) is already pinned to iOS 27.0 build 24A437 (`actell/coredevice/docs/ACCESSIBILITY.md`), so expect breakage on iOS updates.