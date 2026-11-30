# Can a USB gadget alone see and control a stock iPhone? Prior art and requirements (2026-11-30, iOS 27)

The harness passed the user's own request through as only "... ?", so I worked from the computed task. I read the local clones and did not run any of their code. Star counts and last-push dates come from `gh api` today.

## Short answer

There are two app-less paths, and they don't overlap:

- **Out-of-band (HID plus a video tap).** The gadget acts as a mouse and keyboard with AssistiveTouch, and the picture comes over HDMI/AirPlay. No Developer Mode and no computer are needed. You can't get the screen over the iPhone's USB port this way: on the ESP32 the eyes are AirPlay over Wi-Fi.
- **CoreDevice developer services (iOS 27).** The gadget behaves like Xcode's Device Hub. It gets the live HEVC screen (`com.apple.coredevice.displayservice`), pixel-exact touch (`com.apple.coredevice.hid.universalhidservice`) and a read-only accessibility tree (`com.apple.accessibility.axAuditDaemon.remoteAXService`). It needs Developer Mode, a one-time PIN pairing and a developer image installed **again after every reboot**.

Actell's code shows the iPhone's RemotePairing and lockdown services can be reached over a USB-NCM link that an ESP32-S3 provides. No project yet runs the whole client on the ESP32 with no app on the phone.

## Ranked prior art

Ranking order: no app on the phone, sees the screen, acts precisely, hardware size.

| # | Project | No app on iPhone | Sees screen | Acts precisely | Hardware | Stars / last push |
|---|---|---|---|---|---|---|
| 1 | **pymobiledevice3** `developer core-device display serve-web` + `universal-hid-service tap/drag` | Yes | Yes, live HEVC (iOS 27+) | Yes, absolute touch | Host computer (Python) | 3118 / 2026-11-30 |
| 2 | **ipb** (ipbtools/ipb), "adb for iPhone" | Yes, "installs nothing on the phone" | Yes, JPEG stream + `ui --deep` AX tree | Yes: tap, swipe, keys, AX `ui press` | Mac with Xcode 27 CoreDevice ≥636 | 14 / 2026-11-10 |
| 3 | **Device Hub iOS** (JaviSoto) | Yes on the *target* (the controller is another iPhone/iPad) | Yes, PNG then HEVC | Yes: taps, drags, keys, buttons | Second iOS 27 device | 47 / 2026-10-21 |
| 4 | **Mapl92/phonemirror** (CoreDevice + MCP) | Yes | Yes | Yes | Mac | 0 / 2026-10-20 |
| 5 | **glassbox** (yoyicue) | Yes, "no code on the device" | Yes, over HDMI (PicoKVM) | Medium: AssistiveTouch pointer, iPad native pointer | PicoKVM + Mac | 11 / 2026-06-15 |
| 6 | **esp32-iphone-agent / Manina** (onehumanbeing) | **No**: brain app on the phone; the board is eyes + hands | Yes, AirPlay to the board over Wi-Fi, H.264 passed through | Medium: relative pointer, re-homed by "wiggle and find" | **$7 XIAO ESP32-S3** (also an M5 StopWatch) | 5623 / 2026-11-30 |
| 7 | **Actell** (ja1chen) | **No**: agent app on the phone; the ESP32 is an NCM relay | Yes, CoreDevice screenshot/video | Yes, CoreDevice touch | ESP32-S3 (NCM) or a VPN loopback | 129 / 2026-11-29 |
| 8 | **Poki** (JosssphZhou) | No: on-phone app, sideloaded; Developer Mode + "Automation Mode" + LocalDevVPN | Yes | Yes | Phone only, after installing from a computer | 2352 / 2026-11-30 |
| 9 | **mirroir-mcp** (jfarcand) | Yes, and no Developer Mode | Yes, through macOS iPhone Mirroring | Medium | Mac (Apple Silicon, same Apple Account) | 446 / 2026-11-30 |
| 10 | **go-ios** (danielpaulus) | Partly: `ios ax`, `screenshot`, `hid` (cmd_device_hid.go) need no app; `runwda` installs **WebDriverAgent, which is an app** | Yes | Via WDA, or HID buttons | Host computer | 2357 / 2026-11-20 |
| 11 | **WebDriverAgent / Appium**, **meta/idb**, **alibaba/tidevice** | No: an XCTest runner app, signed | Yes | Yes, plus the element tree | Mac (idb), any host (tidevice; stale for iOS 17+) | 1998 / 5436 / 2605 (tidevice last push 2025-11-21) |
| 12 | **quicktime_video_hack** (danielpaulus) | Yes (QuickTime USB screen-capture protocol) | Yes, H.264 | No input | A USB **host** | 645 / 2026-05-29 |
| 13 | iEasyClick-style "OTG/BT HID" farm dongles | HID only; their scripts usually run in a proxy app | Usually through an app or screen capture | Pointer | Dongle | vendor blog (blog.ieasyclick.com), marketing |
| — | **idevice** (jkcoxson), Rust | It's a library: used by StikDebug (3347 / 2026-11-20), SideStore (7806), Device Hub and Actell | — | — | Runs on iPhone through LocalDevVPN (201★) | 606 / 2026-11-22 |

