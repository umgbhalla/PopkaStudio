#!/usr/bin/env python3
"""iphone.py - Claude drives a USB-attached iPhone (iOS 27) with no app on the phone.

Eyes and hands are Apple's own developer services, reached through pymobiledevice3 over a no-root userspace tunnel
(the phone needs Developer Mode, trust once, and the developer disk image: 'iphone.py setup' mounts it). The brain is
claude-sonnet-5-5 at effort low with a handful of tools; every action returns a fresh screenshot so the model always
acts on what the screen shows now (sent != happened).

  iphone.py setup                      # mount the DDI, print Developer Mode
  iphone.py read                       # the screen's accessibility text
  iphone.py run "open Notes and write a note saying hi"
"""
import asyncio, base64, io, json, os, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PMD = str(HERE / ".venv" / "bin" / "pymobiledevice3")
OUT = HERE / "runs"
W_IMG = 600  # the model sees the screen this wide (1206 px phone -> 0.5x; ~1300 px tall): cheap and still legible

ENV = HERE.parent.parent / ".env"
for line in ENV.read_text().splitlines() if ENV.exists() else []:
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        if not os.environ.get(k.strip()):  # (the shell may export an empty one)
            os.environ[k.strip()] = v.strip()
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
EFFORT = os.environ.get("ANTHROPIC_EFFORT", "low")
PRICE_IN, PRICE_OUT = 2.0, 10.0  # USD per MTok, Sonnet 5.5 (docs/agent/CRITIQUE.md #16)


def pmd(*args, timeout=90):
    """One pymobiledevice3 CLI call (setup, home button; actions go through the held Session)."""
    env = dict(os.environ, _ZO_DOCTOR="0")
    r = subprocess.run([PMD, *args], capture_output=True, text=True, timeout=timeout, env=env)
    if r.returncode:
        raise RuntimeError(f"pymobiledevice3 {' '.join(args)} failed: {(r.stderr or r.stdout)[-600:]}")
    return r.stdout


async def read_screen():
    """The foreground app's accessibility elements as text (exact strings: proof that does not rest on reading
    pixels). A separate DVT channel over usbmux, so it runs beside the held tunnel."""
    p = await asyncio.create_subprocess_exec(PMD, "developer", "accessibility", "list-items",
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                                             env=dict(os.environ, _ZO_DOCTOR="0"))
    out, _ = await asyncio.wait_for(p.communicate(), 60)
    try:
        items = json.loads(out)
    except ValueError:
        return "(accessibility read failed)"
    return "\n".join(i.get("caption", "") for i in items if i.get("caption"))[:8000]


def to_jpeg(png):
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGB")
    small = im.resize((W_IMG, round(im.height * W_IMG / im.width)))
    buf = io.BytesIO()
    small.save(buf, "JPEG", quality=70)
    return buf.getvalue(), small.size


def norm(x, y, img_size):
    """Model-image pixels -> the HID's 0..65535 across the screen."""
    w, h = img_size
    return max(0, min(65535, round(x / w * 65535))), max(0, min(65535, round(y / h * 65535)))


def img_block(jpg):
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(jpg).decode()}}


