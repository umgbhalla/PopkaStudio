#!/usr/bin/env python3
"""phone.py - the iPhone agent, as designed in docs/agent/IPHONE-CONTROL-DESIGN.md.

  router  -> a saved flow for this task?  replay it: no model, no tokens
  planner -> else read once, write ONE program (Poki run_code), repeat only when a program stops
  verify  -> the proof text the program returned must be on a fresh read (no model); a model only without proof
  flows   -> a verified run's programs are saved; the next identical task replays them

The phone is driven by Poki's daemon (unmodified, USB, no app on the phone): start it in its folder with npm start.
  phone.py "open Notes and write a note saying hi"        # plan or replay
  phone.py --fresh "..."                                   # ignore a saved flow
  phone.py flows                                           # list saved flows
"""
import asyncio, hashlib, json, os, re, sys, time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
POKI = Path(os.environ.get("POKI_DIR", "/Users/zeus/hub/iphone-agents/poki"))
RUNS, FLOWS = HERE / "runs", HERE / "flows"
ENV = HERE.parent.parent / ".env"
for line in ENV.read_text().splitlines() if ENV.exists() else []:
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1)
        if not os.environ.get(k.strip()):  # (the shell may export an empty one)
            os.environ[k.strip()] = v.strip()
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5")
EFFORT = os.environ.get("ANTHROPIC_EFFORT", "low")
PRICE = {"in": 2.0, "cache_read": 0.10, "cache_write": 2.50, "out": 10.0}  # USD / MTok, Sonnet 5.5
SHEET_TOOLS = ["launch_app", "tap_text", "tap", "fill", "type_text", "press_key", "wait_for", "scroll_to", "scroll",
               "swipe", "go_back", "list_elements", "handle_alert", "press_button", "long_press", "wait"]


# ---------------------------------------------------------------- the phone (Poki over MCP) ---------------------------

def api_sheet():
    """tools.<name>({args}) per tool, from Poki's own catalog: exact names (the model guessed {app} and x2/y2 before)."""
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
                ty = "|".join(x for x in e if len(x) > 1) + ("|<a letter or digit>" if any(len(x) == 1 for x in e) else "")
            args.append(f"{k}{'' if k in req else '?'}: {ty}")
        rows.append(f"tools.{n}({{{', '.join(args)}}})")
    return "\n".join(rows)


def row(e):
    """One element as the model reads it: label and value apart, so a label pastes straight into tap_text."""
    f = e.get("frame") or {}
    val = e.get("value")
    flags = (" sel" if e.get("selected") else "") + (" focus" if e.get("focused") else "") + ("" if e.get("enabled", True) else " off")
    return (f'{e.get("ref")} {e.get("role")} "{str(e.get("label") or "")[:100]}"'
            + (f' val="{str(val)[:60]}"' if val not in (None, "") else "")
            + f' [{round(f.get("x", 0))},{round(f.get("y", 0))},{round(f.get("width", 0))},{round(f.get("height", 0))}]{flags}')


def key(e):
    return (e.get("role"), str(e.get("label") or ""), str(e.get("value") or ""))


class Phone:
    """The phone API the planner sees: observe (full or diff), run a program, receipts as one line per call."""

    def __init__(self, mcp):
        self.mcp = mcp
        self.last = None  # {"app":..., "keys": set} of the previous read, for diffs

    async def call(self, name, args):
        res = await self.mcp.call_tool(name, args)
        texts = [c.text for c in res.content if c.type == "text"]
        return "\n".join(texts), bool(getattr(res, "isError", False))

    async def read(self):
        text, err = await self.call("list_elements", {})
        try:
            d = json.loads(text)
        except ValueError:
            return {"app": None, "elements": [], "error": text[:300]}
        els = [e for e in d.get("elements", []) if e.get("role") != "Application" and (e.get("label") or e.get("value"))]
        return {"app": (d.get("foreground") or {}).get("name"), "bundle": (d.get("foreground") or {}).get("bundle_id"),
                "size": (d.get("width"), d.get("height")), "elements": els}

    async def observe(self, full=False):
        """Full list on the first read or an app change; otherwise only what changed (+ new, - gone)."""
        r = await self.read()
        keys = {key(e) for e in r["elements"]}
        rows = [row(e) for e in r["elements"]]
        if full or not self.last or self.last["app"] != r["app"]:
            omitted = max(0, len(rows) - 120)
            out = [f"app: {r['app']}  screen {r['size'][0]}x{r['size'][1]} pt  ({len(rows)} elements)"] + rows[:120]
            if omitted:
                out.append(f"... {omitted} more (observe full=true shows all)")
        else:
            new = [row(e) for e in r["elements"] if key(e) not in self.last["keys"]]
            gone = [f'- {k[0]} "{k[1]}"' for k in self.last["keys"] - keys]
            out = [f"app: {r['app']}  (diff since last read)"] + [f"+ {x}" for x in new] + gone[:40]
            if not new and not gone:
                out.append("no change")
            out.append("(refs: " + " ".join(f'{e.get("ref")}="{str(e.get("label"))[:20]}"' for e in r["elements"][:60]) + ")")
        self.last = {"app": r["app"], "keys": keys}
        return "\n".join(out), r

    async def run(self, code, input=None):
        text, err = await self.call("run_code", {"code": code, **({"input": input} if input is not None else {})})
        return receipt(text), text, err


