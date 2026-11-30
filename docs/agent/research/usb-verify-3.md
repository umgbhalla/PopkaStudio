# Verifier #3: DP-alt video plus HID over one USB-C port, and what iOS accepts as pointer or touch input

I read the local clones without running any code, and checked the web claims against Apple's own pages wherever one exists.

## Claims checked

**1. One USB-C hub carries HDMI video out and USB HID in at the same time, and a powered PD input is needed.** (video-hid-gadgets §3)
- **CONFIRMED.** `glassbox/README.md:225-264` shows a single Digital AV Multiport Adapter doing both. It says the "USB-C power-in is required, not optional" and that it "feeds the PicoKVM through the USB-A port". `glassbox/ONBOARDING.md:23-38` lists the same wiring.
- Apple's 105099 page names the same Multiport Adapter for video.
- Only glassbox demonstrates this, and only on an iPhone 17 Pro Max. I found no other source.

**2. Which iPhones output video over USB-C, and at what spec.**
- Report: iPhone 15, 16 (except 16e), 17 (except 17e), 18 Pro and Duo; "4K60"; DisplayPort or HDMI 2.0.
- **CONFIRMED.** I fetched support.apple.com/en-us/105099 today. It lists exactly "iPhone 18 Pro models, iPhone Duo, iPhone 17 models (except iPhone 17e), iPhone 16 models (except iPhone 16e), iPhone 15 models". It says "iPhone uses the DisplayPort protocol … up to 4K resolution and 60Hz" and "HDMI 2.0 … 4K60". It quotes the mirroring and second-screen exception word for word.
- The report's "published 2026-10-22" date is **UNVERIFIED** (the page shows no date).

**3. The 16e, 17e and Air have no DP-alt video.**
- **CONFIRMED.** None of the three appears on Apple's list.
- For the Air, Tom's Guide and Appleosophy say its spec page leaves out "DisplayPort".
- For the 16e, Apple Discussions thread 256136936 says its spec page reads "Charging, USB 2", with no DisplayPort.

**4. "You can't get the screen over the iPhone's USB port this way (HID route)."** (prior-art, short answer; esp32-usb-host verdict: "a device-role ESP32 … never the screen without an app")
- **REFUTED as worded.** On DP-capable iPhones the screen does leave through the same USB-C port, as DisplayPort alt mode. Glassbox does exactly this.
- Correction: the *ESP32* cannot receive that video. It has no DP or HDMI sink, and its full-speed OTG port cannot host a UVC capture device usefully. The *port* is not the limit; the *receiver* is. An app-less "see" over the cable needs a DP-alt-to-HDMI hub plus a capture box (PicoKVM or similar).

**5. iOS ignores USB HID digitizer, touchscreen and multi-touch reports; only a Generic-Desktop mouse works.**
- **CONFIRMED as glassbox's measurement.** `glassbox/docs/design/ipad_mini_migration.md:473-482`: "HID digitizer / touchpad / Magic-Trackpad input is ignored by iOS — only Generic-Desktop mouse works."
- The iPad multi-touch descriptor test (Apple ADG Ch.15 descriptor, four variants, every report dropped) is also confirmed in that file.
- "Gated behind MFi or USBDriverKit" is glassbox's *inference*, not something they tested.
- Supporting mechanism, my reading of pymobiledevice3's notes: `pymobiledevice3/remote/core_device/hid_service.py:109-112,145-147`. backboardd silently drops digitizer events from surfaces it tags `authenticated: NO … eventSource: externalAccessory`. Only the CoreDevice path with an active media stream gets `authenticated: YES`. So the one route to synthetic *touch* is the iOS 27 developer path, never a USB peripheral.
- The Elo quote is **UNVERIFIED**; I did not fetch it.