TOOLS = [
    {"name": "tap", "description": "Tap at (x, y) in pixels of the latest screenshot.",
     "input_schema": {"type": "object", "properties": {"x": {"type": "number"}, "y": {"type": "number"}}, "required": ["x", "y"]}},
    {"name": "drag", "description": "Finger drag from (x1,y1) to (x2,y2) in screenshot pixels. To scroll down, drag upward.",
     "input_schema": {"type": "object", "properties": {k: {"type": "number"} for k in ("x1", "y1", "x2", "y2")}, "required": ["x1", "y1", "x2", "y2"]}},
    {"name": "type_text", "description": "Type ASCII text into the focused field (focus a text field first; a newline presses Return).",
     "input_schema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"name": "key", "description": "Press a key on the virtual keyboard.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string", "enum": ["backspace", "enter", "escape", "tab", "left", "right", "up", "down"]}, "count": {"type": "integer"}}, "required": ["name"]}},
    {"name": "home", "description": "Go to the home screen.", "input_schema": {"type": "object", "properties": {}}},
    {"name": "launch_app", "description": "Open an app by bundle id (com.apple.mobilenotes, com.apple.Preferences, com.apple.mobilesafari, com.apple.MobileSMS, com.apple.reminders...). Restarts it if running.",
     "input_schema": {"type": "object", "properties": {"bundle_id": {"type": "string"}}, "required": ["bundle_id"]}},
    {"name": "read_screen", "description": "Exact text of the on-screen accessibility elements (labels, values). Use it to check text precisely.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "done", "description": "Finish: what was done and the evidence on screen (or why it failed). An independent verifier checks it.",
     "input_schema": {"type": "object", "properties": {"summary": {"type": "string"}, "success": {"type": "boolean"}}, "required": ["summary", "success"]}},
]

SYSTEM = """You operate the user's real iPhone (iOS 27) through screenshots and touch. Each action returns a fresh screenshot;
check it before the next step - a tap that was sent is not a tap that happened. Coordinates are pixels of the latest
screenshot. One action per turn, at most a few words of commentary. Prefer launch_app over hunting for icons. Before
done(), make the screen show the result and use read_screen to confirm exact text.
Never delete, send, buy, call or change settings unless the task says so."""

VERIFY = """You are an independent verifier of a phone automation run. You get the task, the agent's claim, a fresh
screenshot and the screen's accessibility text. Decide ONLY from that evidence whether the task's end state is
achieved. Default to verified=false when the evidence is missing or ambiguous. Reply with JSON only:
{"verified": true|false, "evidence": "<the exact on-screen text or detail that decides it>", "missing": "<what is not shown, if any>"}"""


def trim_images(msgs, keep=3):
    """Only the newest screenshots stay in context (older ones become a note): tokens stay flat as a run grows."""
    spots = []
    for m in msgs:
        if m["role"] != "user" or not isinstance(m["content"], list):
            continue
        for b in m["content"]:
            if b.get("type") == "image":
                spots.append((m["content"], b))
            elif b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                for c in b["content"]:
                    if c.get("type") == "image":
                        spots.append((b["content"], c))
    for arr, blk in spots[:-keep]:
        arr[arr.index(blk)] = {"type": "text", "text": "[older screenshot dropped]"}


class Meter:
    def __init__(self):
        self.tin = self.tout = 0

    def add(self, u):
        self.tin += u.input_tokens + (u.cache_read_input_tokens or 0) + (u.cache_creation_input_tokens or 0)
        self.tout += u.output_tokens

    def cost(self):
        return self.tin / 1e6 * PRICE_IN + self.tout / 1e6 * PRICE_OUT


async def verify(client, meter, task, claim, s):
    """Fresh eyes: no history, only the task, the claim and new evidence. A run passes only if this agrees."""
    jpg, _ = to_jpeg(await s.screenshot())
    ax = await read_screen()
    r = await client.messages.create(
        model=MODEL, max_tokens=400, system=VERIFY, extra_body={"output_config": {"effort": EFFORT}},
        messages=[{"role": "user", "content": [
            {"type": "text", "text": f"TASK: {task}\nAGENT CLAIM: {claim}\nACCESSIBILITY TEXT:\n{ax}"}, img_block(jpg)]}])
    meter.add(r.usage)
    txt = "".join(b.text for b in r.content if b.type == "text").strip()
    try:
        v = json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except ValueError:
        v = {"verified": False, "evidence": "", "missing": f"unparseable verifier reply: {txt[:200]}"}
    return v, jpg


async def run(task, max_steps=30, max_retries=2):
    import anthropic
    from session import Session
    client = anthropic.AsyncAnthropic()
    meter = Meter()
    run_dir = OUT / time.strftime("%Y%m%d-%H%M%S")
    run_dir.mkdir(parents=True)
    t_start = time.time()
    frame = [0]
    log = []

    async with Session() as s:
        async def observe(note):
            jpg, size = to_jpeg(await s.screenshot())
            (run_dir / f"{frame[0]:02d}.jpg").write_bytes(jpg)
            frame[0] += 1
            return [{"type": "text", "text": note}, img_block(jpg)], size

        content, img_size = await observe(f"Task: {task}\nCurrent screen:")
        msgs = [{"role": "user", "content": content}]
        retries = 0
        for step in range(1, max_steps + 1):
            trim_images(msgs)
            t0 = time.time()
            r = await client.messages.create(model=MODEL, max_tokens=1024, system=SYSTEM, tools=TOOLS, messages=msgs,
                                             extra_body={"output_config": {"effort": EFFORT}})
            meter.add(r.usage)
            msgs.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in r.content]})
            uses = [b for b in r.content if b.type == "tool_use"]
            said = " ".join(b.text for b in r.content if b.type == "text").strip()
            think = time.time() - t0
            if not uses:
                print(f"[{step}] model stopped without done(): {said}")
                break
            results = []
            for u in uses:
                a = u.input
                print(f"[{step:2d}] think {think:4.1f}s  {u.name} {json.dumps(a)}  {said[:60]}", flush=True)
                log.append({"step": step, "tool": u.name, "input": a, "think_s": round(think, 2)})
                t1 = time.time()
                try:
                    if u.name == "done":
                        if not a.get("success"):
                            print(f"\nAGENT GAVE UP: {a.get('summary')}")
                            return finish(run_dir, log, meter, t_start, task, False, a.get("summary"), None)
                        v, jpg = await verify(client, meter, task, a.get("summary"), s)
                        (run_dir / "verify.jpg").write_bytes(jpg)
                        print(f"       VERIFIER verified={v.get('verified')}  evidence: {v.get('evidence')}  missing: {v.get('missing')}", flush=True)
                        if v.get("verified"):
                            return finish(run_dir, log, meter, t_start, task, True, a.get("summary"), v)
                        retries += 1
                        if retries > max_retries:
                            return finish(run_dir, log, meter, t_start, task, False, a.get("summary"), v)
                        blocks, img_size = await observe(f"An independent verifier REJECTED your done(): {v.get('missing') or v.get('evidence')}. Fix it, then call done() again. Screen now:")
                        results.append({"type": "tool_result", "tool_use_id": u.id, "content": blocks, "is_error": True})
                        continue
                    if u.name == "read_screen":
                        results.append({"type": "tool_result", "tool_use_id": u.id, "content": await read_screen()})
                        continue
                    if u.name == "tap":
                        await s.tap(*norm(a["x"], a["y"], img_size))
                    elif u.name == "drag":
                        await s.drag(*norm(a["x1"], a["y1"], img_size), *norm(a["x2"], a["y2"], img_size))
                    elif u.name == "type_text":
                        await s.type(a["text"])
                    elif u.name == "key":
                        await s.key(a["name"], a.get("count", 1))
                    elif u.name == "home":
                        await asyncio.to_thread(pmd, "developer", "core-device", "hid", "button", "home", "--userspace")
                    elif u.name == "launch_app":
                        await s.launch(a["bundle_id"])
                    await asyncio.sleep(0.6)  # let the animation settle before looking
                    blocks, img_size = await observe("ok; screen now:")
                    results.append({"type": "tool_result", "tool_use_id": u.id, "content": blocks})
                    print(f"       act+look {time.time()-t1:4.1f}s", flush=True)
                except Exception as e:
                    results.append({"type": "tool_result", "tool_use_id": u.id, "content": f"error: {e}", "is_error": True})
                    print(f"       error: {str(e)[:200]}", flush=True)
            msgs.append({"role": "user", "content": results})
    return finish(run_dir, log, meter, t_start, task, False, "step limit", None)


