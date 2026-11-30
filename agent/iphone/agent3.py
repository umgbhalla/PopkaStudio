#!/usr/bin/env python3
"""agent3.py - Claude drives the USB iPhone by writing programs (Poki run_code / batch_commands), no app on the phone.

Why Poki and not iphone.py's raw pymobiledevice3 calls (2026-11-30): Poki's native bridge (idevice, Rust) reads the
real accessibility tree WITH frames in ~1.6 s, numbers the elements, taps an element's centre, types or pastes
Unicode with the clipboard saved and put back, batches up to 20 actions in one call, refuses stale numbers, never
re-sends an action that may have landed, and keeps one tunnel + media session in a helper that lets the session go
after 1 s idle (the session blocks the camera/mic and churning it paused the music). So the model mostly reads
compact text (~1 line per element) plus a 300 px picture, and one 'do' can carry a whole known sequence.

Program, not clicks (2026-11-30, the user): one model turn writes a whole flow with its own waits and checks;
Poki runs it in a sandbox (60 calls / 120 s) and stops at the first action whose delivery is unknown.

Needs Poki's daemon running in its folder:  cd agent/iphone/poki && npm start
Then:
  agent3.py "open Notes and add a note saying hi"
"""
import asyncio, base64, json, os, sys, time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
POKI = Path(os.environ.get("POKI_DIR", str(Path(__file__).resolve().parent / "poki")))  # the submodule (umgbhalla/poki, branch popka)
OUT = HERE / "runs"
ENV = HERE.parent.parent / ".env"
for line in ENV.read_text().splitlines() if ENV.exists() else []:
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        if not os.environ.get(k.strip()):  # (the shell may export an empty one)
            os.environ[k.strip()] = v.strip()
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
EFFORT = os.environ.get("ANTHROPIC_EFFORT", "low")
PRICE_IN, PRICE_CACHE_READ, PRICE_CACHE_WRITE, PRICE_OUT = 2.0, 0.10, 2.50, 10.0  # USD / MTok, Sonnet 5.5

SYSTEM = """You operate the user's real iPhone (iOS 27) through Poki's device tools. Work like a programmer, not a
clicker: read the screen once (list_elements), plan the whole flow, then do it in ONE run_code program that calls
await tools.<name>(args) for launch_app, tap_text, fill, press_key, wait_for, scroll_to, list_elements, go_back...
and checks its own progress (wait_for the text you expect after each step; read back with list_elements; throw if a
check fails). Return from the program the exact on-screen text that proves the result. Use batch_commands for a short
fixed sequence. Only fall back to single reads when a program stops and you need to see why.
App ids: Notes com.apple.mobilenotes, Settings com.apple.Preferences, Safari com.apple.mobilesafari, Messages
com.apple.MobileSMS, Reminders com.apple.reminders, Calendar com.apple.mobilecal, Music com.apple.Music.
Use only labels you have observed; 'sent' is not 'happened'. Inside run_code, numbers are numbers, not strings.
run_code tools (exact argument names; anything else is rejected):
{API} Finish with done and the exact proof text.
Never delete, send, buy, call or change settings unless the task says so."""

VERIFY = """You are an independent verifier of a phone automation run. You get the task, the agent's claim and a
FRESH read of the phone (elements + screenshot) taken after the agent stopped. Decide ONLY from that evidence whether
the task's end state is achieved. Default to verified=false when evidence is missing or ambiguous. Reply JSON only:
{"verified": true|false, "evidence": "<exact element text that decides it>", "missing": "<what is not shown>"}"""

WANT = ["run_code", "batch_commands", "list_elements", "take_screenshot"]  # program first; single reads to look around

DONE = {"name": "done", "description": "Finish. An independent verifier re-reads the phone and checks your claim.",
        "input_schema": {"type": "object", "properties": {"summary": {"type": "string"}, "evidence": {"type": "string"},
                                                          "success": {"type": "boolean"}}, "required": ["summary", "success"]}}