## Evidence by family

**CoreDevice on iOS 27 is the only path that is both app-less and precise.**
- `pymobiledevice3/remote/core_device/display_service.py:44`: `VIDEO_STREAM_MIN_VERSION = Version("27.0")`. The service is `com.apple.coredevice.displayservice` (line 68).
- Touch: `hid_service.py:445`, `com.apple.coredevice.hid.universalhidservice`. A tap is a 58-byte report `0x09` to `_ServiceID 257` (per the header comment in that file). `com.apple.coredevice.hid.indigo` (line 411) handles buttons.
- Requirements (`docs/guides/screen-mirroring.md`): "iOS 27 or later … Developer Mode … DeveloperDiskImage mounted". The `cli-recipes.md` Developer Mode and DDI section adds that the image is "needed again after every reboot".
- From iOS 27 the developer image is a **Cryptex1 DDI installed over cryptexd** and needs an RSD tunnel (`mobile_image_mounter.py:359-371`). It is personalized against Apple's TSS (`pymobiledevice3/restore/tss.py`).
- Device Hub's ProtocolSecurity.md gives the whole stack: Bonjour, then pair-verify (Ed25519/X25519, SRP, HomeKit-style TLV), a TLS 1.2-PSK RemotePairing listener, a TLS-PSK CDTunnel, userspace TCP/IP, RSD, then screenshot, display and HID. Its v1 "never mounts … never contacts TSS": Xcode has to prepare the image first.
- The UI tree without XCTest is read-only. Actell `coredevice/docs/ACCESSIBILITY.md:18` uses `remoteAXService` over raw DTX, gated to iOS 27.0 build **24A437**, AX API 26. ipb adds `ui press` on top of it.

**Actell shows the USB transport works from an ESP32.**
- `devices/esp32/docs/HARDWARE.md`: the iPhone is the USB host and the ESP32-S3 is a USB NCM device (GPIO19/20). The firmware is at 192.168.7.1 and the phone at .2.
- `coredevice/docs/INTEGRATION.md`: the ESP32 forwards to the iPhone's **RemotePairing listener and lockdownd at `.2:62078`** on that NCM link (ports 28766/28767 are in `shared/ncm/developer_service.c:24`).
- `COMPATIBILITY.md` reports that on the real link it once completed authentication, video screenshots and a real button touch.
- `PAIRING.md:5`: pairing is done by **advertising `_remotepairing-pairable-host._tcp`**. "The system actively connects", and the user confirms a passcode/PIN in the system Developer Mode screens.
- So all the cryptography runs in the iOS app and the ESP32 only forwards bytes. Nothing in the protocol requires that split, though: the ESP32 could be the client itself. That is an inference and has not been demonstrated.
- `docs/PROJECT-TODOS.md` lists getting, personalizing and mounting the DDI, and preparing again after a reboot, as **not yet automated**.

**HID families: no app, but no eyes over USB.**
- esp32-iphone-agent: "USB HID mouse + keyboard … With AssistiveTouch on, the mouse moves an on-screen pointer". The eyes are the board acting as an AirPlay receiver on its own hotspot. iOS 16.4+ (iOS 18+ for the App Store build). Lightning phones need the camera adapter.
- The pointer is relative, so precision comes from closed-loop vision ("wiggles the pointer, finds it on screen and corrects the miss").
- Over the cable, HID gives input only. The gadget gets nothing back except what AirPlay or HDMI provides.

**Apple's own remote features don't open to third parties.**
- macOS iPhone Mirroring needs an Apple-Account Continuity identity and is a Mac-only client. Third-party tools (mirroir-mcp) drive the Mac app rather than speak the protocol. One experimental Rust reimplementation (iphone-mirror-rs) turned up in search, but it is incomplete and I couldn't verify it.
- Continuity/Universal Control keyboard sharing is Apple-to-Apple only.
- Xcode 27 Device Hub is the sanctioned version of the CoreDevice path, and idevice has reimplemented it.

**idevice on embedded or on a phone.**
- On a phone: yes. StikDebug, SideStore, Device Hub and Actell all run it there.
- On an ESP32: not as it ships. It is `std` + `tokio` with `rustls`/`ring` or `openssl` (`idevice/Cargo.toml`). The `tunnel_tcp_stack` userspace TCP stack, SRP and Ed25519 are pure Rust.
- A port to `xtensa-esp32s3-espidf` (std, tokio current-thread) means replacing the TLS backend (`ring` targets on xtensa are doubtful; mbedTLS PSK instead) and handling mDNS. I found no issues or ports for this, so it is plausible but unproven.

## What an app-less ESP32-S3 plug-in would need

1. **USB role.** Use the same topology as Actell: the watch is the device (Rd on CC) and the iPhone is the host and powers it. Switch the S3 from USB-Serial-JTAG to TinyUSB OTG; they share the PHY, so serial debugging over that port is lost (HARDWARE.md).
   - The other topology has the ESP32 as host, using usbmux plus the classic Trust dialog, or QuickTime capture. It needs the watch to supply VBUS and present Rp, and the S3 host is **full-speed only (12 Mbit/s)**.
