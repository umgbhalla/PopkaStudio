# Can an ESP32-S3 itself be the "USB device" that sees and controls the iPhone? (esp32-usb-host)

Short answer: yes in principle, and someone has already done the hard parts on an ESP32-S3. Our Waveshare board cannot do it on its own, though. Its USB-C port is wired sink-only and cannot supply 5 V.

## (a) ESP32-S3 as USB host to an iPhone

**Speed.** The ESP32-S3 OTG port only runs at full speed (12 Mbit/s); it has no high-speed PHY. Both ESP32-S3 USB/IP projects say so: yunsmall/usbipdcpp_esp32 says "ESP32-S3 supports Full Speed (12Mbps) and Low Speed", and pldrobot/ESP32S3-USBIP-Server says "the ESP32-S3 USB PHY is Full/Low Speed only". High speed needs an ESP32-P4.

**Does an iPhone enumerate its usbmux and NCM interfaces at full speed? Yes, there is direct evidence.**
- Project: github.com/xmz28/Carplay-S3, ESP-IDF 5.5.5 on an ESP32-S3 N16R8.
- Phone: iPhone 17 Pro Max, VID:PID `05ac:12a8`.
- Its README says the log "read the phone and Full Speed USBMUX / NCM descriptors". The firmware then sends the `C0/52` mode request, selects configuration 6, and runs USBMUX v2.
- The mode request is documented on The Apple Wiki ("iOS USB device modes"): `bmRequestType 0xC0, bRequest 0x52, wIndex = mode`.
  - Mode 3 adds configuration 5 (usbmux + NCM).
  - Mode 4 adds configuration 6 (usbmux + USB Ethernet + NCM).
- go-ios does the same before it opens configuration 5: `go-ios/ncm/usb.go:133` (control 0xC0/69) and `:139` (control 0xC0/82, wIndex 3), then `:146` `device.Config(5)`.
- For our purpose the mode switch isn't needed: plain usbmux is present in the default configurations 3 and 4.

**Throughput.** Full-speed bulk tops out near 1.2 MB/s in theory and is lower in practice.
- A full-resolution PNG screenshot over the developer (DVT) service is about 2–4 MB, so expect roughly 2–5 s per frame.
- Carplay-S3 shows how much video fits: H.264 at 320×192, about 6–8 FPS.
- That is fine for an agent that acts after each screenshot. It is not enough for live mirroring.

**Power and USB-C role on our board.** I read the Waveshare schematic (`files.waveshare.com/wiki/ESP32-S3-Touch-AMOLED-1.75/ESP32-S3-Touch-AMOLED-1.75.pdf`, page 1).
- CC1 and CC2 each have a **5.1 kΩ pull-down (Rd)**, so the port is a fixed sink/device.
- VBUS runs through a TVS diode straight into the **AXP2101 VBUS input**. There is no load switch, no GPIO-controlled VBUS, and no 5 V boost.
- I found no OTG/boost output on the AXP2101 (I inferred this; I did not check its datasheet). Supporting hint: M5Stack Core2 v1.1 adds a separate SY7088 boost chip next to it.
- Waveshare's HARDWARE_REFERENCE.md describes the port only as "native USB for flashing and serial/JTAG" and warns about backfeed into the AXP2101.
- Actell's `devices/esp32/docs/HARDWARE.md:9` says the same thing in general: CC resistors decide the USB-C role, and enabling host mode in software does not change it.
- Carplay-S3 hit this exact problem: "Type-C to Type-C direct had no enumeration event."

**What that means for each phone type:**
- **USB-C iPhone (15 and later):** with a C-to-C cable the phone sees our Rd and becomes host and power source. That is Actell's direction, and it is the opposite of what we need. To make the ESP32 the host you need a USB-A-to-C cable, whose built-in pull-up makes the phone a sink. On the board side add a C-male-to-A-female OTG adapter, and supply 5 V from outside, either through a **powered USB 2.0 hub** or a Y-cable that injects 5 V.
  - Hubs work with ESP-IDF 5.5 or later (`CONFIG_USB_HOST_HUBS_SUPPORTED`).
  - Make sure the injected 5 V cannot backfeed into the AXP2101.