def receipt(text):
    """run_code JSON -> one line per call + what the program returned (the raw JSON cost ~140k tokens a run)."""
    try:
        d = json.loads(text)
    except ValueError:
        return text[:2000]
    rows = []
    for c in d.get("calls", []):
        rec = str(c.get("receipt") or c.get("error") or "")
        try:
            r = json.loads(rec)
            rec = ", ".join(f"{k}={r[k]}" for k in ("sent", "outcome", "screen_change", "matched", "text_verified", "error") if k in r) or rec[:80]
        except ValueError:
            rec = rec[:160]
        rows.append(f"call {c.get('call')}: {c.get('tool')} {c.get('elapsed_ms')}ms {'ERROR' if c.get('isError') else 'ok'} {rec}")
    for k in ("stop_reason", "next", "script_error"):
        if d.get(k):
            rows.append(f"{k}: {d[k]}")
    if "result" in d:
        rows.append("returned: " + json.dumps(d["result"])[:2000])
    if d.get("logs"):
        rows.append("logs: " + " | ".join(map(str, d["logs"]))[:1000])
    return "\n".join(rows)


def ok_run(raw):
    try:
        d = json.loads(raw)
    except ValueError:
        return False
    return not (d.get("stop_reason") or d.get("script_error"))


# ---------------------------------------------------------------- flows ------------------------------------------------

def norm(task):
    return re.sub(r"\s+", " ", task.strip().lower())


def flow_path(task):
    return FLOWS / (hashlib.sha1(norm(task).encode()).hexdigest()[:12] + ".json")


def stable_proof(proof):
    """A flow's proof must survive the clock: drop list-row parts with times or dates ('modified 19:27', 'Today')."""
    parts = [p.strip() for p in str(proof or "").split(",")]
    keep = [p for p in parts if p and not re.search(r"\d{1,2}:\d{2}|modified|today|yesterday|ago", p, re.I)]
    return (keep[0] if keep else str(proof or "")).strip()


def save_flow(task, programs, proof, app, meta):
    FLOWS.mkdir(exist_ok=True)
    flow = {"task": task, "app": app, "programs": programs, "proof": stable_proof(proof), "risk": meta.get("risk", "navigation"),
            "verified_on": {"date": time.strftime("%Y-%m-%d %H:%M"), "model": MODEL}, "replays": 0}
    flow_path(task).write_text(json.dumps(flow, indent=2))
    return flow_path(task)


# ---------------------------------------------------------------- the planner ------------------------------------------

SYSTEM = """You operate the user's real iPhone (iOS 27) as a programmer, not a clicker.
Tools: observe (the screen as rows: ref Role "label" val="value" [x,y,w,h]; after the first read only a diff),
run (ONE JavaScript program, an async arrow function, executed on the phone host), screenshot (only when the rows
cannot tell you something visual), done.
Method: read the rows, plan the whole task, write ONE program that does all of it and checks itself: after each step
await tools.wait_for({text}) for what must appear (throw if it does not), and at the end return
{proof: "<exact on-screen text that proves the task is done>"}. Target elements by their exact label text
(tap_text / fill field), never by refs inside programs (refs die after any input). tap_text({text, verify: false})
is faster when a wait_for follows. Numbers are numbers. There are no timers: await tools.wait({seconds}).
The proof must be stable text (no clock times or counts that change).
If a program stops, read its receipt, observe, and write a corrected program. Then call done with the proof.
A hardware keyboard stays attached for the run, so keyboard shortcuts are the fastest actions:
press_key({key: 'n', modifiers: ['command']}) makes a new item in Notes/Reminders/Mail, 'f'+command searches,
'escape' closes or goes back; text goes in with type_text (pasted, verified). Prefer them over tap chains.
Never delete, send, buy, call or change settings unless the task says so. Never type a passcode.
App ids: Notes com.apple.mobilenotes, Settings com.apple.Preferences, Safari com.apple.mobilesafari, Messages
com.apple.MobileSMS, Reminders com.apple.reminders, Calendar com.apple.mobilecal, Music com.apple.Music.
The program's tools (exact argument names; anything else is rejected):
{API}"""

