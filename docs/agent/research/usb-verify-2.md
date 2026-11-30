# Adversarial verifier #2: USB-host hardware and usbmux/USB-IP bridging claims

Sources: local clones under `/Users/zeus/hub/iphone-agents` (read only, nothing run), the Waveshare schematic (`/private/tmp/claude-501/-Users-zeus-hub-PopkaStudio/35719a65-3b4c-4284-a1f3-ef9668732e3c/scratchpad/dl1/sch.pdf`, read with pdftotext), the GitHub READMEs of Carplay-S3, usbipdcpp_esp32 and ESP32S3-USBIP-Server, and web searches. I could not open The Apple Wiki page on USB modes (HTTP 403).

## A. ESP32-S3 as USB host

1. **"The ESP32-S3 OTG is full speed only, 12 Mbit/s."** CONFIRMED.
   - Evidence: yunsmall/usbipdcpp_esp32 README:9-12 ("ESP32-S3: Full Speed (12Mbps) and Low Speed… High Speed … may not work correctly"). pldrobot/ESP32S3-USBIP-Server README:3,11 ("the ESP32-S3 USB PHY is Full/Low Speed only").
   - Correction: the S3 can reach about 1.15 MB/s (~9.2 Mbit/s) on vendor bulk, against a 1.216 MB/s ceiling. That figure comes from a search summary of the EspUsbHost library and Espressif's ESP-IoT-Solution page. Real class drivers are often far lower: atomic14 got 270–480 KB/s with MSC. coredevice-no-app guessed "8–9 Mbit/s", which is the best case, not typical.

2. **"OTG shares one PHY with USB-Serial-JTAG, so host mode loses USB serial."** CONFIRMED.
   - Evidence: `actell/devices/esp32/docs/HARDWARE.md` bullet 4 ("原生 USB OTG 与 USB Serial/JTAG 共用内部 PHY", i.e. native USB OTG and USB Serial/JTAG share the internal PHY).
   - The claim that "ROM download via BOOT still works" is plausible but I did not check it against a source.

3. **"The Waveshare 1.75 USB-C is sink-only: 5.1 kΩ Rd on CC1 and CC2, VBUS through a TVS into the AXP2101 VBUS input, no load switch or boost"** (esp32-usb-host). CONFIRMED, with one part not fully closed.
   - The schematic text has CC1/CC2 (`PIH10A5`/`PIH10B5`) next to two `5.1K` resistors. VBUS runs into the `PITVS1` TVS diode and then to the AXP2101 `VBUS` (>100 mil trace). The netlist shows no VBUS switch GPIO and no 5 V boost part.
   - The AXP2101 datasheet excerpts describe VBUS only as an input (3.9–5.5 V operating, OVP at 7 V). I found no boost/OTG output. Only third-party sites claim "USB 5V output", and they give no register for it.
   - "No 5 V source on the board" is therefore CONFIRMED as far as the schematic goes. "The AXP2101 has no boost" is not 100% closed, because I did not read every register in the full datasheet.
   - Correction to coredevice-no-app: its "the ESP32 must supply VBUS / present DFP" is correct as a requirement, but this board **cannot** meet it without an external 5 V source plus an Rp or A-to-C cable path.