SHEET_TOOLS = ["launch_app", "tap_text", "tap", "fill", "type_text", "press_key", "wait_for", "scroll_to", "scroll", "swipe",
               "go_back", "list_elements", "handle_alert", "press_button", "long_press", "wait"]


def api_sheet():
    """'name({arg: type, opt?: type})' per tool, from Poki's catalog: run_code's tools.<name>(args) take exactly these."""
    cat = {t["name"]: t for t in json.loads((POKI / "src/data/tools.json").read_text())["tools"]}
    skip = {"device", "lease_id", "return_observation", "post_action_ocr", "language", "locale", "arguments", "environment"}
    rows = []
    for n in SHEET_TOOLS:
        s = cat[n]["inputSchema"]
        req = set(s.get("required", []))
        args = []
        for k, v in s.get("properties", {}).items():
            if k in skip:
                continue
            ty = v.get("type", "any")
            if "enum" in v:
                e = [str(x) for x in v["enum"]]
                ty = "|".join(x for x in e if len(x) > 1) + ("|<one letter or digit>" if any(len(x) == 1 for x in e) else "")
            args.append(f"{k}{'' if k in req else '?'}: {ty}")
        rows.append(f"tools.{n}({{{', '.join(args)}}})")
    return "\n".join(rows)


def compact_receipt(text):
    """run_code / batch JSON -> one line per call + the program's return value (the raw JSON was ~140k tokens a run)."""
    try:
        d = json.loads(text)
    except ValueError:
        return text
    if not isinstance(d, dict) or "calls" not in d:
        return text
    rows = []
    for c in d.get("calls", []):
        rec = str(c.get("receipt") or c.get("error") or "")
        try:
            r = json.loads(rec)
            rec = ", ".join(f"{k}={r[k]}" for k in ("sent", "outcome", "matched", "text_verified", "screen_change_verified", "error") if k in r) or rec[:80]
        except ValueError:
            rec = rec[:160]
        rows.append(f"call {c.get('call')}: {c.get('tool')} {c.get('elapsed_ms')}ms {'ERROR' if c.get('isError') else 'ok'} {rec}")
    for k in ("stop_reason", "next", "script_error", "error"):
        if d.get(k):
            rows.append(f"{k}: {d[k]}")
    if "result" in d:
        res = d["result"]
        rows.append("returned: " + (compact(json.dumps(res)) if isinstance(res, dict) and "elements" in res else json.dumps(res)[:3000]))
    if d.get("logs"):
        rows.append("logs: " + " | ".join(map(str, d["logs"]))[:1500])
    return "\n".join(rows)


def compact(text):
    """list_elements JSON -> 'ref role "label = value" [x,y,w,h]' lines (5-10x fewer tokens; the same facts)."""
    try:
        d = json.loads(text)
    except ValueError:
        return text
    if not isinstance(d, dict) or "elements" not in d:
        return text
    fg = (d.get("foreground") or {}).get("name")
    rows = [f"app: {fg}  ({d.get('width')}x{d.get('height')} pt)"]
    for e in d["elements"]:
        lab = " = ".join(str(x) for x in (e.get("label"), e.get("value")) if x not in (None, ""))
        if not lab or e.get("role") == "Application":
            continue
        f = e.get("frame") or {}
        flags = "".join(" *sel" if e.get("selected") else "" for _ in [0]) + (" *focus" if e.get("focused") else "")
        rows.append(f'{e.get("ref")} {e.get("role")} "{lab[:120]}" [{round(f.get("x",0))},{round(f.get("y",0))},{round(f.get("width",0))},{round(f.get("height",0))}]{flags}')
    return "\n".join(rows)


def looks_locked(blocks):
    """Lock screen: no app in front, or a passcode prompt (the elements say so; a short read is enough)."""
    text = " ".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    return "app: None" in text or "app:  " in text or "Passcode" in text