TOOLS = [
    {"name": "observe", "description": "Read the screen: rows, or a diff since the last read. full=true for every row.",
     "input_schema": {"type": "object", "properties": {"full": {"type": "boolean"}}}},
    {"name": "run", "description": "Run ONE program: code is an async arrow function using await tools.<name>({...}); input is optional JSON it reads as input. Returns one line per device call and the program's return value.",
     "input_schema": {"type": "object", "properties": {"code": {"type": "string"}, "input": {}}, "required": ["code"]}},
    {"name": "screenshot", "description": "A small picture of the screen, only when rows cannot answer a visual question.",
     "input_schema": {"type": "object", "properties": {}}},
    {"name": "done", "description": "Finish with the exact stable on-screen proof text (it is checked on a fresh read) and replay: ONE clean program that does the whole task again from any screen (launch the app with fresh:true first, then the steps that worked, with waits) and returns {proof}. It is saved and replayed with no model next time.",
     "input_schema": {"type": "object", "properties": {"proof": {"type": "string"}, "summary": {"type": "string"}, "replay": {"type": "string"},
                                                       "success": {"type": "boolean"}, "risk": {"type": "string", "enum": ["read_only", "navigation", "side_effect"]}},
                      "required": ["proof", "summary", "success"]}},
]


class Meter:
    def __init__(self):
        self.t = {"in": 0, "cache_read": 0, "cache_write": 0, "out": 0}
        self.calls = 0

    def add(self, u):
        self.calls += 1
        self.t["in"] += u.input_tokens
        self.t["cache_read"] += u.cache_read_input_tokens or 0
        self.t["cache_write"] += u.cache_creation_input_tokens or 0
        self.t["out"] += u.output_tokens

    def cost(self):
        return sum(self.t[k] * PRICE[k] for k in self.t) / 1e6


def mark_newest(msgs):
    """One cache breakpoint on the newest block, moved each turn; old turns are never edited (an edit voids the cache)."""
    for m in msgs:
        if isinstance(m["content"], list):
            for b in m["content"]:
                b.pop("cache_control", None)
                if b.get("type") == "tool_result" and isinstance(b.get("content"), list):
                    for c in b["content"]:
                        c.pop("cache_control", None)
    last = msgs[-1]["content"]
    if isinstance(last, list) and last:
        last[-1]["cache_control"] = {"type": "ephemeral"}


async def proof_on_screen(phone, proof, timeout=8):
    """No-model check: the proof text must be on a fresh read (wait_for, then a substring check on the rows)."""
    if not proof:
        return False
    text, err = await phone.call("wait_for", {"text": proof, "timeout_seconds": timeout})
    if not err:
        return True
    r = await phone.read()
    blob = " ".join(f'{e.get("label")} {e.get("value") or ""}' for e in r["elements"])
    return proof in blob


