# Linux dongle as USB host to the iPhone: design report

## 1. What the dongle can do with no app on the iPhone (iOS 27)

Everything below goes through Apple's developer services. All of it runs over the iOS 17.4+ **CoreDeviceProxy** tunnel, which is carried over usbmux. The code was read in the local clones; none of it was run.

| Need | Service | Gate | Code |
|---|---|---|---|
| **See (still)** | `com.apple.coredevice.screencaptureservice`, PNG | iOS 27 DDI | go-ios `ios/screencapture/screencapture.go:1-11,26`; pmd3 `remote/core_device/screen_capture_service.py:13` |
| See (older path) | DTX instruments screenshot | DDI, any iOS 17+ | go-ios `main.go:1401-1406` |
| **See (live)** | `com.apple.coredevice.displayservice`, RTP H.264 | iOS 27+ ("earlier fails 9021"); **needs a kernel tunnel** | go-ios `ios/display/display.go:86-87`, `receiver.go:14` (`media streams require a kernel tunnel`); `offer.go:36` (iOS 27 picks AVC) |
| **Tap / swipe** | `com.apple.coredevice.hid.universalhidservice` (dtuhidd, in the DDI) | iOS 27 + DDI + **an active media stream** (the "auth gate") | go-ios `ios/hid/hid.go:2,13`, `session.go:42` ("iOS 27+ and a kernel tunnel"), `digitizer.go:92-94`; pmd3 `remote/core_device/hid_service.py:108-116` |
| Edge gestures (home, Control Center, back) | DigitizerSession with an edge flag | iOS 27 + DDI | go-ios `ios/hid/digitizer.go:19-23,92-94` |
| Buttons (home, lock, volume, action) | `hid.button` feature | iOS 27 + DDI | go-ios `main.go:98`, `controls.go:42-43` |
| **Type** | Virtual HID keyboard: `createService` with a keyboard descriptor, then 39-byte reports | iOS 27 + DDI + stream | pmd3 `hid_service.py:86-136` |
| Type (fallback) | Pasteboard set, then a long-press and Paste | iOS 17+, tunnel | go-ios `main.go:127,441` |
| **Open apps** | CoreDevice appservice launch | iOS 17+ DDI | go-ios `main.go:116` (`ios launch <bundleID>`) |
| **Read UI** | `com.apple.accessibility.axAuditDaemon.remoteserver` (Accessibility Inspector: focus, element captions, audit) | lockdown/RSD shim | go-ios `ios/accessibility/accessibility.go:10`, `main.go:75-76`; pmd3 `services/accessibilityaudit.py:314-315` |

Notes:
- The DDI service table in pmd3 `remote/ddi_services.py:39,44,49` shows displayservice, universalhidservice and screencaptureservice first appearing in DDI build `27A5194q`. Before iOS 27 there is **no app-less touch**: tap and type on 17–26 need WebDriverAgent or DeviceKit, which is an app (go-ios `main.go:166-167,228`).
- pmd3 notes that its Indigo digitizer path is not reverse-engineered yet; the universalhid `send_report` path is confirmed working (`hid_service.py:1-20`).
- go-ios's `ui tap` defaults to the DeviceKit driver (`main.go:228`), which is an app. The app-less path is its `ios/hid` package plus `ios/display`.
- To keep touch working, the dongle must keep a display stream running even if it throws the RTP away. pmd3 says "its RTP payload can be discarded" (`hid_service.py:115`). The cost is a USB-bandwidth stream, not CPU, unless you decode it.

## 2. One-time setup, and what survives a reboot

1. **Trust pairing.** Unlock the phone, tap Trust and enter the passcode. The pair record lives on the dongle (`/var/lib/lockdown`) and survives reboots of both sides.
2. **Developer Mode** (iOS 16+). No Mac or Xcode is needed. `pymobiledevice3 amfi enable-developer-mode` handles the reboot and confirms the prompt, but **only if no passcode is set** (`cli/amfi.py:33-39`). Otherwise run `amfi reveal-developer-mode` (`cli/amfi.py:22-27`), then the user turns it on in Settings > Privacy & Security, the phone reboots, and the user confirms. Developer Mode stays on across reboots.
3. **Personalized DDI.**
   - pmd3 downloads the image from the `developer_disk_image` repo (`services/mobile_image_mounter.py:9`).
   - The first mount needs a nonce and an **Apple TSS signature**, which means internet access but no Apple ID.
   - go-ios reuses the manifest already on the device and skips TSS on re-mounts (`ios/imagemounter/personalized_image_mounter.go:76-103`).
   - **The DDI does not survive an iPhone reboot.** The dongle must re-mount it automatically on every reconnect.
   - A major iOS update can need a newer DDI build (`ddi_services.py` lists builds up to `27B52`).