4. **"An iPhone enumerates usbmux and NCM at full speed under an ESP32-S3 host, proven by Carplay-S3 on an iPhone 17 Pro Max (05ac:12a8)."** CONFIRMED.
   - Evidence: xmz28/Carplay-S3 README:30,33 ("已验证手机 iPhone 17 Pro Max … 05ac 12a8", i.e. verified phone; "日志已读到手机及 Full Speed 的 USBMUX / NCM 描述符", i.e. the log read the phone's Full Speed USBMUX/NCM descriptors). The README also lists USBMUX v2, lockdown with an RSA pair identity in a 64 KB NVS partition, and TLS 1.2 to the phone.

5. **"Carplay-S3 selects configuration 6, and its working connection was an A-to-C cable or OTG adapter with external 5 V."** UNVERIFIED and partly overstated.
   - The README says only "发送 C0/52 模式请求" (sends the C0/52 mode request), picks the config that has USBMUX/NCM, and that "Type-C 对 Type-C 直连曾没有枚举事件。更换连接后…" (a direct C-to-C link gave no enumeration event; after changing the connection, descriptors appeared).
   - The README does not say "config 6", and it does not say how the new connection was made. It adds "当前没有确认板上的 VBUS 开关 GPIO" (no VBUS switch GPIO has been confirmed on the board).
   - Correction: do not cite Carplay-S3 for a particular cable or power topology. It shows enumeration and nothing more about power.

6. **"go-ios mode switch: 0xC0/69, then 0xC0/82 with wIndex 3, then Config(5)."** CONFIRMED.
   - Evidence: `go-ios/ncm/usb.go:~133-146`, which sends `Control(0xc0,69,0,0,…)` and then `Control(0xc0,82,0,3,…)` when `confLen != 5`, followed by `Config(5)`. It then searches for a CDC data interface (class 10).
   - "Mode 4 adds configuration 6" and "usbmux is present in default configurations 3 and 4" are UNVERIFIED (the wiki returned 403). A search snippet confirms that bRequest 0x52 is `kVendorRequestSelectExtendedFunction` (Synacktiv), that NCM arrived in iOS 16, and that a USB reset reverts the mode.

7. **"Hubs need ESP-IDF ≥ 5.5 (`CONFIG_USB_HOST_HUBS_SUPPORTED`)."** PARTLY UNVERIFIED.
   - The option exists: a single hub, with multi-level hubs behind `CONFIG_USB_HOST_HUB_MULTI_LEVEL` (esp-usb docs). Each downstream device uses up a host channel.
   - The first IDF release that has it was not found, so drop the exact "5.5" unless it is checked in the IDF changelog.

8. **"Host and device cannot run at the same time on the S3 OTG port."** CONFIRMED in substance. It is one DWC2 OTG controller in a single role at a time, as the Espressif USB FAQ is cited saying. I did not re-fetch the FAQ.

9. **"The iPhone charges from the host's VBUS, with no software switch, at 0.5–1.5 A"** (linux-dongle). UNVERIFIED as numbers.
   - It is directionally right: a C-port host must source VBUS, and the iPhone will sink it.
   - The 0.5–1.5 A range and the "2.5–7 W" figure have no source. Treat them as estimates.

10. **"lockdown/usbmux is never served to a USB peripheral, so device-role always needs an app"** (coredevice-no-app section 0). PARTLY REFUTED or overstated.
    - usbmux is host-side only, which is CONFIRMED.
    - But with the ESP32 as an NCM device, the iPhone's lockdownd is reachable over IP. actell's `NL1 OPEN` goes to `.2:62078` (`coredevice/docs/INTEGRATION.md:24`).
    - The firmware also brings up an IPv6 link-local address (`shared/usb/usb_network.c`, `netif_create_ip6_linklocal_address`).
    - What is really missing in device role is a way to **pair** with no app. Network lockdown does not accept a new `Pair`, and the iOS 17+ RemotePairing PIN flow is driven by the app in actell (`PAIRING.md:3`).
    - Correction: say "no proven no-app path in device role", not "always impossible". An ESP32 that advertises `_remotepairing-pairable-host._tcp` over NCM on its own is untested (prior-art report's inference).
    - Also, actell's README:42 says the app binds the phone's address `192.168.7.2`. How that address gets onto the phone's NCM interface without an app is not documented.

## B. Linux boards as host

11. **Radxa Zero 3W has a USB 3.0 Type-C host port plus a USB 2.0 OTG port.** CONFIRMED from Radxa's product docs as I know them. I did not re-fetch them here. Low risk.

12. **Pi 5 downstream USB limit is 600 mA by default and 1.6 A with a 5 V/5 A supply.** CONFIRMED (Raspberry Pi documentation). I did not re-fetch it.

13. **"Pi Zero 2 W OTG VBUS is tied to the 5 V rail."** CONFIRMED in substance. The Zero has no VBUS switch, so the micro-USB data port's VBUS is the 5 V rail.

14. **"A kernel TUN plus root or CAP_NET_ADMIN is needed because the media stream (and therefore touch) needs it"** (linux-dongle section 2.4, requirement 7). REFUTED for pymobiledevice3; true only for go-ios.
    - go-ios: `ios/display/receiver.go:12-14,30-32` returns `ErrUserspaceTunnelUnsupported` ("the userspace stack registers TCP only").
    - pymobiledevice3: `remote/core_device/screen_stream.py:483-555` has `userspace_tunnel.UserspaceUdp` ("a socket on the pytcp stack, for the no-root userspace tunnel"). Lines 543-544 say callers including "the HID auth-gate stream" are "transport-agnostic and userspace-safe". `hid_service.py:726-727` says the same.
    - Correction: with pymobiledevice3, a rootless userspace tunnel can keep the stream running and inject touch. Only go-ios needs TUN. This also undercuts linux-dongle's choice of go-ios as the runtime when the host has no root.

## C. Bridging (USB/IP, usbmuxd over TCP)

15. **"pymobiledevice3 and go-ios honour `USBMUXD_SOCKET_ADDRESS=host:port`."** CONFIRMED.
    - pymobiledevice3: `usbmux.py:189-201`. If the value contains `:`, it is split into (host, port) over AF_INET.
    - Caveat: `split(":")` breaks on IPv6 literals.
    - go-ios: `ios/usbmuxconnection.go:31-50` accepts a `tcp://` scheme, or a bare `host:port`.
    - pymobiledevice3 `services/amfi.py:101,114` keeps `usbmux_address` across the Developer Mode reboot.

16. **"An idevice usbmuxd server reference exists in actell."** CONFIRMED. `actell/coredevice/rust/vendor/idevice/src/usbmuxd/server.rs:14-85` decodes `ListDevices`, `Listen` and `Connect`. It does not cover ReadBUID or Read/SavePairRecord.

17. **"A usbmuxd server on the ESP32 lets every Apple protocol run unchanged on a remote host, with no kernel modules, so a Cloudflare Container can host it."** PLAUSIBLE with corrections. "Unchanged, no conditions" is overstated.
    - It works because on 17.4+ the CoreDeviceProxy tunnel is a lockdown service, so it rides usbmux (`remote/tunnel_service.py:1395`).
    - With pymobiledevice3's userspace pytcp stack, including UDP for RTP (item 14), the remote side needs no TUN. That part is CONFIRMED in code.
    - Correction (a): the usbmuxd client protocol also needs `ReadPairRecord`, `SavePairRecord` and `ReadBUID`. Otherwise the host must supply the pair record itself. The ESP32 must also implement the usbmux v2 TCP-like layer (seq/ack/window) toward the phone for many simultaneous streams.
    - Correction (b): a Cloudflare Container cannot be dialled directly by the watch. Traffic comes in through the Worker as HTTP/WebSocket, so a WebSocket-to-local-TCP shim has to run inside the container. Whether Containers allow long-lived WebSockets and the CPU pymobiledevice3 needs is UNVERIFIED.
    - Correction (c), bandwidth: the touch auth-gate stream (`hid_service.py:~108-116`; Device Hub measured about 5.5 Mbit/s per `MOTION_TEAR_FINDINGS.md`) has to cross **full-speed USB and then Wi-Fi/WAN** to the container. That uses about 60% or more of the S3's best measured bulk rate.
    - Correction (d), WAN round trip: `screen_stream.py:603` has a stall watchdog, and `:1186-1189` treats the tunnel as about 1 ms local. Behaviour over a WAN round trip is UNVERIFIED.
    - Correction (e), image size: the per-boot DDI/cryptex transfer goes over the same path. Its size, and so the time over full speed, is UNVERIFIED.
    - The claim "no existing project does this" stands. I found nothing that contradicts it.

18. **USB/IP on an ESP32-S3 (usbipdcpp_esp32, ESP32S3-USBIP-Server, SMLIGHT U2L-Sharer) needs vhci-hcd, so not Workers or Containers.**
    - The two GitHub projects are CONFIRMED (READMEs read).
    - The vhci-hcd requirement is CONFIRMED in substance: a USB/IP client attach is a kernel module.
    - U2L-Sharer is UNVERIFIED.
    - Correction: USB/IP sends every URB over the network, so a long Wi-Fi round trip hurts the iPhone's isochronous-free bulk traffic less than it would a camera. The usbmux v2 window will still throttle throughput. The S3 projects say nothing about iPhones.

19. **"usbfluxd and netmuxd don't accept a raw usbmux byte stream."** UNVERIFIED (not in the local clones). It is consistent with what those tools are designed to do.

20. **"The ESP32-S3 cannot host a UVC capture dongle in practice"** (video-hid-gadgets). CONFIRMED in substance. usbipdcpp_esp32 README:38,289 says high-speed UVC requires the ESP32-P4.

## Verdict

- **The ESP32-S3 can be the iPhone's USB host:** CONFIRMED at full speed (Carplay-S3).
- **Our Waveshare 1.75 cannot be a host as built:** CONFIRMED. It has Rd on both CC pins and VBUS goes into the AXP2101 with no switch or boost. It needs external 5 V plus a host-role cable or adapter, and protection against backfeed.
- **The usbmuxd-over-TCP bridge:** sound at the protocol level (env-var support confirmed in both stacks). But touch on iOS 27 needs a ~5.5 Mbit/s stream through a link with at most about 9 Mbit/s of USB bandwidth plus WAN, so it is marginal and unproven.
- **Main factual error to fix:** "a kernel TUN or root is required" applies to go-ios only. pymobiledevice3 runs the stream and touch over its userspace tunnel.

## Exact requirements list (for the hardware and bridge layer)

1. External 5 V source to the iPhone: a powered hub or an injector, with a diode or switch so it cannot backfeed the AXP2101 VBUS. The phone side must see the board as host: an A-to-C cable with Rp, or a custom Rp plus a VBUS load switch.
2. ESP-IDF USB Host firmware. It replaces USB-Serial-JTAG, so debug moves to UART0, and it cannot run alongside HID/NCM device mode.
3. On the ESP32: usbmux v2 (multi-stream, windowed) plus the usbmuxd client protocol, including pair-record and BUID handling or offloading them, over an outbound WebSocket.
4. A remote host running pymobiledevice3 (userspace tunnel, no TUN) or go-ios (needs TUN for the stream and touch), with a WebSocket-to-TCP shim if it is a Cloudflare Container.
5. Budget about 5.5 Mbit/s of sustained stream for touch on iOS 27, against an S3 best case of about 9.2 Mbit/s. Measure it before committing to this design.