async def plan(phone, task, log, meter, hint=None):
    import anthropic
    client = anthropic.AsyncAnthropic()
    system = [{"type": "text", "text": SYSTEM.replace("{API}", api_sheet()), "cache_control": {"type": "ephemeral"}}]
    first, _ = await phone.observe(full=True)
    msgs = [{"role": "user", "content": [{"type": "text", "text": f"Task: {task}\n" + (f"Note: {hint}\n" if hint else "") + "Screen:\n" + first}]}]
    programs = []
    for turn in range(1, 13):
        mark_newest(msgs)
        t = time.time()
        r = await client.messages.create(model=MODEL, max_tokens=2000, system=system, tools=TOOLS, messages=msgs,
                                         extra_body={"output_config": {"effort": EFFORT}})
        meter.add(r.usage)
        think = time.time() - t
        msgs.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in r.content]})
        uses = [b for b in r.content if b.type == "tool_use"]
        if not uses:
            return None, programs
        results = []
        for u in uses:
            a = u.input
            t1 = time.time()
            if u.name == "done":
                log(f"[{turn}] think {think:.1f}s  done proof={a.get('proof')!r}")
                return a, programs
            if u.name == "observe":
                text, _ = await phone.observe(full=bool(a.get("full")))
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": text})
            elif u.name == "run":
                rec, raw, err = await phone.run(a["code"], a.get("input"))
                if ok_run(raw):
                    programs.append({"code": a["code"], "input": a.get("input")})
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": rec, **({"is_error": True} if not ok_run(raw) else {})})
            elif u.name == "screenshot":
                res = await phone.mcp.call_tool("take_screenshot", {"max_width": 300})
                img = [c for c in res.content if c.type == "image"]
                content = [{"type": "image", "source": {"type": "base64", "media_type": getattr(img[0], "mime_type", None) or getattr(img[0], "mimeType", "image/jpeg"), "data": img[0].data}}] if img else "no image"
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": content})
            first_line = results[-1]["content"] if isinstance(results[-1]["content"], str) else "(image)"
            log(f"[{turn}] think {think:.1f}s  {u.name} {json.dumps(a)[:140]}  -> {time.time()-t1:.1f}s  {first_line[:200].replace(chr(10), ' | ')}")
        msgs.append({"role": "user", "content": results})
    return None, programs


async def verify_with_model(phone, task, claim, meter):
    """Only when there is no proof text on screen: text-only, small."""
    import anthropic
    client = anthropic.AsyncAnthropic()
    rows, _ = await phone.observe(full=True)
    r = await client.messages.create(
        model=MODEL, max_tokens=200, extra_body={"output_config": {"effort": EFFORT}},
        system="Independent verifier. From the fresh screen rows only, is the task's end state achieved? Default false. JSON only: {\"verified\": bool, \"evidence\": \"...\"}",
        messages=[{"role": "user", "content": f"TASK: {task}\nCLAIM: {json.dumps(claim)}\nFRESH SCREEN:\n{rows}"}])
    meter.add(r.usage)
    txt = "".join(b.text for b in r.content if b.type == "text")
    try:
        return json.loads(txt[txt.index("{"): txt.rindex("}") + 1])
    except ValueError:
        return {"verified": False, "evidence": txt[:200]}


# ---------------------------------------------------------------- the run ----------------------------------------------

async def main(task, fresh=False):
    RUNS.mkdir(exist_ok=True)
    t0 = time.time()
    meter = Meter()
    lines = []

    def log(s):
        print(s, flush=True)
        lines.append(s)

    params = StdioServerParameters(command="node", args=[str(POKI / "src/stdio.mjs")], env={**os.environ, "POKI_MCP_SESSION": "phone"})
    async with KeepAwake(), stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        phone = Phone(mcp)
        await unlock_if_locked(phone, log)
        path = "plan"
        flow = json.loads(flow_path(task).read_text()) if flow_path(task).exists() and not fresh else None
        claim, programs, hint = None, [], None
        if flow:
            path = "replay"
            log(f"[replay] saved flow: {len(flow['programs'])} program(s), proof {flow['proof']!r}")
            okay = True
            for p in flow["programs"]:
                rec, raw, err = await phone.run(p["code"], p.get("input"))
                log("  " + rec.replace("\n", "\n  ")[:600])
                if not ok_run(raw):
                    okay = False
                    hint = f"A saved flow for this task failed: {rec[-400:]}"
                    break
            if okay and await proof_on_screen(phone, flow["proof"]):
                flow["replays"] += 1
                flow_path(task).write_text(json.dumps(flow, indent=2))
                return finish(task, path, True, {"proof": flow["proof"], "summary": "replayed a saved flow"}, "proof on screen (no model)", meter, t0, lines)
            log("[replay] failed: the planner repairs it")
            path = "repair"
        claim, programs = await plan(phone, task, log, meter, hint)
        if not claim or not claim.get("success"):
            return finish(task, path, False, claim, "planner gave up", meter, t0, lines)
        if await proof_on_screen(phone, claim.get("proof")):
            how, ok = "proof on screen (no model)", True
        else:
            v = await verify_with_model(phone, task, claim, meter)
            how, ok = f"model verifier: {v.get('evidence')}", bool(v.get("verified"))
        replay = claim.get("replay")
        if ok and replay:
            p = save_flow(task, [{"code": replay, "input": None}], claim.get("proof"), phone.last and phone.last.get("app"), claim)
            log(f"[flow] saved {p.name}: the planner's replay program ({len(replay)} chars)")
        return finish(task, path, ok, claim, how, meter, t0, lines)


