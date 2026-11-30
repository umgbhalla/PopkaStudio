#!/usr/bin/env python3
"""agent2.py - Claude drives the USB iPhone through Poki's computer-use profile (look / do), no app on the phone.

Why Poki and not iphone.py's raw pymobiledevice3 calls (2026-11-30): Poki's native bridge (idevice, Rust) reads the
real accessibility tree WITH frames in ~1.6 s, numbers the elements, taps an element's centre, types or pastes
Unicode with the clipboard saved and put back, batches up to 20 actions in one call, refuses stale numbers, never
re-sends an action that may have landed, and keeps one tunnel + media session in a helper that lets the session go
after 1 s idle (the session blocks the camera/mic and churning it paused the music). So the model mostly reads
compact text (~1 line per element) plus a 300 px picture, and one 'do' can carry a whole known sequence.

Needs Poki's daemon running in its folder with the cua profile:
  cd ../../../iphone-agents/poki && POKI_TOOL_PROFILE=cua npm start
Then:
  agent2.py "open Notes and add a note saying hi"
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

SYSTEM = """You operate the user's real iPhone (iOS 27) through two tools. look reads the screen: the app in front,
numbered elements (role "label = value" [x,y,w,h] in points) and a small screenshot. do runs actions in order and then
reads the screen once. Use element numbers from the LATEST read only. Put every step you already know into ONE do call
(e.g. launch, tap, type, key) instead of one call per step. Prefer {launch: "bundle id"} over hunting for icons
(Notes com.apple.mobilenotes, Settings com.apple.Preferences, Safari com.apple.mobilesafari, Messages
com.apple.MobileSMS, Reminders com.apple.reminders, Calendar com.apple.mobilecal, Music com.apple.Music).
'sent' is not 'happened': judge each result from the elements that came back. When the task is done, make the
screen show the result and call done with the exact element text that proves it.
Never delete, send, buy, call or change settings unless the task says so."""

VERIFY = """You are an independent verifier of a phone automation run. You get the task, the agent's claim and a
FRESH read of the phone (elements + screenshot) taken after the agent stopped. Decide ONLY from that evidence whether
the task's end state is achieved. Default to verified=false when evidence is missing or ambiguous. Reply JSON only:
{"verified": true|false, "evidence": "<exact element text that decides it>", "missing": "<what is not shown>"}"""

DONE = {"name": "done", "description": "Finish. An independent verifier re-reads the phone and checks your claim.",
        "input_schema": {"type": "object", "properties": {"summary": {"type": "string"}, "evidence": {"type": "string"},
                                                          "success": {"type": "boolean"}}, "required": ["summary", "success"]}}


def to_blocks(result):
    """MCP tool result -> Anthropic tool_result content (text + image)."""
    out = []
    for c in result.content:
        if c.type == "text":
            out.append({"type": "text", "text": c.text})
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
    run_dir = OUT / ("poki-" + time.strftime("%Y%m%d-%H%M%S"))
    run_dir.mkdir(parents=True)
    t0 = time.time()
    log = []
    params = StdioServerParameters(command="node", args=[str(POKI / "src/stdio.mjs")],
                                   env={**os.environ, "POKI_MCP_SESSION": "agent2"})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        listed = (await mcp.list_tools()).tools
        schema = lambda t: getattr(t, "input_schema", None) or getattr(t, "inputSchema", None)
        tools = [{"name": t.name, "description": t.description, "input_schema": schema(t)}
                 for t in listed if t.name in ("look", "do")] + [DONE]
        if len(tools) < 3:
            raise SystemExit(f"Poki is not in the cua profile (tools: {[t.name for t in listed]}); start it with POKI_TOOL_PROFILE=cua")
        tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}  # system + tools are a stable cached prefix

        async def call(name, args):
            t = time.time()
            res = await mcp.call_tool(name, args)
            return to_blocks(res), time.time() - t

        first, secs = await call("look", {})
        print(f"[ 0] look {secs:.1f}s")
        msgs = [{"role": "user", "content": [{"type": "text", "text": f"Task: {task}\nCurrent screen:"}, *first]}]
        retries = 0
        for turn in range(1, max_turns + 1):
            trim_images(msgs)
            t = time.time()
            resp = await client.messages.create(
                model=MODEL, max_tokens=1500, tools=tools, messages=msgs,
                system=[{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}],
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
                    fresh, _ = await call("look", {})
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