async def unlock(mcp):
    """Wake, swipe up, type the passcode on the keypad (digits are buttons labelled 0-9), wait for it to go."""
    code = os.environ.get("IPHONE_PASSCODE", "")
    if not code:
        raise SystemExit("phone is locked and IPHONE_PASSCODE is not set in .env")
    program = ("async () => { await tools.press_button({button: 'home'}); await tools.wait({seconds: 1});"
               " try { await tools.swipe({from_x: 201, from_y: 860, to_x: 201, to_y: 300}); } catch (e) {}"
               " await tools.wait({seconds: 1});"
               " for (const d of input.code) await tools.tap_text({text: d});"
               " await tools.wait({seconds: 1.5}); return 'ok'; }")
    await mcp.call_tool("run_code", {"code": program, "input": {"code": code}})


def to_blocks(result):
    """MCP tool result -> Anthropic tool_result content (text + image)."""
    out = []
    for c in result.content:
        if c.type == "text":
            out.append({"type": "text", "text": compact_receipt(compact(c.text))})
        elif c.type == "image":
            out.append({"type": "image", "source": {"type": "base64", "media_type": getattr(c, "mime_type", None) or getattr(c, "mimeType", "image/jpeg"), "data": c.data}})
    return out or [{"type": "text", "text": "(empty)"}]


def trim_images(msgs, keep=2):
    """Only the newest pictures stay (the element text carries the state); tokens stay flat as a run grows."""
    spots = []
    for m in msgs:
        if m["role"] != "user" or not isinstance(m["content"], list):
            continue
        for b in m["content"]:
            inner = b.get("content") if b.get("type") == "tool_result" else None
            for arr in ([m["content"]] if b.get("type") == "image" else []) + ([inner] if isinstance(inner, list) else []):
                for c in arr:
                    if c.get("type") == "image":
                        spots.append((arr, c))
    for arr, blk in spots[:-keep]:
        if blk in arr:
            arr[arr.index(blk)] = {"type": "text", "text": "[older screenshot dropped]"}


class Meter:
    def __init__(self):
        self.i = self.cr = self.cw = self.o = 0

    def add(self, u):
        self.i += u.input_tokens
        self.cr += u.cache_read_input_tokens or 0
        self.cw += u.cache_creation_input_tokens or 0
        self.o += u.output_tokens

    def cost(self):
        return (self.i * PRICE_IN + self.cr * PRICE_CACHE_READ + self.cw * PRICE_CACHE_WRITE + self.o * PRICE_OUT) / 1e6


