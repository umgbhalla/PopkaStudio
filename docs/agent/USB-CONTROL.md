# Can a plug-in device alone see and control an iPhone? (iOS 27, no app on the phone)

## 1. Verdict

**Yes, with conditions, and not with the watch alone.** There are two ways to do it with no app on the phone:
- **iOS 27 developer services.** A USB host such as a small Linux board runs them. It needs Developer Mode, trust pairing and a developer disk image (DDI).
- **HDMI out plus a USB mouse and keyboard.** A USB-C hub carries the picture out to a capture box and the input back in. It needs no developer setup.

The watch cannot be either. Its USB-C port is wired as a sink only: 5.1 kΩ pull-downs on both CC pins, VBUS going straight into the AXP2101 power chip, and no 5 V source. So it can never be the iPhone's USB host. In device role it can only act as the hands (mouse and keyboard), never the eyes.

## 2. USB-only routes, ranked

| # | What plugs in where | Phone needs | Sees? | Acts how | Latency | Cost |
|---|---|---|---|---|---|---|
| 1 | **Linux dongle as USB host**: a USB-C cable from the dongle to the iPhone, running pymobiledevice3 | **iOS 27**, Developer Mode, trust pairing, DDI, unlocked | Yes: PNG screenshot; live stream; accessibility focus-walk (read-only, coarse) | **Real touch** (tap, drag, swipe, edge gestures), virtual keyboard, hardware buttons, launch or kill apps by bundle ID | about 0.5–1.5 s per screenshot, 100–200 ms per action (estimated, not measured) | ~$45–75 for a Radxa Zero 3W, battery and cable (approx.) |
| 2 | **USB-C hub (HDMI + USB-A + power-in) on the iPhone**: HDMI into a PicoKVM capture box, the KVM's mouse/keyboard output back into the hub's USB-A port | iPhone 15, 16 (not 16e), 17 (not 17e), 18 Pro or Duo (Apple 105099; the Air is out); AssistiveTouch or iOS 27 Pointer Control; a charger on the hub | Yes, pixels only. No UI tree. DRM video probably black (unverified) | One pointer plus keyboard. No multi-touch. Open apps by typing their name | 80–200 ms capture delay, plus Claude's own turn time | ~$34 PicoKVM + $15–69 hub + charger |
| 2b | Same as 2, with the **watch as the mouse and keyboard** instead of the KVM's (TinyUSB on the watch's USB port; you lose USB serial) | same | Only through the KVM | same | same | same |
| 3 | **ESP32-S3 as USB host bridge**: needs external 5 V, an A-to-C cable and backfeed protection; forwards usbmux to a remote pymobiledevice3 | Same as route 1 | Yes, about 2–5 s per screenshot | Touch only while a ~5.5 Mbit/s stream runs, through a link that carries about 9.2 Mbit/s at best | Marginal, **unproven** | Months of firmware work. Nobody has built it |
| 4 | Watch as **USB HID only** (its current kind of role) | AssistiveTouch | **No** | Pointer and keyboard, blind | — | $0 |

Below iOS 27, route 1 can still **see** the screen:
- The DVT screenshot works from iOS 17 and needs Developer Mode but no DDI.
- App launch works.

Touch without an app is **not proven below 27**. The window from iOS 26.4 to 26.x is untested, not ruled out.

## 3. Recommended build (route 1)

**Hardware**
- Radxa Zero 3W, 2 GB. It has a native USB-C host port.
- A short USB-C cable to the phone.
- A LiPo with a boost board, or a power bank with a power-delivery Y-splitter. The phone will try to charge from the dongle; current figures are unverified, so measure it.
- If the phone is an iPhone 15 or later, keep a PicoKVM plus hub as the fallback that needs no Developer Mode.

**Software on the dongle**
- usbmuxd and **pymobiledevice3**.
- Python **3.13 or later** for the 17.4+ TCP tunnel.
- Use pymobiledevice3, not go-ios:
  - pymobiledevice3 runs the stream and touch over its **rootless userspace tunnel**.
  - go-ios needs a kernel TUN for the stream and has **no keyboard**.
- A small long-lived daemon that holds one tunnel, one display stream and one HID session open, so each tap costs milliseconds.
- A supervisor that reconnects. Issue #1357 in pymobiledevice3 shows its tunnel daemon failing after an iPhone reboot. pymobiledevice3 also says the stream daemon can wedge and the fix is a phone reboot.

**Link to the cloud**
- The dongle opens an **outbound WebSocket** to a Durable Object behind our Worker. Neither a Worker nor a Container can reach into a LAN.
- The watch talks to the same Durable Object.
- Both can sit on the iPhone's Personal Hotspot.
- The Worker sends JSON commands. The dongle replies with a JPEG downscaled to about 1024 px, not the 2–4 MB PNG.

**Tools Claude gets**, each mapped to a pymobiledevice3 command:

| Tool | Command |
|---|---|
| `screenshot` | `developer core-device screen-capture screenshot` (iOS 27); fallback `developer dvt screenshot` |
| `tap(x,y)`, `swipe(path)`, `drag` | `developer core-device universal-hid-service tap|drag|swipe` (58-byte reports, up to 5 contacts) |
| `type(text)` | the same service's `type` (virtual HID keyboard) |
| `button(home|lock|vol)` | `hid button` |
| `launch(bundleId)`, `list_apps`, `kill` | appservice (`launch-application`, `list-apps`, `send-signal-to-process`) |
| `look_ui` | `developer accessibility list-items` |

`look_ui` is a slow focus-walk. The deep read-only UI tree (`remoteAXService`) only exists inside Actell's iOS app and is pinned to build 24A437, so it is **unverified** without an app. Treat screenshots as the main way Claude sees.

**Setup once**
1. Unlock the phone, tap Trust and enter the passcode. The pairing record lives on the dongle and survives reboots.
2. Turn on Developer Mode. With a passcode set, `amfi enable` refuses, so run `amfi reveal-developer-mode`, then the user flips the toggle in Settings, reboots and confirms. It persists. **No Mac or Xcode is needed.**
3. Run `mounter auto-mount`. The first time, it needs internet for Apple's signing server (TSS).

## 4. Hard limits

- **Locked phone**
  - Route 1: with the phone locked there are no UI elements and no new display stream, so no touch. Nothing can unlock a passcode-locked phone. Route 1 holds a power assertion to stop auto-lock during a session.
  - Route 2: it is unverified whether wired input works before the first unlock. Plan on a human unlocking the phone after every reboot.
- **Reboot**
  - Trust pairing and Developer Mode survive.
  - The DDI: pymobiledevice3's docs say re-mount after every boot. Its own code says the cryptex DDI, installed with `persistence=2`, survived a reboot, but that was tested only on a virtual iOS 26.4 device.
  - Re-mounts normally reuse the manifest already on the phone, so no TSS call. A first mount or an iOS update needs TSS online.
  - Build "check, then install if missing" into every connect.
- **iOS version**
  - Touch, typing, buttons, the PNG capture service and video all need iOS 27.0 and a DDI of build 27A5194q or later.
  - Every one of these services is private, so expect breakage on iOS updates.
  - The iPhone 18 series works only with the cryptex DDI.
- **Developer Mode side effects**
  - Touch works only while a display stream runs (its frames can be thrown away).
  - While it runs, iOS shows a **screen-sharing indicator** and blocks the camera and microphone. Error 9022 means an app is holding them.
  - Accessibility selection mode swallows touches on iOS 27; turn it off.
- **DRM and second screens (route 2)**
  - Apps with a second-screen mode, such as video players, send different content to HDMI than the phone shows.
  - Protected video is probably black on the capture box (unverified).
  - Multi-touch is never possible on route 2: iOS ignores USB digitizer reports.
  - Full Keyboard Access commands default to **Fn**, not Cmd; remap them or send Fn.
  - Cmd-Space to open Spotlight is unverified.
  - iOS 27 may not need AssistiveTouch at all, because Pointer Control may give a native pointer (unverified).

## 5. Three experiments to run today

1. **Route 1 from a laptop before buying anything.** Use pymobiledevice3 in a Python 3.13 venv with the iPhone on USB-C:
   - Pair.
   - Run `amfi reveal-developer-mode`, enable Developer Mode, reboot.
   - Start `remote tunneld` (or the userspace tunnel), then `mounter auto-mount`.
   - Run `developer core-device screen-capture screenshot /tmp/s.png`.
   - Run `developer core-device universal-hid-service tap` on a home-screen icon, then `type`, then `launch-application com.apple.Preferences`.

   Time each step. This confirms the whole tool surface on our phone's actual iOS build.
2. **Reboot test.** Reboot the phone, unlock it, then check whether the DDI is still mounted before re-running auto-mount. Then lock the phone mid-session and see what fails. Also record the display stream's real bitrate; if it is well above ~5.5 Mbit/s, the ESP32 host bridge is ruled out.
3. **Route 2, only if the phone is a 15 or later.** Plug a USB-C hub with HDMI, USB-A and power-in, plus a charger, into the phone, with HDMI going to a monitor and an ordinary USB mouse and keyboard in the hub. Check:
   - whether iOS 27 Pointer Control works **without** AssistiveTouch;
   - absolute drags;
   - Spotlight via Cmd-Space, or the Fn shortcuts;
   - whether a passcode screen or DRM video shows on HDMI.

   This decides whether a ~$34 PicoKVM is worth ordering as the fallback that needs no Developer Mode.

Key code to read: `/Users/zeus/hub/iphone-agents/pymobiledevice3/pymobiledevice3/remote/core_device/hid_service.py`, `.../display_service.py`, `.../services/cryptexd.py`, `/Users/zeus/hub/iphone-agents/glassbox/README.md`. Waveshare schematic: `/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/dl1/sch.pdf`.