def is_locked(r):
    """Lock screen (read 2026-11-30): app name blank (' ', SpringBoard pid), only the date, the time and
    'Show Notifications'; the keypad adds 'Enter Passcode'."""
    labels = {str(e.get("label") or "") for e in r["elements"]}
    blank = not (r["app"] or "").strip()
    return "Enter Passcode" in labels or "Passcode" in " ".join(labels) or (blank and "Show Notifications" in labels)


UNLOCK = """async () => {
  await tools.press_button({button: 'home'});
  await tools.wait({seconds: 0.8});
  let keypad = false;
  try { await tools.wait_for({text: 'Enter Passcode', timeout_seconds: 1.5}); keypad = true; } catch (e) {}
  if (!keypad) {
    await tools.swipe({from_x: 201, from_y: 860, to_x: 201, to_y: 250, duration_ms: 300});
    try { await tools.wait_for({text: 'Enter Passcode', timeout_seconds: 3}); keypad = true; } catch (e) {}
  }
  if (!keypad) return {keypad: false};
  for (const d of input.code) await tools.tap_text({text: d, verify: false});
  try { await tools.wait_for({text: 'Enter Passcode', gone: true, timeout_seconds: 4}); } catch (e) {}
  return {keypad: true};
}"""


async def unlock_if_locked(phone, log):
    """The host unlocks, checks it worked, tries twice; the model never sees the passcode."""
    for attempt in (1, 2, 3):
        r = await phone.read()
        if not is_locked(r):
            if attempt > 1:
                log(f"[host] unlocked (app in front: {r['app']!r})")
            return
        code = os.environ.get("IPHONE_PASSCODE", "")
        if not code:
            raise SystemExit("the phone is locked and IPHONE_PASSCODE is not set in .env")
        if attempt == 3:
            raise SystemExit("could not unlock the phone (still on the lock screen after two tries)")
        log(f"[host] locked: unlocking (try {attempt})")
        rec, raw, err = await phone.run(UNLOCK, {"code": code})
        log("  " + rec.replace("\n", " | ")[:300])


class KeepAwake:
    """A power assertion held for the whole run, so the phone does not lock between a model's turns."""

    def __init__(self, seconds=600):
        self.seconds, self.p = seconds, None

    async def __aenter__(self):
        pmd = HERE / ".venv" / "bin" / "pymobiledevice3"
        if pmd.exists():
            self.p = await asyncio.create_subprocess_exec(str(pmd), "power-assertion", "PreventUserIdleSystemSleep", "phone.py", str(self.seconds),
                                                          stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
                                                          env={**os.environ, "_ZO_DOCTOR": "0"})
        return self

    async def __aexit__(self, *exc):
        if self.p and self.p.returncode is None:
            self.p.terminate()


def finish(task, path, ok, claim, how, meter, t0, lines):
    rec = {"task": task, "path": path, "success": ok, "claim": claim, "verified_by": how, "model_calls": meter.calls,
           "seconds": round(time.time() - t0, 1), "tokens": meter.t, "cost_usd": round(meter.cost(), 4), "log": lines}
    (RUNS / ("phone-" + time.strftime("%Y%m%d-%H%M%S") + ".json")).write_text(json.dumps(rec, indent=2))
    print(f"\n{'PASS' if ok else 'FAIL'} [{path}] verified by {how}\nmodel calls={meter.calls}  {rec['seconds']}s  "
          f"tokens={meter.t}  cost={rec['cost_usd']} USD")
    return rec


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["flows"]:
        for f in sorted(FLOWS.glob("*.json")) if FLOWS.exists() else []:
            d = json.loads(f.read_text())
            print(f"{f.name}  replays={d['replays']}  {d['task']}")
        sys.exit(0)
    fresh = "--fresh" in args
    task = " ".join(a for a in args if a != "--fresh")
    rec = asyncio.run(main(task, fresh))
    sys.exit(0 if rec["success"] else 1)
