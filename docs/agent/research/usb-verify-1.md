# Verifier #1: the iOS 27 CoreDevice claims (screenshot, AX tree and tap with no app; Developer Mode and DDI)

I read the code in `/Users/zeus/hub/iphone-agents` and ran none of it. Paths below are relative to `pymobiledevice3/pymobiledevice3/` (pmd3) or `go-ios/` unless written in full. I did no web or Apple-doc checks; every verdict below rests on the clones alone.

The biggest problems:
- **Re-mounting the DDI after every reboot (all reports): contradicted by pmd3's own cryptexd code.** The developer image installed this way survived a reboot in their test.
- **The kernel TUN requirement for touch (linux-dongle): refuted.** It is a go-ios limitation; pmd3 does it in userspace.
- **The DVT screenshot DDI requirement (linux-dongle): refuted.** On iOS 17+ it needs only Developer Mode.
- **"Only Cryptex1 on 27" (coredevice-no-app): refuted.** The personalized DMG is still an option except on some new boards.
- **A no-app host that reads the full AX tree (prior-art): unverified.** No host-side code reads `remoteAXService` in pmd3 or go-ios.

## A. Services and capabilities

**1. Display stream, HID (`universalhidservice`, `indigo`), `screencaptureservice`, `pasteboardservice` and `devicecontrol` ship only from DDI build 27A5194q, and `appservice` from 15A5160n.**
- **CONFIRMED.** `remote/ddi_services.py:33-55`.
- The file says these services come from the DDI's launch daemons, not from iOS itself (`:3-6`).
- go-ios `ios/hid/hid.go:26-29` and `ios/screencapture/screencapture.go:7` agree.

**2. Video needs iOS 27.0, and older versions "never send a frame".**
- **CONFIRMED.** `remote/core_device/display_service.py:42-44`.
- Correction: the same comment says older versions "accept the start request **and the HID input**".