4. **Tunnel.**
   - On iOS 17.4+, pmd3 builds a **no-root userspace tunnel** (PyTCP) on Linux (`docs/guides/ios17-tunnels.md:32-40,75-79`).
   - The media stream needs a **kernel TUN**, and touch needs the media stream. So in practice you need `CONFIG_TUN` plus root or `CAP_NET_ADMIN` (go-ios `tunnel_linux.go` uses `/dev/net/tun` through `water`/netlink).
   - For pmd3, run `sudo pymobiledevice3 remote tunneld`, or `--tunnel`.
   - On iOS 17.0–17.3, Linux needs `tunneld` (root) (`ios17-tunnels.md:55-64`).
   - The tunnel must come back up after every replug or phone reboot. pmd3 issue #1357 reports tunneld failing to reconnect after an iPhone reboot; build a supervisor loop.
5. **usbmuxd.** Run the `usbmuxd` daemon from Debian/Ubuntu. go-ios connects to `unix:///var/run/usbmuxd` (`ios/usbmuxconnection.go:54`).
6. **After the iPhone reboots** (state before the first unlock), the user must unlock once. Then the dongle re-mounts the DDI and restarts the tunnel and stream.

## 3. USB topology and power

- The iPhone's USB-C port is dual-role. For the developer services the **iPhone must be the USB device and the dongle the host**, so **the dongle supplies VBUS** and presents Rp on its C port.
- The iPhone will then **charge from the dongle**: expect 0.5–1.5 A, which can be more than the dongle itself draws. There is no software switch to stop it. Two mitigations:
  - (a) Accept it, and size the battery for phone plus board.
  - (b) Use a USB-C "OTG + PD charge" Y-splitter. A power bank feeds VBUS to both while the dongle stays host. These splitters are cheap and some do not work well, so test before relying on one (Radxa forum thread 24124).
- The same port cannot also act as a USB HID gadget. The glassbox and esp32-iphone-agent approach is the opposite role: iPhone as host, AssistiveTouch pointer, AirPlay or HDMI for vision. It is a different design and does not mix with this one on one cable.
- **Board ports:**
  - **Radxa Zero 3W**: dedicated USB 3.0 Type-C **host** port plus a USB 2.0 OTG port. A plain C-to-C cable goes straight to the iPhone.
  - **Pi Zero 2 W**: micro-USB OTG (dwc2), so you need a micro-B OTG to USB-C cable or adapter. The port's VBUS is tied to the 5 V rail.
  - **Pi 5**: USB-A host ports, total downstream current **600 mA** by default and 1.6 A only with a 5 V/5 A supply (raspberrypi.com Pi 5 launch post). The iPhone counts against that limit.
  - **Orange Pi Zero 3**: USB-A 2.0 host; its USB-C is power only.

## 4. Software choice

- **go-ios** (Go, one static binary, cross-compiles to arm64, armv7 and riscv64) is the best fit for small boards.
  - It has every iOS 27 piece in-tree: `ios/hid`, `ios/display`, `ios/screencapture`, `ios/accessibility`, the personalized mounter, tunnel start and the gVisor userspace tunnel (`ios/tunnel/userspace_tunnel.go:17-23,43`).
  - Write a small Go daemon against these packages instead of shelling out to the CLI for each command. That keeps one tunnel, one stream and one HID session open, so taps cost milliseconds.
  - RAM: roughly 40–80 MB RSS (estimated).