- **Lightning iPhone:** the phone is always the device, but the same external 5 V is still needed.

**Software.**
- ESP-IDF's USB Host Library (esp-usb) gives raw control and bulk transfers. That is enough for usbmux, which is just two bulk endpoints on vendor interface class 0xFF, subclass 0xFE, protocol 2.
- Arduino-ESP32 3.x can call it (it ships a `USBHostIDF` example).
- There is no stock NCM host class driver. Carplay-S3 wrote its own (`src/ncm_host.cpp`, `src/ntb16.h`).

**Constraints:**
- The OTG port cannot be host and device at the same time (Espressif USB FAQ). So host mode excludes Actell's NCM-device mode and our USB HID mouse at runtime; you choose one at boot.
- Host mode takes over the shared PHY, so we lose USB-Serial-JTAG logging on that port. The 8-pin header's UART0 becomes the debug path. ROM download mode via BOOT still works.
- USB Restricted Mode applies: after about an hour locked, the iPhone refuses new wired data accessories unless Settings › Face ID & Passcode › Accessories allows them. iOS 26 and later may also prompt for new wired accessories. I did not verify that prompt.

## (b) Bridge: the ESP32 does USB only and forwards to a remote host

**USB/IP on an ESP32-S3 is real and maintained:**
- yunsmall/usbipdcpp_esp32 (S3 and P4, prebuilt binaries, Wi-Fi setup page).
- pldrobot/ESP32S3-USBIP-Server and its EspUsbIpServer Arduino library ("any USB device, no filtering, full/low speed").
- SMLIGHT U2L-Sharer, a commercial ESP32-S3 USB/IP product.

Path: ESP32 TCP port 3240 → Linux `usbip attach` → `vhci-hcd` → the stock usbmuxd or pymobiledevice3 sees a real USB iPhone.

Caveats:
1. It needs the Linux `vhci-hcd` kernel module. That rules out Cloudflare Workers and Containers; it needs a VPS or a home Linux box.
2. The protocol is plaintext and the client connects *to* the ESP32, so you need WireGuard or Tailscale, because the watch sits behind NAT.
3. Every USB request crosses Wi-Fi, so latency is high. A mode switch or re-enumeration drops the export.

**usbfluxd and netmuxd don't fit directly.** usbfluxd forwards the usbmuxd *client* socket protocol and needs a real usbmuxd at the far end. netmuxd speaks to Wi-Fi lockdown or to USB via `nusb`. Neither takes a raw usbmux byte stream from a microcontroller.

**Best bridge design (my recommendation): make the ESP32 a tiny usbmuxd server.**
- The ESP32 owns USB and the usbmux framing, and exposes the usbmuxd client protocol (plist messages: ListDevices, Listen, Connect, ReadBUID, Read/SavePairRecord) over a TCP tunnel that the watch opens outward.
- pymobiledevice3 (`usbmux.py:196`) and go-ios (`ios/usbmuxconnection.go:33`) both honour `USBMUXD_SOCKET_ADDRESS=host:port`. Every Apple protocol (lockdown, TLS, pairing, the iOS 17.4+ CoreDeviceProxy tunnel, DDI mounting, DVT screenshots, HID) then runs unchanged on the remote host. No kernel modules are needed, so a Cloudflare Container can host it; a Worker itself cannot run pymobiledevice3.
- The ESP32 side is roughly 1–2k lines: usbmux v2 framing plus a small plist codec. Carplay-S3's `src/usbmux.cpp` and `src/mux_channels.cpp` are a template.
- A ready-made reference for the server-side messages: Actell vendors one at `actell/coredevice/rust/vendor/idevice/src/usbmuxd/server.rs`.
- I know of no existing project that does exactly this.

## (c) Full Apple stack running on the ESP32

Partly proven already. Carplay-S3 runs all of this on the same chip with 8 MB of PSRAM:
- usbmux v2
- lockdown pairing with an RSA identity generated on the board and kept in a 64 KB NVS partition
- two TLS 1.2 sessions with the phone's key pinned
- iAP2
- NCM IPv6
- AirPlay with OpenH264 decoding

