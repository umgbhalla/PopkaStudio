#!/usr/bin/env python3
"""host_bridge.py - the Mac that holds the iPhone dials the popka-agent Worker and runs the tasks it is sent.

  watch / curl --POST /v1/task--> Worker (Hub Durable Object) --wss--> this --> phone.py main(task) --> the iPhone

Outbound only (no open ports on the Mac); reconnects with backoff after sleep or a network change; one task at a
time (the phone has one screen). The Worker's URL and HOST_TOKEN come from the repo's .env (agent/worker, 2026-12-01).
  .venv/bin/python host_bridge.py
"""
import asyncio, json, os, platform, sys, time, traceback
from pathlib import Path

import websockets

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import phone  # noqa: E402  (loads .env too)

URL = os.environ.get("POPKA_AGENT_URL", "").rstrip("/").replace("https://", "wss://") + "/v1/host"
TOKEN = os.environ.get("HOST_TOKEN", "")


async def phone_present():
    """usbmux sees the iPhone (USB or Wi-Fi pairing)? Checked before any model call: a missing phone costs nothing."""
    p = await asyncio.create_subprocess_exec(str(HERE / ".venv/bin/pymobiledevice3"), "usbmux", "list",
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, env={**os.environ, "_ZO_DOCTOR": "0"})
    out, _ = await asyncio.wait_for(p.communicate(), 15)
    return b"UniqueDeviceID" in out


def trim(rec):
    """What goes back to the caller: the outcome and the numbers, the log's tail (the full record stays in runs/)."""
    claim = rec.get("claim") or {}
    return {"success": rec.get("success"), "path": rec.get("path"), "answer": claim.get("answer"), "proof": claim.get("proof"),
            "summary": claim.get("summary"), "verified_by": rec.get("verified_by"), "model_calls": rec.get("model_calls"),
            "seconds": rec.get("seconds"), "cost_usd": rec.get("cost_usd"), "log_tail": (rec.get("log") or [])[-12:]}


async def serve():
    lock = asyncio.Lock()
    backoff = 1
    while True:
        try:
            async with websockets.connect(URL, additional_headers={"Authorization": f"Bearer {TOKEN}"}, ping_interval=25, max_size=2**22) as ws:
                backoff = 1
                await ws.send(json.dumps({"type": "hello", "host": platform.node(), "pid": os.getpid(), "at": time.time()}))
                print(f"[bridge] connected to {URL}", flush=True)

                async def run(m):
                    async with lock:  # one screen, one task
                        t0 = time.time()
                        print(f"[bridge] task {m['id'][:8]}: {m['task']}", flush=True)
                        try:
                            if not await phone_present():
                                out = {"success": False, "error": "the iPhone is not connected to the host Mac (USB)", "model_calls": 0, "cost_usd": 0}
                            else:
                                rec = await phone.main(m["task"], bool(m.get("fresh")))
                                out = trim(rec)
                        except BaseException as e:  # SystemExit from a lock the host could not open, too
                            out = {"success": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]}
                        out["host_seconds"] = round(time.time() - t0, 1)
                        await ws.send(json.dumps({"type": "result", "id": m["id"], **out}, default=str))
                        print(f"[bridge] task {m['id'][:8]} done: success={out.get('success')} in {out['host_seconds']}s", flush=True)

                async for raw in ws:
                    m = json.loads(raw)
                    if m.get("type") == "task":
                        asyncio.create_task(run(m))
        except (OSError, websockets.WebSocketException) as e:
            print(f"[bridge] disconnected ({e}); retrying in {backoff}s", flush=True)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 60)


if __name__ == "__main__":
    if not TOKEN or "wss://" not in URL:
        raise SystemExit("set POPKA_AGENT_URL and HOST_TOKEN in the repo's .env")
    asyncio.run(serve())
