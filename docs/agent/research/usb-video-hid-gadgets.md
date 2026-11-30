# Can one USB-C gadget see and control an iPhone with nothing installed on it? The HDMI-capture plus USB HID route

## Short answer
Yes, with conditions, on iPhone 15 and later models that support external displays. One USB-C hub carries both directions at once: the screen goes out over DisplayPort alt mode to HDMI and into a capture box, and HID control comes back in through the hub's USB-A port. Nothing is installed on the phone, and none of this needs Developer Mode, a Developer Disk Image, TSS signing, trust pairing or a Mac. A working rig already does this: glassbox drives an iPhone 17 Pro Max this way.

The catches:
- **No touch digitizer.** iOS ignores USB HID touch, digitizer and multi-touch reports. Control is a single pointer plus a keyboard, routed through AssistiveTouch, which is a one-time manual toggle on the phone.
- **Pixels only.** There is no accessibility tree, so "read UI" means vision on the frames.
- **DRM video goes black** on a capture box.
- **A human is needed after every reboot.** Someone has to type the passcode before wired accessories work.

## 1. Video out of the iPhone
- **Which iPhones.** Apple's USB-C page lists external-display support for iPhone 15, iPhone 16 (except 16e), iPhone 17 (except 17e), iPhone 18 Pro and iPhone Duo. Output is "up to 4K resolution and 60Hz", over DisplayPort or through HDMI 2.0 adapters (support.apple.com/en-us/105099, published 2026-10-22).
  - **iPhone 16e, 17e and Air send no video over USB-C.** Apple's list leaves out the 16e and 17e. The Air is not on it either, and Satechi's support page plus a third-party guide (screencommand.app) say outright that it has no display output. These models are AirPlay-only.
- **What is shown.** Apple: "When you connect an external display, it mirrors the built-in display of your iPhone. This doesn't apply if you're using an app with a second-screen experience, like a video app" (105099). So:
  - The whole UI is mirrored, including Home Screen, Settings and ordinary apps.
  - Apps with a second-screen mode (video players) send their content to the external display, and the phone shows controls instead. What the capture box sees differs from what the phone shows.
  - **DRM.** Capture boxes (PicoKVM, JetKVM, NanoKVM, MS2109-class dongles) do not negotiate HDCP. Netflix, Disney+ and similar apps show black frames or an error ("HDCP issue", Netflix error 10065, per Apple Discussions and r/applehelp).
  - **Secure screens.** AirPlay mirroring hides passcode entry, Apple Pay and DRM video (esp32-iphone-agent/README.md:337). Whether a wired HDMI mirror hides the same screens is not verified; plan for it.
- **Capture size.** The phone's portrait screen is pillarboxed inside a 16:9 frame (1080p on the KVMs below). glassbox derives the crop and the pointer fit from that letterbox (glassbox/glassbox/effectors/picokvm/config.py:40-60).
- **Lightning iPhones (14 and older).** The Lightning Digital AV Adapter mirrors at up to 1080p and has only HDMI plus a charging Lightning port, no USB host. Video and wired HID cannot share one Lightning port with Apple's parts. Two options:
  - Some unverified third-party "Lightning to HDMI + USB" dongles claim to support a keyboard and mouse.
  - More dependable: send HID over Bluetooth instead. esp32-iphone-agent's "Bluetooth mode" exists for this case (README.md:78-80).