def finish(run_dir, log, meter, t_start, task, ok, summary, verdict):
    rec = {"task": task, "success": ok, "summary": summary, "verdict": verdict, "steps": len(log),
           "seconds": round(time.time() - t_start, 1), "tokens_in": meter.tin, "tokens_out": meter.tout,
           "cost_usd": round(meter.cost(), 4), "log": log}
    (run_dir / "run.json").write_text(json.dumps(rec, indent=2))
    print(f"\n{'PASS' if ok else 'FAIL'} (verified by a second model: {bool(verdict and verdict.get('verified'))})  {summary}\n"
          f"steps={rec['steps']}  {rec['seconds']}s  tokens in={meter.tin} out={meter.tout}  cost={rec['cost_usd']} USD  {run_dir}")
    return rec


def main(argv):
    cmd, rest = (argv[0], argv[1:]) if argv else ("help", [])
    if cmd == "setup":
        print(pmd("mounter", "auto-mount", timeout=300))
        print("developer mode:", pmd("amfi", "developer-mode-status").strip())
    elif cmd == "read":
        print(asyncio.run(read_screen()))
    elif cmd == "run":
        rec = asyncio.run(run(" ".join(rest)))
        sys.exit(0 if rec["success"] else 1)
    else:
        print(__doc__)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    main(sys.argv[1:])