**6. The pointer needs AssistiveTouch, "including on iOS 27".** (video-hid-gadgets §2: "still needs AssistiveTouch on")
- **REFUTED / UNVERIFIED, leaning refuted.**
  - The r/iPhoneDuo post the report cites actually says the opposite. It says to enable *Pointer Control*, and that "previous to iOS 27 this would give you basically a virtual finger, but now you get full mouse support just like iPad" (hover, right-click), tested on an iPhone 12 mini.
  - AbilityNet's "How to use a mouse or trackpad with your iPhone or iPad in iOS 27" pairs a mouse and points to Settings › General › Trackpad & Mouse and Accessibility › Pointer Control. It never mentions AssistiveTouch.
  - Apple's support article 111775 still describes the AssistiveTouch path.
  - Every glassbox and esp32-iphone-agent measurement predates iOS 27. The glassbox FKA capture is from iOS 26.5 (`glassbox/docs/reference/ios_full_keyboard_access_commands.md:5`).
- Correction: on iOS 27 an iPhone may take a native, iPad-style pointer with no AssistiveTouch. Test this on the device. The calibration, settle and drag findings may change under it.

**7. The absolute pointer works; it is the esp32-iphone-agent default; only one mouse can be in the descriptor.**
- **CONFIRMED.**
  - `esp32-iphone-agent/hardware/hid_bridge/hid_mode.h:16-18`: the pointer is absolute "(the default)".
  - `hid_dual.h`: "the USB descriptor has one of the two".
  - `docs/hid-mode-switch.md`: "with both, iOS took no click from the relative one (iPhone 15, 2026-11-23)".
  - Glassbox uses `absMouseReport` with a 0–32767 range (`effector.py:517-523`, `config.py:38-48`).
- "Absolute works from iOS 17" (ghosthand) is **UNVERIFIED**: ghosthand is not in the local clones.
- esp32-iphone-agent itself claims iOS 16.4+ (`README.md:57,173`).

**8. "On iOS 17+ an absolute drag becomes a long-press; swipes must be relative reports, ≤8 units per report."** (ghosthand, as cited)
- **REFUTED as a general rule.** Glassbox does swipes, drags, list scrolls and the app-close home-bar drag with **absolute** reports on iOS. In `glassbox/glassbox/effectors/picokvm/effector.py`, `_drag_path` sends `report(x1,y1,0)` twice, settles, sends `report(x1,y1,1)`, takes 20 interpolated absolute steps with the button held, then releases.
- Correction: absolute stepped drags work on glassbox's rig. Ghosthand's result may be specific to its BLE stack or its timing.

**9. Glassbox's click timing: settle ≥250 ms, press 100 ms; long press ≥1500 ms.**
- **CONFIRMED.** `glassbox/glassbox/effectors/picokvm/config.py:104-115`.
- "100 ms, or Notification Center opens" is ghosthand's figure and is **UNVERIFIED**.

**10. The iPhone scroll wheel works only after a UDC bounce, a warm-up and a throwaway first tick; 599 px per 30 ticks; opt-in.**
- **CONFIRMED.** `config.py:62-100` and `ipad_mini_migration.md:484-492`.