## 2. HID into the iPhone
- **Pointer.** AssistiveTouch takes USB and Bluetooth pointer devices ("You can connect Bluetooth and USB assistive pointer devices, such as trackpads, game controllers, and mouse devices", Apple's "Use AssistiveTouch on iPhone" guide, iOS 27 edition). This has existed since iOS 13.
- **Absolute pointer works on iOS 17 and later.**
  - glassbox drives an absolute HID mouse (logical max 32767) mapped to frame pixels by a linear fit (glassbox/README.md:263, config.py:38-48). Click timing is move, settle at least 250 ms, press 100 ms, release (config.py:104-110).
  - The ESP32-S3 firmware in esp32-iphone-agent (TinyUSB) defaults to an absolute mouse over USB (hardware/hid_bridge/hid_mode.h:16, hid_dual.h:10, hardware/tests/test_ptr_mode.cpp:7).
  - ghosthand reports: "Absolute works from iOS 17". On iOS 15 over BLE, absolute reports were dropped.
- **Gotchas from ghosthand's measurements (docs/relative-pointer.md):**
  - On iOS 17 and later, a drag only follows relative motion while the button is down. An absolute drag becomes a long-press. Swipes must be relative reports, at no more than about 8 units per report, with an 80 ms pause before release.
  - iOS ignores an absolute report that repeats the last one.
  - The pointer space can end up rotated 90° after the phone lay in landscape, until the phone is physically turned again.
  - Wait 100 ms or more between the last move and a click. Shorter gaps opened Notification Center.
- **Touch digitizer: no.**
  - glassbox: "HID digitizer / touchpad / Magic-Trackpad input is ignored by iOS — only Generic-Desktop mouse works. No native touch, no two-finger scroll" (glassbox/docs/design/ipad_mini_migration.md:473-482).
  - Even on iPadOS, Apple's multi-touch trackpad descriptor enumerated cleanly but every report was dropped. Native trackpad support is gated behind an MFi chip or a USBDriverKit app.
  - Elo, a touchscreen maker: "Elo Touchscreens require USB HID protocol for touch, Apple iOS does not support this."
- **iOS 27.** I found no Apple source for USB HID touchscreens or absolute digitizers on iPhone, so assume no. Community reports say iOS 27's Pointer Control now gives the iPhone an iPad-style pointer (hover, right-click, two-finger scroll), but it still needs AssistiveTouch on (r/iPhoneDuo "PSA: iOS 27 supports mouse natively", 2026-10). Apple's iOS 27 guide still lists pointer settings under Accessibility › Pointer Control and AssistiveTouch › Devices.
- **Scrolling.**
  - iPhone: the wheel works only after re-enumerating the gadget (a "UDC bounce"), a warm-up and a throwaway first tick. After that, glassbox measured a steady 599 px per 30 ticks. It is still opt-in there; the default is a drag-fling (config.py:62-100, ipad_mini_migration.md:484-492).
  - iPad: the wheel works natively (picokvm_ipad_wheel.md).
- **Keyboard.** Text typing works. With Full Keyboard Access on, system shortcuts work: Cmd-H Home, Cmd-[ Back, Cmd-Up App Switcher, Cmd-C Control Center, Cmd-N Notification Center (glassbox/README.md:285). To **open apps**, use Cmd-Space (Spotlight), type the name, then Return. This is reliable and needs no coordinates.
- **"Read UI".** No accessibility tree is exposed over HID. Everything is vision on the captured frames (glassbox's OCR/VLM stack, or Claude computer-use on the frames).

## 3. One port for both directions: yes
glassbox's production wiring is a single Apple USB-C Digital AV Multiport Adapter (glassbox/README.md:234-251, ONBOARDING.md:23-38):

```
iPhone USB-C ─ Digital AV Multiport Adapter ─┬ HDMI ─────▶ PicoKVM HDMI-in (capture, H.264, network)
                                             ├ USB-A ◀──── PicoKVM USB gadget (abs mouse + kbd + wheel)
                                             └ USB-C PD ◀─ charger (powers the iPhone AND the PicoKVM)
```

- The PD input is required: the charger feeds the KVM through the hub's USB-A port.
- Third-party hubs with HDMI and USB-A also work. Users report HDMI plus a wired keyboard and mouse at the same time on an iPhone 15, and CalDigit documents the same.

## 4. Capture and HID hardware

| Device | Price | Video | HID gadget | Notes |
|---|---|---|---|---|
| Luckfox PicoKVM (Base) | $33.99 (luckfox.com) | 1080p60 in, H.264 | abs mouse, keyboard, wheel | Latency 80–200 ms (wiki.luckfox.com). JSON-RPC `absMouseReport` / `wheelReport` (glassbox effector.py:485-523). Embedded Linux, so a relay can run on it. Proven with an iPhone. |
| JetKVM | ~$69 list (~$103 at retail) | 1080p60 | yes | WebRTC; open source |
| Sipeed NanoKVM (full) | ~$50–70 | 1080p | yes | Linux |
| Sipeed NanoKVM-USB | $39.9 to $59 | up to 4K | yes | Tethered to a host over USB 3, no network. Needs a computer. |
| GL.iNet Comet | $99.99 | 4K30 | yes | |
| PiKVM V4 Mini | ~$270 | 1080p | yes | |
| Apple USB-C Digital AV Multiport Adapter, or a generic HDMI+USB-A+PD hub | ~$69 for the Apple adapter; generic hubs ~$15–40 (approx.) | | | |

- **Total cost:** about $55–110 (PicoKVM plus a generic hub or the Apple adapter, plus a charger).
- **Size:** a pocket-sized hub plus a palm-sized KVM, with the HDMI cable and charger. A rig on a desk, not a wearable.
- **Latency:** capture to H.264 adds 80–200 ms. Uploading a frame to the Worker and Claude's turn dominate, at seconds per step. After each action, waiting for frames to settle matters more than raw latency.

## 5. Where the watch fits (ESP32-S3)
- **Video: the watch cannot do it.**
  - There is no HDMI or DisplayPort input.
  - Its USB-OTG is full-speed only (12 Mb/s), so hosting a UVC capture dongle is not practical.
  - It has one USB port, so it cannot host capture and act as a HID gadget at once.
  - Video must come from the KVM box. A small agent on the PicoKVM's Linux would dial out a WebSocket to the Cloudflare Worker, send JPEG/PNG frames, and receive HID commands. Workers cannot reach into a LAN, so the connection has to go outbound.
- **HID: the watch can be the hands.** Two options:
  1. **USB.** Switch the port from USB-Serial-JTAG to TinyUSB OTG and run a composite absolute mouse plus keyboard. This is the esp32-iphone-agent pattern. You lose the USB serial console, though ROM download for flashing still works. Plug the watch into the hub's USB-A port. This occupies the port that the KVM gadget would otherwise use, so pick one HID source.
  2. **BLE HID.** The S3 has BLE but no Classic Bluetooth. No cable is needed, and it also covers Lightning phones. Absolute pointer over BLE works on iOS 17 and later (ghosthand; esp32-iphone-agent hardware/hid_bridge/ble_hid.h:6-9).
- **Simplest rig.** The KVM does both video and HID. The watch only carries voice, and the Worker sends HID commands to the KVM's relay.
- **Alternative with no capture box.** The S3 can act as an AirPlay receiver: 480×1040 at up to 5 fps, H.264 passed through undecoded (esp32-iphone-agent/README.md:128-138, 336). This is not over USB. It needs the phone joined to the board's Wi-Fi or the same LAN, and a human to start Screen Mirroring.

## 6. Comparison with the developer-services path
| | HDMI + HID (this path) | Developer services (pymobiledevice3 / go-ios / CoreDevice) |
|---|---|---|
| Developer Mode | **not needed** | needed (iOS 16+), which forces a restart |
| Developer Disk Image (DDI, personalized, TSS-signed) | **not needed** | needed for screenshots and instruments |
| Trust pairing / host record | **not needed** (HID needs no pairing) | needed |
| Mac / Xcode | **not needed** | Mac not strictly needed with pymobiledevice3/go-ios; DDI mounting needs Apple's TSS |
| Sees | pixels, except DRM and second-screen content | screenshots plus an accessibility tree on newer stacks |
| Acts | single pointer, keyboard, wheel | touch synthesis via XCTest/WDA or CoreDevice remote control. Lumina-monitor reports iOS 27 is the gate for CoreDevice remote control: "Remote control requires iOS 27.0 or later". |
| Extra hardware | KVM box and hub | a host computer that can run USB/usbmux |

## 7. What survives a reboot
- **Settings persist:** AssistiveTouch, tracking speed and sensitivity, Full Keyboard Access, Auto-Lock.
- **Locked phone.** iOS 26 and later has a "Wired Accessories" setting. The default is "Automatically Allow When Unlocked"; the other options are Always Ask, Ask for New Accessories and Always Allow (9to5mac, Macworld; Apple HT 111806). USB Restricted Mode blocks data from new accessories while the phone is locked.
- **After a reboot**, the phone is locked until a human enters the passcode. Face ID does not work before the first unlock, and before then a wired HID device is not allowed in, so the HID cannot type the passcode. A human must unlock once. After that, "Always Allow" (or the accessory staying connected) keeps HID working while the phone is locked.
- **Calibration.** The pointer fit is per device and per adapter (glassbox README "Device support and calibration"). The iPhone wheel needs its UDC bounce and warm-up again after re-enumeration (config.py:83-100).

## Verdict
**Yes, with conditions.** A device on the iPhone's USB-C port, with no app on the phone, can see the screen and control the iPhone: tap, type, swipe, open apps, and "read" the UI by vision. It needs no Developer Mode, Developer Disk Image, pairing or Mac. The conditions:
- The iPhone has DisplayPort output: iPhone 15 or later, but not 16e, 17e or Air.
- A one-time manual setup on the phone (AssistiveTouch and friends).
- An external HDMI capture box. The watch cannot capture video.
- Control is pointer and keyboard only, never multi-touch or a true touch digitizer, including on iOS 27.
- Swipes must be relative-motion drags.
- DRM and second-screen video are not captured.
- A human unlocks the phone after every reboot.

## Exact requirements list
1. An iPhone with external-display support over USB-C: iPhone 15 or later, but not 16e, 17e or Air. iOS 17 or later for the absolute pointer (iOS 27 is fine). Lightning phones need the Digital AV Adapter (1080p) plus Bluetooth HID instead.
2. A USB-C hub or the Apple USB-C Digital AV Multiport Adapter with HDMI, USB-A host and USB-C PD input. A charger on the PD input is required.
3. An HDMI capture box with a USB HID gadget and a network connection: Luckfox PicoKVM ($33.99, proven with an iPhone), JetKVM, NanoKVM or Comet. Run a relay on it that dials the Cloudflare Worker over a WebSocket, sending frames and receiving HID commands.
4. A HID source on the hub's USB-A port: the KVM's gadget, or the watch in TinyUSB OTG mode (composite absolute mouse plus keyboard). Alternatively, the watch as a BLE HID device.
5. One-time settings on the iPhone:
   - AssistiveTouch on, with tracking speed at slowest and sensitivity at highest (to match the calibration).
   - Full Keyboard Access on.
   - Auto-Lock set to Never.
   - Wired Accessories set to "Always Allow", or approve the accessory once while unlocked.
   - Optional: Pointer Control settings on iOS 27.
6. Software on the brain side:
   - Fit the absolute pointer from the letterbox crop.
   - Send relative-report drags for swipes, with no duplicate absolute reports.
   - Settle at least 100–250 ms before a click.
   - Detect the 90° pointer rotation.
   - Open apps through Cmd-Space, Home with Cmd-H.
   - Read the UI with vision on frames, since there is no accessibility tree.
7. A human enters the passcode after every reboot, because the phone is locked before its first unlock.