- **pymobiledevice3**:
  - `requires-python >=3.9` (`pyproject.toml:5`, not 3.11).
  - Heavy dependencies: `cryptography>=43`, `qh3` (QUIC, Rust), `pytun-pmd3`, `Pillow`, `fastapi`, `pyimg4` and others (`pyproject.toml:40-75`). These have aarch64 wheels.
  - **32-bit ARM is a problem** (issue #1452, Raspberry Pi 32-bit errors).
  - It has the most complete iOS 27 HID notes, including the virtual keyboard.
  - RAM: roughly 150–250 MB RSS with the tunnel and stream (estimated). It works on 512 MB, but tightly.
- Recommended: go-ios for the runtime, with pmd3 kept on the dongle for setup steps (`amfi`, `mounter auto-mount`) and as a reference for the keyboard reports.

## 5. Per-board fit

| Board | SoC / RAM | iPhone link | Wi-Fi | Size / weight | Verdict | Price (Nov 2026) |
|---|---|---|---|---|---|---|
| **Radxa Zero 3W** | RK3566 4×A55 1.6 GHz, 1–8 GB | **native C host port** | Wi-Fi 6 / BT 5.4 | 65×30 mm, ~10 g | **Best pick.** Arm64, plenty of RAM, H.264 hardware decode if needed | $14.90 (1 GB, cnx-software) to ~$33–49 retail |
| Pi Zero 2 W | BCM2710A1 4×A53 1 GHz, 512 MB | micro-USB OTG plus adapter | 2.4 GHz n only | 65×30 mm, ~10 g | Works (go-ios comfortable, pmd3 tight). **Short supply in 2026** (raspberry.tips, Sep 2026: sold out, ~€60 on Amazon.de) | $16–23 list |
| Orange Pi Zero 3 | H618 4×A53 1.5 GHz, 1–4 GB | USB-A host | Wi-Fi 5 | 55×50 mm | OK; needs an A-to-C cable | ~$20–35 |
| Pi 5 | BCM2712, 2–16 GB | USB-A (600 mA / 1.6 A limit) | Wi-Fi 5 | 85×56 mm, ~46 g; 5 V/5 A supply | Overkill for a pocket dongle; good as a desk bench | $50–120+ |
| Luckfox Pico / Max / Ultra W | RV1103/1106 Cortex-A7, 64–256 MB, **32-bit** | OTG | Ultra W only | tiny | **No.** pmd3 32-bit issue #1452; 64 MB is too little; TUN not guaranteed in vendor Buildroot | $8–25 |
| MangoPi MQ-Pro | Allwinner D1 RISC-V, 1 core, 1 GB | OTG | yes | 65×30 mm | Marginal. go-ios builds for riscv64, but the Python wheels need compiling and it is slow | ~$20–30 |

## 6. Latency and CPU (estimates, not measured; benchmark on the device)

- **Screenshot** (screencaptureservice): a full-resolution PNG is about 1206×2622, 2–4 MB.
  - Device capture and encode plus USB 2.0 transfer: ~150–400 ms.
  - Re-encoding on the dongle to a ~1024 px JPEG (~100–200 KB): Pi Zero 2 W ~0.4–0.9 s in Pillow; RK3566 ~0.2–0.4 s (libvips or libjpeg-turbo is faster).
  - Upload to the Worker: ~50–300 ms. Avoid sending the raw PNG over 2.4 GHz Wi-Fi; that takes about 1–3 s.
  - **End to end: ~0.5–1.5 s per observation.**
- **Live stream**: H.264 over RTP. Pull the IDR frames and decode with hardware (RK3566 VPU, or V4L2 on the Pi) for lower-latency frames. This is optional, since the stream already has to run for touch.
- **Tap or swipe**: one XPC message over the open tunnel, <20 ms on the dongle side. Worker-to-dongle WebSocket round trip ~50–150 ms. **About 100–200 ms per action**, then wait for the UI to settle.
- **Read UI** (ax): each element step is a DTX round trip, ~50–200 ms. Use screenshots as the main signal and ax as a supplement.

## 7. Cloud link

- The dongle opens an **outbound WebSocket** to a Worker backed by a Durable Object, using hibernatable WebSockets. No inbound ports are needed.
- The Worker sends JSON commands (`tap`, `swipe`, `type`, `launch`, `shot`, `ax`). The dongle replies with binary JPEG frames.
- The Worker's limit on received messages is **32 MiB**, raised from 1 MiB on 2025-10-25 (developers.cloudflare.com changelog), so a JPEG fits easily.
- **Getting online:** join the iPhone's **Personal Hotspot** over Wi-Fi. That puts the dongle and the watch on one network, and the watch talks to the same Durable Object.
- Linux `ipheth` USB tethering over the same cable may work alongside usbmuxd. **Verify that before relying on it.**
- Use a per-device token and run the daemon under systemd with a watchdog.

## 8. Real examples on a Pi

- **GeoPort** advertises "first-class rootless Linux … Raspberry Pi" using pmd3 and the PyTCP userspace tunnel.
- **acquirepi** does forensic extraction on a Pi 4/5 with pmd3 and libimobiledevice.
- The **brennanMKE gist** ("A Raspberry Pi for iOS development … host iOS devices") points to pmd3.
- **Sauce Labs and HeadSpin** run go-ios on Linux (go-ios `README.md:15`).
- pmd3 issue #1357 documents tunneld trouble after an iPhone reboot, so build in a reconnect supervisor.
- **actell** shows app-less screenshot and tap through CoreDevice on iOS 27 with a personalized DDI. That path is the same set of services, driven from an app on the phone (`actell/README.md`; `coredevice/docs/COMPATIBILITY.md`: physical screenshot and tap verified, but long runs and reboot recovery not yet accepted).

## 9. BOM: pocket dongle (Radxa build)

| Item | Price |
|---|---|
| Radxa Zero 3W, 2 GB, with eMMC or a 32 GB microSD | ~$25–40 |
| Short USB-C to USB-C cable, USB 2.0 data, 10 cm | ~$5 |
| 1S LiPo ~1500–2000 mAh plus a 5 V/2 A boost-charger board (e.g. IP5306 or TP4056 + MT3608), or a slim 5000 mAh USB-C power bank with a PD Y-splitter | $8–25 |
| 3D-printed or small ABS case | ~$3 |
| **Total** | **~$45–75**; about 70×35×18 mm and ~60–90 g with the LiPo |

**Pi Zero 2 W variant:** Pi Zero 2 W ($16–23 when in stock) + PiSugar 3, 1200 mAh ($39.99, pisugar.com) + micro-B OTG to C adapter (~$4) + SD card. About **$65–75**, ~40 g.

**Battery life:** board ~0.6 W idle and ~2–2.4 W loaded (Jeff Geerling / cnx-software figures for the Pi Zero 2 W). The iPhone also pulls 2.5–7 W on VBUS. With 1200 mAh, expect **~1 h** if the phone charges from the dongle, and ~3–4 h if a Y-splitter takes the phone off the dongle's battery.

## Verdict

**Yes, on conditions.** On iOS 27, a Linux dongle plugged into the iPhone, with **nothing installed on the iPhone**, can:
- see the screen (CoreDevice screenshot and H.264 stream);
- tap and swipe (including edge gestures), press hardware buttons and type (universal HID with a virtual keyboard);
- open apps (appservice);
- read the UI (accessibility inspector), more coarsely than XCUITest.

It depends on:
- one-time trust pairing and Developer Mode;
- a personalized DDI, signed by Apple TSS on first mount and re-mounted after every iPhone reboot;
- a kernel TUN tunnel run as root, with a display stream kept running so touch works.

On iOS 17–26 the dongle can see the screen and launch apps, but app-less touch is not available; that needs WebDriverAgent or DeviceKit, which are apps. Our ESP32-S3 watch cannot do this job itself: it is the voice remote that talks to the Worker, and the dongle is the iPhone's host.

## Exact requirements list

1. iPhone on **iOS 27+** (for HID, screencapture and displayservice; DDI build ≥ 27A5194q) with USB-C.
2. **Trust pairing** done once with the phone unlocked and the passcode entered; pair record kept on the dongle.
3. **Developer Mode** on: `amfi enable-developer-mode` only works with no passcode set; otherwise reveal it and the user toggles it in Settings, then reboots and confirms. No Mac or Xcode needed.
4. A **personalized DDI** that matches the iOS build, plus **internet for the Apple TSS signature** on first mount; **re-mount after every iPhone reboot**.
5. The phone **unlocked once after each reboot** (before-first-unlock state).
6. An **arm64 Linux board** that can be **USB host** and supply **VBUS** (Radxa Zero 3W recommended), plus a power plan for the iPhone charging from it.
7. Kernel **`CONFIG_TUN`**, **root or `CAP_NET_ADMIN`**, and the **`usbmuxd`** daemon.
8. **go-ios** (static binary or Go daemon); optionally **pymobiledevice3** (Python ≥3.9, arm64 only; 32-bit is unsupported).
9. A **display stream kept active** while injecting touch (its payload can be discarded).
10. **Outbound internet** (the iPhone's Personal Hotspot or other Wi-Fi) to a Cloudflare Worker and Durable Object over WebSocket; frames under 32 MiB.
11. A **supervisor** that re-runs mount, tunnel and stream on replug or phone reboot (pmd3 #1357).