2. **Transport.** NCM over full-speed USB. Actell had to "adapt to NCM bandwidth" (VIDEO-GEOMETRY.md). Expect a few Mbit/s, which means one PNG screenshot every few seconds rather than smooth 60 fps HEVC. A Worker can't decode HEVC natively anyway, so send PNG screenshots, which Claude can take directly.
3. **Protocol on the S3.** mDNS advertise/browse; SRP-3072 pairing with Ed25519/X25519/ChaCha20; a TLS 1.2-PSK tunnel; IPv6 userspace TCP; RemoteXPC (HTTP/2 + XPC); RSD; display or screenshot; the 58-byte touch report; and, optionally, DTX for the AX tree. Keep the pairing keys in NVS. This is tight but credible with 8 MB PSRAM.
4. **Developer image each boot.** Install the cryptex over cryptexd. Personalization needs ECID/ApNonce sent to Apple's TSS (`gs.apple.com`), which the Worker can proxy. The image bytes would be streamed from the Worker. No project does this without a computer today: Device Hub and Actell both lean on Xcode for it.

## Verdict

**Yes, with conditions.** On **iOS 27**, a gadget on the USB port with no app on the iPhone can in principle see the screen, tap, swipe, type, press buttons, launch apps and read the accessibility tree read-only. It does this through CoreDevice services, which exist only because of Developer Mode and the developer image.

- The parts are proven separately: pymobiledevice3, ipb and Device Hub do it from a computer or a second iPhone, and Actell does the USB-NCM transport from an ESP32 with the client inside an app. Nobody has shipped a standalone ESP32 version.
- Without Developer Mode, the only app-less route is HID with AssistiveTouch plus a separate video tap (glassbox over HDMI, Manina over AirPlay). It is coarse and gets no screen back over the USB cable.
- Practically, a first-time setup will very likely need a computer for one step: revealing the Developer Mode toggle (`amfi reveal-developer-mode`), unless a developer-signed app is installed. The developer image is lost on every reboot, and the phone must be unlocked once after a reboot before services come up.

## Exact requirements list

1. iPhone on **iOS/iPadOS 27.0+** (the display stream is gated at 27.0). The AX tree path is currently validated only on build 24A437. USB-C, or a Lightning-to-USB camera adapter.
2. **Developer Mode on.** This survives reboots. The toggle has to be revealed first, by a computer through AMFI or by a developer-signed app, and enabling it costs a reboot plus a confirmation.
3. **One-time pairing with a PIN/passcode** through `_remotepairing-pairable-host._tcp`. The gadget stores an Ed25519 identity and the peer's public key. This survives reboots and is lost on "Reset Location & Privacy" or a re-pair.
4. **Personalized Cryptex1 developer image installed after every boot**, which needs Apple's TSS (online) and the image bytes. Neither is cached across reboots.
5. **Unlocked at least once after boot.** The camera or microphone must not be in use in the foreground while mirroring.
6. Gadget hardware: ESP32-S3 native USB as an **NCM device** (the iPhone is host and powers it); TinyUSB/ESP-IDF; PSRAM; Wi-Fi to the Cloudflare Worker.
7. Gadget software: mDNS, RemotePairing (SRP/Ed25519/X25519/ChaCha20), TLS-PSK, a CDTunnel IPv6 userspace TCP stack, RemoteXPC/RSD, `displayservice` or a screenshot service, `universalhidservice` touch reports, and optionally DTX for `remoteAXService`. An idevice port or a C rewrite would need a non-`ring` TLS backend.
8. **No Mac or Xcode at run time.** The likely one-time computer step is revealing Developer Mode. No WebDriverAgent/XCTest app and no jailbreak.
9. The fallback that needs no Developer Mode: USB/BLE HID with **AssistiveTouch** (pointer) and/or **Full Keyboard Access**, plus AirPlay or HDMI for the picture. It gives coarse, closed-loop control.

Local files referenced:
- /Users/zeus/hub/iphone-agents/pymobiledevice3/pymobiledevice3/remote/core_device/display_service.py
- /Users/zeus/hub/iphone-agents/pymobiledevice3/pymobiledevice3/remote/core_device/hid_service.py
- /Users/zeus/hub/iphone-agents/pymobiledevice3/pymobiledevice3/services/mobile_image_mounter.py
- /Users/zeus/hub/iphone-agents/pymobiledevice3/docs/guides/screen-mirroring.md
- /Users/zeus/hub/iphone-agents/actell/coredevice/docs/{PAIRING,INTEGRATION,ACCESSIBILITY,COMPATIBILITY}.md
- /Users/zeus/hub/iphone-agents/actell/devices/esp32/docs/HARDWARE.md
- /Users/zeus/hub/iphone-agents/esp32-iphone-agent/README.md
- /Users/zeus/hub/iphone-agents/glassbox/README.md