async def run(task, max_turns=20, max_retries=2):
    import anthropic
    client = anthropic.AsyncAnthropic()
    meter = Meter()
    run_dir = OUT / ("code-" + time.strftime("%Y%m%d-%H%M%S"))
    run_dir.mkdir(parents=True)
    t0 = time.time()
    log = []
    params = StdioServerParameters(command="node", args=[str(POKI / "src/stdio.mjs")],
                                   env={**os.environ, "POKI_MCP_SESSION": "agent3"})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        listed = (await mcp.list_tools()).tools
        catalog = {t["name"]: t for t in json.loads((POKI / "src/data/tools.json").read_text())["tools"]}
        tools = [{"name": n, "description": catalog[n]["description"], "input_schema": catalog[n]["inputSchema"]}
                 for n in WANT] + [DONE]
        tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}  # system + tools are a stable cached prefix

        async def call(name, args):
            t = time.time()
            res = await mcp.call_tool(name, args)
            return to_blocks(res), time.time() - t

        first, secs = await call("list_elements", {})
        if looks_locked(first):
            print("[ 0] phone is locked: unlocking with IPHONE_PASSCODE from .env")
            await unlock(mcp)
            first, secs = await call("list_elements", {})
        print(f"[ 0] list_elements {secs:.1f}s")
        msgs = [{"role": "user", "content": [{"type": "text", "text": f"Task: {task}\nCurrent screen:"}, *first]}]
        retries = 0
        for turn in range(1, max_turns + 1):
            trim_images(msgs)
            t = time.time()
            resp = await client.messages.create(
                model=MODEL, max_tokens=1500, tools=tools, messages=msgs,
                system=[{"type": "text", "text": SYSTEM.replace("{API}", api_sheet()), "cache_control": {"type": "ephemeral"}}],
                extra_body={"output_config": {"effort": EFFORT}})
            meter.add(resp.usage)
            think = time.time() - t
            msgs.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
            uses = [b for b in resp.content if b.type == "tool_use"]
            if not uses:
                print(f"[{turn:2d}] stopped without done")
                break
            results = []
            for u in uses:
                print(f"[{turn:2d}] think {think:4.1f}s  {u.name} {json.dumps(u.input)[:220]}", flush=True)
                log.append({"turn": turn, "tool": u.name, "input": u.input, "think_s": round(think, 2)})
                if u.name == "done":
                    if not u.input.get("success"):
                        return finish(run_dir, log, meter, t0, task, False, u.input, None)
                    fresh, _ = await call("list_elements", {})
                    v = await verify(client, meter, task, u.input, fresh)
                    print(f"       VERIFIER verified={v.get('verified')}  evidence: {v.get('evidence')}  missing: {v.get('missing')}")
                    if v.get("verified"):
                        return finish(run_dir, log, meter, t0, task, True, u.input, v)
                    retries += 1
                    if retries > max_retries:
                        return finish(run_dir, log, meter, t0, task, False, u.input, v)
                    results.append({"type": "tool_result", "tool_use_id": u.id, "is_error": True, "content": [
                        {"type": "text", "text": f"Verifier rejected: {v.get('missing') or v.get('evidence')}. Fix it, then done again. Screen now:"}, *fresh]})
                    continue
                blocks, secs = await call(u.name, u.input)
                print(f"       {u.name} {secs:.1f}s  " + (blocks[0].get("text", "")[:160].replace("\n", " | ")))
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": blocks})
            msgs.append({"role": "user", "content": results})
    return finish(run_dir, log, meter, t0, task, False, {"summary": "turn limit"}, None)


async def verify(client, meter, task, claim, fresh):
    resp = await client.messages.create(
        model=MODEL, max_tokens=400, system=VERIFY, extra_body={"output_config": {"effort": EFFORT}},
        messages=[{"role": "user", "content": [{"type": "text", "text": f"TASK: {task}\nAGENT CLAIM: {json.dumps(claim)}\nFRESH READ:"}, *fresh]}])
    meter.add(resp.usage)
    txt = "".join(b.text for b in resp.content if b.type == "text")
    try:
        return json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except ValueError:
        return {"verified": False, "missing": f"unparseable verifier reply: {txt[:200]}"}


def finish(run_dir, log, meter, t0, task, ok, claim, verdict):
    rec = {"task": task, "success": ok, "claim": claim, "verdict": verdict, "calls": len(log),
           "seconds": round(time.time() - t0, 1), "tokens": {"in": meter.i, "cache_read": meter.cr, "cache_write": meter.cw, "out": meter.o},
           "cost_usd": round(meter.cost(), 4), "log": log}
    (run_dir / "run.json").write_text(json.dumps(rec, indent=2))
    print(f"\n{'PASS' if ok else 'FAIL'} (second-model verified: {bool(verdict and verdict.get('verified'))})  {claim.get('summary')}\n"
          f"calls={rec['calls']}  {rec['seconds']}s  tokens={rec['tokens']}  cost={rec['cost_usd']} USD  {run_dir}")
    return rec


if __name__ == "__main__":
    rec = asyncio.run(run(" ".join(sys.argv[1:]) or "look at the screen and say what app is open"))
    sys.exit(0 if rec["success"] else 1)