**11. Full Keyboard Access shortcuts: Cmd-H Home, Cmd-[ Back, Cmd-Up App Switcher, Cmd-C Control Center, Cmd-N Notification Center.**
- **PARTLY REFUTED.** `glassbox/docs/reference/ios_full_keyboard_access_commands.md` says:
  - The FKA device commands default to **Fn**. Glassbox *remapped them to Cmd on the device* on 2026-05-19.
  - Cmd-H Home uses the ordinary hardware-keyboard path.
  - **Recents (Cmd-Up) is marked unreliable** ("Do not treat `recents()` as reliable").
  - Cmd-[ is not among the captured commands; it appears only in the README.
- Correction: Cmd-C, Cmd-N and Cmd-Up need a one-time remap in Settings › Accessibility › Keyboards › Full Keyboard Access › Commands. Otherwise send the Fn variants. Cmd-Space (Spotlight) for opening apps is not covered by any test in the local code: **UNVERIFIED**.

**12. Capture boxes lack HDCP, so DRM video goes black; wired mirroring may hide secure screens.**
- **UNVERIFIED.** It is plausible, but no primary source was checked.
- esp32-iphone-agent `README.md:337` says this only for **AirPlay**: "iOS does not mirror some screens (passcode entry, Apple Pay, DRM video)… Mirroring stops when the phone locks." That does not cover wired DP.

**13. Wired Accessories (iOS 26+) has four options, defaulting to "Automatically Allow When Unlocked".**
- **CONFIRMED.** Macworld 2945482 and 9to5mac (2025-09-21): Settings › Privacy & Security › Wired Accessories offers Always Ask, Ask for New, Automatically Allow When Unlocked, and Always Allow.
- "Before the first unlock a wired HID cannot type the passcode, even with Always Allow" is **UNVERIFIED**.

**14. The watch can be the HID source on the hub's USB-A port.**
- **CONFIRMED in principle.** The board's USB-C has Rd (5.1 kΩ pull-downs, which make it a sink), per the esp32-usb-host report's schematic reading. An A-to-C cable from the hub therefore makes the watch a device, and VBUS from the hub reaches the AXP2101, which charges the watch.
- It needs TinyUSB OTG in place of USB-Serial-JTAG (they share one PHY). Glassbox's KVM gadget and the watch cannot both be the single pointer; pick one.

**15. On a CoreDevice touch path (iOS 27), the stream is required and the video is gated at 27.0.**
- **CONFIRMED.**
  - `pymobiledevice3/remote/core_device/display_service.py:43-44`: `VIDEO_STREAM_MIN_VERSION = Version("27.0")`; older versions "never send a frame".
  - `hid_service.py:109-116,699-713`: a stream must be active; its RTP payload is discarded.
  - `hid_service.py:16-20`: universalhidservice is the working touch path; Indigo is confirmed only for buttons.

## Verdict
The single-port claim (DP-alt video out plus a USB HID pointer and keyboard in, through a powered hub) holds on iPhones that support DP: 15, 16 (except 16e), 17 (except 17e), 18 Pro and Duo. It needs no app, no Developer Mode, no DDI and no pairing.

The ESP32 can only be the hands; it cannot receive the video, so the reports' "never the screen over USB" really means "not into an ESP32".

iOS accepts only a mouse or keyboard from a USB peripheral, never touch or digitizer reports. True touch comes only from CoreDevice on iOS 27 with Developer Mode, a DDI and a live media stream.

Two corrections:
- The claim that iOS 27 still needs AssistiveTouch is likely wrong (iOS 27 Pointer Control looks like a native pointer).
- The claim that absolute drags fail is contradicted by glassbox.

## Exact requirements list (DP plus HID route)
1. An iPhone on Apple's 105099 list. The Air, 16e, 17e and all Lightning models are excluded.
2. A USB-C hub with DP-alt HDMI out, a USB-A host port and **PD power-in, with a charger attached**.
3. An HDMI capture box with network access (PicoKVM or similar) running a relay that dials out to the Worker.
4. A HID source on the hub's USB-A port: the KVM's gadget, or the watch in TinyUSB OTG mode with a single absolute mouse and a keyboard (USB-Serial-JTAG is lost).
5. One-time settings on the phone:
   - AssistiveTouch, or on iOS 27 Pointer Control (to be tested on the device);
   - tracking speed and sensitivity set to match the calibration;
   - Full Keyboard Access with its commands **remapped from Fn to Cmd**, or send Fn;
   - Auto-Lock set to Never;
   - Wired Accessories set to Always Allow or Automatically Allow When Unlocked.
6. A human unlocks the phone after every reboot (whether HID works before the first unlock is unverified).
7. Not covered: multi-touch, an accessibility tree, DRM video (unverified), and second-screen apps, whose content differs from what the phone shows.

Key local evidence:
- /Users/zeus/hub/iphone-agents/glassbox/README.md
- /Users/zeus/hub/iphone-agents/glassbox/docs/design/ipad_mini_migration.md
- /Users/zeus/hub/iphone-agents/glassbox/glassbox/effectors/picokvm/{config.py,effector.py}
- /Users/zeus/hub/iphone-agents/glassbox/docs/reference/ios_full_keyboard_access_commands.md
- /Users/zeus/hub/iphone-agents/esp32-iphone-agent/hardware/hid_bridge/{hid_mode.h,hid_dual.h,ble_hid.h}
- /Users/zeus/hub/iphone-agents/esp32-iphone-agent/docs/hid-mode-switch.md
- /Users/zeus/hub/iphone-agents/pymobiledevice3/pymobiledevice3/remote/core_device/{hid_service.py,display_service.py}