The pairing identity survived a reset and a replug.

What is still missing for screen and control on iOS 17.4 and later:
- **CoreDeviceProxy and the tunnel.** These are lockdown services; the tunnel is IPv6 packets inside TLS. lwIP can take those packets as a netif.
- **The remote service discovery (RSD) handshake and RemoteXPC.** RemoteXPC is HTTP/2 framing plus a binary XPC dictionary.
- **The Developer Disk Image.** Mounting the personalized image needs a TSS signing request to Apple (`gs.apple.com`) carrying the device's ECID and nonce. The image (DMG, trustcache and manifest) is streamed in, because 16 MB of flash is too small to keep it.
- **Screenshots via DVT.** That means the DTX protocol with NSKeyedArchiver encoding.
- **Touch via `com.apple.coredevice.hid.universalhidservice`.** pymobiledevice3 `remote/core_device/hid_service.py:16-20, :445` calls this path "confirmed working". Only its button path works on the Indigo service.

Memory is fine: a 3 MB PNG fits in PSRAM. The real cost is engineering effort, months of it, and fragility, because Apple changes these private protocols every iOS release. Verdict for (c): feasible but not worth it. Do (b) and keep the Apple logic on a host where pymobiledevice3 tracks iOS 27.

## (d) What Actell's ESP32-S3 USB NCM route actually does

**The ESP32 is the USB device and the iPhone is the host.** The phone powers the board. `devices/esp32/docs/HARDWARE.md:3` says so, and `shared/usb/usb_hid.c:14-26,44` shows it:
- Descriptor: VID `0x303a`, PID `0x4002` for NCM only or `0x4006` for NCM plus HID.
- One CDC-NCM function, plus an optional absolute mouse and keyboard.
- `self_powered=false`.

**Network side.**
- `shared/usb/usb_network.c:40-45` puts lwIP on `192.168.7.1/24` with no DHCP, gateway or forwarding. The app binds the phone's end, `.2`.
- `shared/ncm/developer_service.c:24-40` listens on `192.168.7.1:28767` and accepts only connections from `.2`.
- `shared/ncm/nd_relay.c:33-52` handles the relay commands. `NL1 OPEN` goes to the phone's own lockdown at `.2:62078`. `NR1 OPEN` goes to a RemotePairing endpoint found by mDNS (`nd_discovery.c`). `NR1 TUNNEL` opens a second stream to the port negotiated after authentication.
- `:96-104` connects and pumps bytes both ways with 2 KB buffers (also described in `coredevice/docs/INTEGRATION.md`).

**Why the phone needs it.** An iOS app cannot reach its own device's RemotePairing and CoreDevice services over loopback. It needs a real external interface whose peer sends the traffic back. The ESP32 is a hardware "hairpin": the app connects out over USB, and the ESP32 reconnects into the phone's services on that interface. The VPN route (LocalDevVPN, `coredevice/docs/LOCALDEVVPN.md`) does the same job in software.

**The firmware does no authentication.**
- `nd_pairing.c:1-3` says "No Pair Setup/Verify, credentials, or persistent host identity". It only sends the RPPairing greeting and parses the reply.
- `bridge_lockdown_probe.c` only sends a QueryType probe.
- The README says the firmware keeps no long-term pairing keys.

**The iPhone app still does everything else** (`coredevice/docs/PAIRING.md`, `INTEGRATION.md`):
- It publishes `_remotepairing-pairable-host._tcp`.
- The user confirms the PIN in the Developer Mode screen.
- It stores the controller keys.
- It runs pair-verify, TLS, CDTunnel, RSD and CoreDevice.
- It needs Developer Mode, a matching DDI and Local Network permission.
- It captures the screen and runs the agent.

**Input.** The optional HID config takes TAP, DRAG and STOP on TCP port 28766 (`docs/USB-CONTROL.md`) and drives an absolute mouse, which needs AssistiveTouch.

**Verified on hardware** (`coredevice/docs/COMPATIBILITY.md`): authentication, video screenshots and foreground taps. Long background runs, drags and full tasks are not verified.