**3. No touch on iOS 26 (coredevice-no-app's own inference).**
- **UNVERIFIED, and the reasoning is weak.**
- The HID gate is flipped by `action.mediastreamstart` itself; frames don't need to arrive (`hid_service.py:108-116`). On older versions that start request is accepted (`display_service.py:42-43`).
- go-ios says "below 27 the service is not in RSD at all", but only tested iOS 18, which answered 9021 (`hid.go:26-28`).
- A 27-series DDI installed as a cryptex is possible from iOS 26.4 (`services/cryptexd.py:187`). Whether touch then works on 26.4–26.x is untested. Treat it as unknown, not as "none".

**4. Touch needs a live media stream; the RTP can be thrown away.**
- **CONFIRMED.** `hid_service.py:108-116`, and `touch_session` at `:705-760`, which drains and discards the RTP.
- Add: the stream start times out when "the mediastream / dtuhidd daemon is likely wedged". pmd3's advice is to reboot the phone (`:750-755`). That is a reliability risk for a headless dongle.

**5. Touch requires a kernel TUN, so root or CAP_NET_ADMIN (linux-dongle).**
- **REFUTED as a general claim.** It is a go-ios limitation: `ios/display/receiver.go:12-14` and `ios/hid/session.go:42`.
- pmd3 binds the HID-gate RTP receiver on "pytcp stack over the userspace tunnel" (`hid_service.py:725-728`). Its stream code calls "the HID auth-gate stream" "transport-agnostic and userspace-safe" (`remote/core_device/screen_stream.py:535-549`).
- Correction: rootless works with pmd3. go-ios needs a kernel tunnel.

**6. Report formats: touchscreen `_ServiceID` 257, 58 bytes, report ID 0x09, five contacts; keyboard 39 bytes, report ID 0x01, `createService`, 0x100002001.**
- **CONFIRMED.** `hid_service.py:59-95, 126-136, 351-375, 445, 596-683`.
- On a foldable, 257 is the cover panel and 258 the inner one (`:459-472`).
- Indigo's keyboard, scroll and digitizer events are **not** reverse-engineered; only its buttons work (`:6-14`).

**7. Typing through the virtual HID keyboard, as a recommended go-ios runtime would do (linux-dongle).**
- **PARTLY REFUTED.** The keyboard path exists only in pmd3.
- go-ios `ios/hid` has no keyboard and no `createService`; a grep returns nothing.
- go-ios's CLI offers only `hid button|hinge|muteswitch|orientation` (`main.go:98-101`). There is no CLI tap.
- Correction: go-ios needs the keyboard ported from pmd3.

**8. Pasteboard as a typing fallback on "iOS 17+" (linux-dongle).**
- **REFUTED.** `com.apple.coredevice.pasteboardservice` first ships in DDI 27A5194q (`ddi_services.py`). It is iOS 27 only.

**9. AX press (`AXAction-2010`) works only on processes with `task_for_pid-allow`.**
- **CONFIRMED.** `services/accessibilityaudit.py:545-602`.
- The AX read is a focus walk: `move_focus` at `:658`, `iter_elements` at `:757`.
- Selection mode swallows touches on iOS 27: go-ios `ios/accessibility/accessibility_control.go:188-196`.

**10. A full read-only AX tree via `remoteAXService` on a no-app host (prior-art; ipb's `ui --deep`).**
- **UNVERIFIED.** `remoteAXService` appears nowhere in pmd3 or go-ios.
- Its only local implementation is inside Actell's iOS app. It is limited to iOS 27.0, build 24A437, AX API 26, and "Developer Mode … still a prerequisite; first pairing and DDI prep are still not computer-free" (`actell/coredevice/docs/ACCESSIBILITY.md`).
- ipb is not in the local clones and was not checked.
- Correction: what is proven app-less is the focus-walk AX only.

**11. AX returns no elements while the phone is locked, and a locked phone won't start a new DisplayService session.**
- **CONFIRMED.** `cli/developer/accessibility/__init__.py:60-67` and `screen_stream.py:873-878`.
- The power assertion against auto-lock is at `screen_stream.py:2881-2900`.

**12. A screen-sharing indicator shows, and the camera and mic are blocked; error 9022 means the media is in use.**
- **CONFIRMED.** `display_service.py:21, 38, 265-272`.

**13. Screenshots.**
- screenshotr needs the DDI: **CONFIRMED**. `services/screenshot.py:11-19` passes `is_developer_service=True`.
- "DTX instruments screenshot | DDI, any iOS 17+" (linux-dongle): **REFUTED**. pmd3's docs say: "iOS 17+: `developer dvt` needs only Developer Mode. `developer core-device` always needs the DDI" (`docs/guides/cli-recipes.md:384-386`).
- Correction: on iOS 17+ the DVT screenshot (go-ios `ios/instruments/helper.go:16-18, 43`, `screenshot.go:18`) needs **Developer Mode, a tunnel and pairing, but no DDI**. It is the cheapest app-less way to see the screen.

## B. Developer Mode, DDI and tunnel

**14. Developer Mode exists from iOS 16. `amfi enable` fails when a passcode is set (`DeviceHasPasscodeSetError`); `reveal` and `post-restart accept` exist.**
- **CONFIRMED.** `lockdown_service_provider.py:13`, `services/amfi.py:44-56, 58-91, 130-141`, `cli-recipes.md:391-395`.
- Developer Mode "survives reboots" is not checked in the code, though it is consistent with it.
- prior-art's "a computer is likely needed to reveal it" is consistent: `reveal` is a lockdown/AMFI call from a paired host. Any host works, including the dongle; no Mac is needed.

**15. "27+: only the Cryptex1 DDI via cryptexd" (coredevice-no-app).**
- **REFUTED.** Cryptex is only the default from 27 (`services/mobile_image_mounter.py:359-364`).
- `--image personalized-dmg` still works on 17+ "as long as the DDI's build manifest lists its board" (`cli-recipes.md:404-417`).
- Newer boards (the iPhone 18 series) work only with the cryptex.
- iOS installs the DDI as a cryptex from **26.4** (`cryptexd.py:180-187`).
- The cryptex install needs an RSD tunnel (`mobile_image_mounter.py:687-698`).

**16. "The DDI does not survive a reboot; re-personalize with a fresh TSS ticket every boot" (all reports; also pmd3's own `cli-recipes.md:397`).**
- **REFUTED / CONTESTED for the cryptex DDI.** The evidence in pmd3's cryptexd code contradicts the docs.
  - pmd3 installs with `DDI_PERSISTENCE = 2`, which is what Xcode sends. "Checked on a virtual iPhone17,3 26.4 by installing the DDI and rebooting: a `persistence` of 0 is gone after the reboot, 1 and 2 both survive it" (`cryptexd.py:154-167`).
  - The code reads 2 as "until software update".
  - go-ios sends the same values (`ios/imagemounter/cryptex.go:36-37, 492-493`).
  - `auto_install_ddi` handles "installed but not mounted" by uninstalling and reinstalling (`cryptexd.py:585-592`).
- **TSS is not needed on every mount** for the personalized DMG either. pmd3 (`mobile_image_mounter.py:431-438`) and go-ios (`personalized_image_mounter.go:76-103`) both reuse the manifest already on the device and go to TSS only on `MissingManifestError`.
- Correction:
  - DMG path (17–26): re-mount after reboot, usually without TSS.
  - Cryptex path (26.4+/27): likely persists until a software update, as verified only on a virtual 26.4 device.
  - A first install, or an iOS update, needs Apple TSS online.
  - Plan for a "check, then install if missing" step on reconnect.

**17. Tunnel transport.**
- `CoreDeviceProxy` over lockdown on 17.4+: **CONFIRMED** at `remote/tunnel_service.py:1396`.
- QUIC removed in 18.2: **CONFIRMED** at `:730`.
- The pmd3 TCP tunnel requires Python 3.13+ (same line). linux-dongle's "`requires-python >=3.9`" is therefore misleading for the tunnel.

**18. CoreDevice commands always need Developer Mode and the DDI.**
- **CONFIRMED.** `cli-recipes.md:599-603` and `docs/guides/screen-mirroring.md:15-17`.

## C. Prior-art and transport claims

**19. "Actell verified screenshot + tap with no app."**
- **REFUTED as worded.** Actell's tap was verified with its iOS app doing all the CoreDevice work.
- `COMPATIBILITY.md:7` covers one ESP32-NCM run, which got authentication, a video screenshot and a foreground test-button touch.
- `:14` says first-time DDI preparation, recovery after a reboot and long runs are still **not accepted**.

**20. The Lumina-monitor quote, and ipb as "installs nothing".**
- **UNVERIFIED.** Neither project is in the local clones.

## Verdict

**Conditional yes on iOS 27, from a USB host. It is not possible from the watch in its current USB-device role.**

With no app on the phone, the developer services give:
- **Seeing the screen:**
  - On iOS 17+: the DVT screenshot, which needs Developer Mode but no DDI.
  - On iOS 27: the PNG capture service and the live stream, which need the DDI.
- **Control:**
  - On iOS 27 with the DDI: touch, drag, buttons and the virtual keyboard. Touch only works while a media stream is running; that works rootless in pmd3, while go-ios needs a kernel tunnel and has no keyboard.
  - Below 27: touch is unproven either way. The 26.4–26.x range is open.
  - The UI can be read only by a coarse AX focus walk. A deep-tree read without an app is unproven.

## Exact requirements list

1. **iOS version:**
   - iOS 27.0+ for HID, the capture service and video.
   - iOS 17+ is enough for the DVT screenshot, the focus-walk AX and appservice launch.
2. **USB host role for the controller.** The controller must be the USB host for usbmux and lockdown. The watch's present device role does not qualify.
3. **Trust pairing once.** The phone must be unlocked, the user taps Trust and enters the passcode. The lockdown pair record is stored on the controller.
4. **Developer Mode on, once:**
   - `amfi enable` works only with no passcode;
   - otherwise `amfi reveal`, then the user flips the toggle, reboots and confirms.
   - Any paired host can do this; no Mac or Xcode is needed.
5. **A tunnel:**
   - 17.4+: `CoreDeviceProxy` (lockdown) over TCP. pmd3 needs Python 3.13+.
   - 17.0–17.3: QUIC.
   - Either a userspace tunnel (pmd3) or a kernel TUN (go-ios media).
6. **A DDI for CoreDevice:**
   - iOS 27: the Cryptex1 install over cryptexd through RSD, or the personalized DMG if the board is in the manifest.
   - The first install needs an Apple TSS signature (online). The device-side manifest is reused afterwards.
   - The cryptex DDI with `persistence=2` likely survives a reboot, until a software update. That was verified only on a virtual 26.4 device.
   - Keep a "check, then reinstall" step on every connect.
7. **The phone unlocked:**
   - unlocked at least once since boot;
   - unlocked during the session (no AX elements and no new stream while locked);
   - a power assertion held against auto-lock.
8. **For touch and typing:**
   - a running `displayservice` media stream (the RTP can be dropped);
   - AX selection mode off;
   - the camera and mic must not be in use (9022);
   - the user will see the screen-sharing indicator.
9. **Software:** pmd3 has the complete HID set, including the keyboard. go-ios needs the keyboard ported from pmd3. A deep AX tree would need porting Actell's `remoteAXService` DTX reader, which is tied to build 24A437.