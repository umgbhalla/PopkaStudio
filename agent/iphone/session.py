"""session.py - one held connection to the iPhone: one userspace tunnel, one media stream, one virtual keyboard.

Why held: each pymobiledevice3 CLI call opens its own tunnel and its own screen-mirroring media stream (the gate iOS
puts on injected touches) and tears both down after. That costs ~1.5 s per action, and the stream going away again
and again paused the phone's music (seen 2026-11-30: one tap kept it playing, three quick taps paused it). One stream
for the whole run: actions take tens of ms and the audio route changes once at the start, once at the end.
"""
import asyncio
import contextlib

from pymobiledevice3.remote.userspace_tunnel import UserspaceRsdTunnel
from pymobiledevice3.remote.core_device.hid_service import touch_session, ASCII_TO_HID, KEY_LEFT_SHIFT
from pymobiledevice3.remote.core_device.screen_capture_service import ScreenCaptureService
from pymobiledevice3.remote.core_device.app_service import AppServiceService
from pymobiledevice3.cli.developer import core_device as cdcli

NAMED_KEYS = {"backspace": 0x2A, "enter": 0x28, "escape": 0x29, "tab": 0x2B,
              "right": 0x4F, "left": 0x50, "down": 0x51, "up": 0x52}


class Session:
    def __init__(self, udid=None):
        self.udid = udid
        self.stack = contextlib.AsyncExitStack()
        self.rsd = self.hid = None
        self.tsid = self.kb = None

    async def __aenter__(self):
        self.rsd = await self.stack.enter_async_context(UserspaceRsdTunnel(serial=self.udid))
        self.hid = await self.stack.enter_async_context(touch_session(self.rsd))
        self.tsid = await cdcli._touch_service_id(self.hid, None)
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    async def screenshot(self) -> bytes:
        async with ScreenCaptureService(self.rsd) as sc:
            return (await sc.capture_screenshot())["image"]

    async def tap(self, x, y):
        await cdcli._do_tap(self.hid, x, y, tsid=self.tsid)

    async def drag(self, x1, y1, x2, y2, steps=30, duration=0.5):
        await cdcli._do_drag(self.hid, x1, y1, x2, y2, steps, duration, tsid=self.tsid)

    async def _keyboard(self):
        if self.kb is None:
            self.kb = await self.hid.create_keyboard_service()
            await asyncio.sleep(0.3)  # (iOS attaches it asynchronously: an early Shift latches - hid_service.py)
        return self.kb

    async def press(self, usages, hold=0.04, gap=0.02):
        kb = await self._keyboard()
        await self.hid.send_keyboard(kb, usages)
        await asyncio.sleep(hold)
        await self.hid.send_keyboard(kb, ())
        await asyncio.sleep(gap)

    async def type(self, text):
        kb = await self._keyboard()
        for ch in text:
            usage, shift = ASCII_TO_HID[ch]
            if shift:
                await self.hid.send_keyboard(kb, (KEY_LEFT_SHIFT,))
                await asyncio.sleep(0.04)
            await self.press((KEY_LEFT_SHIFT, usage) if shift else (usage,))

    async def key(self, name, count=1):
        for _ in range(count):
            await self.press((NAMED_KEYS[name],))

    async def launch(self, bundle_id):
        async with AppServiceService(self.rsd) as apps:
            return await apps.launch_application(bundle_id)

    async def list_apps(self):
        async with AppServiceService(self.rsd) as apps:
            return await apps.list_apps()