So the app is required in Actell's design. The ESP32 is a loopback network dongle plus a mouse.

## esp32-iphone-agent `docs/hid-mode-switch.md`

- One image carries both USB HID and BLE HID; the mode is stored in NVS and the board restarts to switch. A board that never chose runs USB (`:22`).
- The USB descriptor is fixed before `setup()`, because TinyUSB refuses interfaces added later (`:30`). So which HID interfaces exist cannot follow a runtime mode.
- Only one mouse may be in the descriptor. With both absolute and relative present, iOS took no clicks from the relative one (iPhone 15, 2026-11-23, `:37`). The absolute mouse needs no calibration.
- Over BLE, Home is the swipe from the home bar, because iOS ignores AC Home there (`:49`).
- USB pairs with nothing. BLE pairs once under AssistiveTouch › Devices (`:17`).

The finding that matters here: USB HID gives control without any app (tap, type, swipe, Home, and opening apps via Spotlight) but **no screen**. Seeing the screen needs Screen Mirroring to a receiver, or an app.

## Verdict

- **No** for our board as it stands, and **no** for a plain ESP32-S3 USB *device* on its own. A device-role ESP32 gets control (HID) or a network path (NCM) but never the screen without an iPhone app.
- **Yes, with conditions,** for the ESP32-S3 as USB *host*. The iPhone enumerates usbmux and NCM at full speed (proven by Carplay-S3 on iOS 26/27-era hardware).
  - Practical design: (b), the ESP32 as a usbmuxd-protocol server over a tunnel to a remote pymobiledevice3 host. That gives screenshots (about 2–5 s each over full speed), touch and typing through CoreDevice HID, an accessibility-based UI tree, and app launch, all with no app on the iPhone.
  - Doing the whole stack on the chip, (c), is possible but not recommended.

## Exact requirements list

1. **Hardware:** the board's USB-C is Rd-only with no VBUS source, so it needs:
   - a USB-A-to-C cable (or Lightning cable) to the phone;
   - a C-male-to-A-female OTG adapter on the board;
   - external 5 V, from a powered USB 2.0 hub (needs ESP-IDF 5.5 or later with hub support) or a 5 V injection Y-cable;
   - a check that the 5 V cannot backfeed into the AXP2101.

   Alternative: a custom board with Rp, a VBUS load switch and current limiting.
2. **Firmware:** an ESP-IDF USB Host build (Arduino-ESP32 3.x can call it). Host and device cannot run at once, so it replaces HID/NCM-device mode at boot. Debug moves to UART0 on the header.
3. **Firmware:** the usbmux v2 framer and a usbmuxd-protocol server, reached through an outbound WebSocket/TCP tunnel to a host that sets `USBMUXD_SOCKET_ADDRESS`. Or use USB/IP (usbipdcpp_esp32) plus a Linux host with `vhci-hcd` over WireGuard.
4. **Remote host:** Linux, a VPS or a Cloudflare Container, not a Worker. It runs pymobiledevice3 or go-ios, keeps the pair record, does TSS, and fetches the DDI.
5. **iPhone, one time:**
   - unlock it and tap "Trust", entering the passcode, to create the lockdown pair record (survives reboot);
   - turn on Developer Mode, which needs a reboot and a confirmation and then persists;
   - allow USB accessories (Accessories setting, or keep the phone unlocked within the hour).
6. **iPhone, after every reboot:** re-mount the personalized DDI (TSS signing needs internet). Uses CoreDeviceProxy on iOS 17.4 and later; it falls back to RemotePairing on 17.0–17.3.
7. **No Mac, Xcode or iPhone app needed** in this design. Typing and complex gestures depend on the CoreDevice HID envelopes, which are only partly reverse-engineered. A fallback is to reboot the ESP32 into USB-HID device mode (AssistiveTouch absolute mouse plus keyboard).

Files: the schematic is at /private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/dl1/sch.pdf. The Actell firmware is under /Users/zeus/hub/iphone-agents/actell/devices/esp32/shared/{usb,ncm}/.