#!/usr/bin/env python3
"""phone.py - the iPhone agent (docs/agent/IPHONE-CONTROL-DESIGN.md, upgraded 2026-11-30: FABLE-UPGRADE.md).

  router  -> a saved flow for this task?  replay it: no model, no tokens
  planner -> else read once, write ONE program per turn; the program is built from blocks, verbs and app skills
             (skills.js, the prelude in front of every program), never from coordinates
  verify  -> the proof text the planner names must be on a fresh read (no model); a model only without proof
  flows   -> a run that needed one program saves it; the next identical task replays it

The phone is driven by Poki's daemon (USB, no app on the phone): start it with ./pokid.sh.
  phone.py "open Notes and write a note saying hi"        # plan or replay
  phone.py --fresh "..."                                   # ignore a saved flow
  phone.py flows                                           # list saved flows
"""
import asyncio, hashlib, json, os, re, sys, time
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
POKI = Path(os.environ.get("POKI_DIR", str(Path(__file__).resolve().parent / "poki")))  # the submodule (umgbhalla/poki, branch popka)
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


# ---------------------------------------------------------------- the phone (Poki over MCP) ---------------------------

class Phone:
    """The phone API the planner sees: observe (full or diff), run a program, receipts as one line per call."""

    def __init__(self, mcp):
        self.mcp = mcp
        self.lock = asyncio.Lock()
        self.last = time.time()
        self.touched = 0.0  # when an input last reached the phone (a program, a nudge): what keeps it awake

    async def call(self, name, args):
        async with self.lock:
            res = await self.mcp.call_tool(name, args)
            self.last = time.time()
            if name in ("run_code", "press_key", "tap"):
                self.touched = time.time()
        texts = [c.text for c in res.content if c.type == "text"]
        return "\n".join(texts), bool(getattr(res, "isError", False))

    async def keep_awake(self):
        """While the model thinks (or the host waits) nothing touches the phone, and it locks after ~30 s of that.
        An F13 key every 10 idle seconds is the user being there; inside a program the prelude does the same."""
        while True:
            await asyncio.sleep(2)
            if time.time() - self.last > 10 and not self.lock.locked():
                try:
                    await self.call("press_key", {"key": "f13", "verify": False})
                except Exception:  # noqa: BLE001  (a nudge that fails is not worth a run)
                    pass

    async def read(self):
        """A raw read (Poki's fast path: accessibility only), for the host's own checks (lock screen)."""
        text, err = await self.call("list_elements", {"fast": True})
        try:
            d = json.loads(text)
        except ValueError:
            return {"app": None, "elements": [], "error": text[:300]}
        els = [e for e in d.get("elements", []) if e.get("role") != "Application" and (e.get("label") or e.get("value"))]
        return {"app": (d.get("foreground") or {}).get("name"), "elements": els}

    async def observe(self, full=False):
        """The screen as the rows a program sees (same words, same regions), so what the planner reads is what a
        selector matches."""
        rec, raw, err = await self.run("async () => rows(140)")
        ok, result, error, steps, screen = parse_run(raw)
        return (result if ok and isinstance(result, str) else f"(could not read the screen: {error})"), None

    async def run(self, code, input=None, prelude=True, seconds=600, host=False):
        """One program. With the prelude (skills.js) the program gets blocks, verbs and skills, and a failure comes
        back with the steps taken and the screen it died on, so the planner can repair it without another read."""
        src = wrap(code, host) if prelude else code
        text, err = await self.call("run_code", {"code": src, "timeout_seconds": seconds, "max_tool_calls": 1500,
                                                 **({"input": input} if input is not None else {})})
        return (receipt2(text) if prelude else receipt(text)), text, err


SKILLS = HERE / "skills.js"


def as_arrow(code):
    """The model's program as one async arrow function (it may send a bare body, fenced code, or `async()=>{}` with
    no space: read as a body, that one ran nothing and returned null - iteration 1 lost two tasks to it)."""
    c = code.strip()
    c = re.sub(r"^```[a-z]*\n|\n```$", "", c).strip().rstrip(";").strip()
    if re.match(r"^(async\b\s*)?(\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>", c) or re.match(r"^(async\s+)?function\b", c):
        return c
    return "async () => {\n" + c + "\n}"


AWAITABLE = r"(?:tap|longPress|doubleTap|fill|type|key|waitFor|waitAny|exists|find|scroll|scrollTo|swipe|settle|sleep|rows|screenText|readMatch|ocrText|(?:app|device|clipboard|alerts|sheet|menu|safari|notes|photos|voiceMemos|settings|reminders|spotlight|picker|calendar)\.\w+)"


def add_awaits(code):
    """A verb called without await races the next step (2026-12-01: Calendar run, key('cmd+n') and key('up') unawaited).
    A bare call at the start of a statement gets its await; calls inside expressions are left alone."""
    return re.sub(r"(^|[;{}]\s*|\n\s*)(?<!await )(?<![.\w])(" + AWAITABLE + r")\(", r"\1await \2(", code)


def wrap(code, host=False):
    code = add_awaits(code)
    extra = (HERE / "bench_host.js").read_text() if host else ""  # (the benchmark's own setup/checks: it may delete its items)
    return ("async () => {\n" + SKILLS.read_text() + "\n" + extra + "\nconst __main = (" + as_arrow(code) + ");\n"
            "try { const __r = await __main(); let end = ''; try { end = S.snap ? rowsOf(S.snap.at && Date.now() - S.snap.at < 3000 && !S.dirty ? S.snap : await read(true), 30) : ''; } catch (_) {}\n"
            "  return {ok: true, result: __r === undefined ? null : __r, steps: __log, screen: end, reads: S.reads, inputs: S.inputs}; }\n"
            "catch (e) { let screen = ''; try { screen = rowsOf(await read(true), 70); } catch (_) {}\n"
            "  return {ok: false, error: String((e && e.message) || e), steps: __log, screen, reads: S.reads, inputs: S.inputs}; }\n}")


def parse_run(text):
    """(ok, result, error, steps, screen) of a prelude program, whatever way it ended."""
    try:
        d = json.loads(text)
    except ValueError:
        return False, None, text[:1500], [], ""
    r = d.get("result")
    if isinstance(r, dict) and "ok" in r and "steps" in r:
        return bool(r["ok"]), r.get("result"), r.get("error"), r.get("steps") or [], r.get("screen") or ""
    why = d.get("script_error") or d.get("stop_reason") or d.get("error") or "the program did not return"
    stopped = d.get("stopped_step") or {}
    return False, None, f"{why}: {d.get('next') or ''} {json.dumps(stopped)[:300] if stopped else ''}".strip(), [], ""


def receipt2(text):
    ok, result, error, steps, screen = parse_run(text)
    out = ["steps:"] + ["  " + s for s in steps[-80:]]
    if ok:
        out.append("returned: " + json.dumps(result, ensure_ascii=False)[:6000])
        if screen:
            out.append("Screen at the end (no need to read it again):\n" + screen)
        if result is None and not steps:
            out.append("(the program made no device call and returned nothing: is it one async arrow function that awaits its steps and returns a value?)")
    else:
        out.append("FAILED: " + str(error)[:3000])
        if screen and "Screen now:" not in str(error):
            out.append("Screen now:\n" + screen)
    return "\n".join(out)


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
    r = d.get("result")
    if isinstance(r, dict) and "ok" in r and "steps" in r:
        return bool(r["ok"])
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

from prompt import SYSTEM, TOOLS  # noqa: E402  (the planner's whole briefing lives there)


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


async def proof_on_screen(phone, proof, timeout=6):
    """No-model check: the proof text must be on a fresh read (labels and values, case and spacing forgiven)."""
    if not proof:
        return False
    code = """async () => {
      const want = lc(input.proof), start = Date.now();
      for (;;) {
        const t = lc((await screenText(true)).replace(/\\n/g, ' '));
        if (t.includes(want)) return true;
        if (Date.now() - start > input.timeout * 1000) return false;
        await sleep(0.4);
      }
    }"""
    rec, raw, err = await phone.run(code, {"proof": str(proof), "timeout": timeout})
    ok, result, error, steps, screen = parse_run(raw)
    return bool(ok and result)


MAX_TURNS = int(os.environ.get("PHONE_MAX_TURNS", "12"))


async def plan(phone, task, log, meter, hint=None):
    import anthropic
    client = anthropic.AsyncAnthropic()
    system = [{"type": "text", "text": SYSTEM, "cache_control": {"type": "ephemeral"}}]
    first, _ = await phone.observe()
    msgs = [{"role": "user", "content": [{"type": "text", "text": f"Task: {task}\n" + (f"Note: {hint}\n" if hint else "") + "Screen now:\n" + first}]}]
    programs, failures = [], 0
    for turn in range(1, MAX_TURNS + 1):
        mark_newest(msgs)
        t = time.time()
        r = await client.messages.create(model=MODEL, max_tokens=6000, system=system, tools=TOOLS, messages=msgs,
                                         extra_body={"output_config": {"effort": EFFORT}})
        meter.add(r.usage)
        think = time.time() - t
        msgs.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in r.content]})
        uses = [b for b in r.content if b.type == "tool_use"]
        if not uses:
            if r.stop_reason == "max_tokens":
                msgs.append({"role": "user", "content": [{"type": "text", "text": "Your reply was cut off. Call run with a shorter program, or done."}]})
                continue
            return None, programs, failures
        results = []
        for u in uses:
            a = u.input
            t1 = time.time()
            if u.name == "done":
                log(f"[{turn}] think {think:.1f}s  done success={a.get('success')} proof={a.get('proof')!r} answer={json.dumps(a.get('answer'), ensure_ascii=False)[:300]}")
                return a, programs, failures
            if u.name == "observe":
                text, _ = await phone.observe()
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": text})
            elif u.name == "run":
                await unlock_if_locked(phone, log, quiet=True)
                rec, raw, err = await phone.run(a.get("code", ""))
                good = ok_run(raw)
                # A program that went blind may have met the lock screen (or a dead link): the host puts the phone
                # back and says so; the planner decides what to redo (a blind re-run could make a second note).
                if not good and re.search(r"could not read the screen|not connected|lock screen", rec):
                    if await device_locked(phone):
                        await unlock_if_locked(phone, log)
                        rec += "\n(host: the phone had locked itself during this program; it is unlocked again. Check the step log for what was already done before redoing anything.)"
                programs.append({"code": a.get("code", ""), "ok": good})
                failures += 0 if good else 1
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": rec, **({} if good else {"is_error": True})})
            elif u.name == "screenshot":
                res = await phone.mcp.call_tool("take_screenshot", {"max_width": 400})
                img = [c for c in res.content if c.type == "image"]
                content = [{"type": "image", "source": {"type": "base64", "media_type": getattr(img[0], "mime_type", None) or getattr(img[0], "mimeType", "image/jpeg"), "data": img[0].data}}] if img else "no image"
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": content})
            else:
                results.append({"type": "tool_result", "tool_use_id": u.id, "content": f"unknown tool {u.name}", "is_error": True})
            shown = results[-1]["content"] if isinstance(results[-1]["content"], str) else "(image)"
            log(f"[{turn}] think {think:.1f}s  {u.name}  -> {time.time()-t1:.1f}s")
            if u.name == "run":
                log("    | " + a.get("code", "").replace("\n", "\n    | "))
            log("    " + shown[:3500].replace("\n", "\n    "))
        msgs.append({"role": "user", "content": results})
    return None, programs, failures


async def verify_with_model(phone, task, claim, meter):
    """Only when there is no proof text on screen: text-only, small."""
    import anthropic
    client = anthropic.AsyncAnthropic()
    rows, _ = await phone.observe()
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
        awake = asyncio.create_task(phone.keep_awake())
        try:
            return await run_task(phone, task, fresh, meter, t0, lines, log)
        finally:
            awake.cancel()


async def run_task(phone, task, fresh, meter, t0, lines, log):
    path = "plan"
    flow = json.loads(flow_path(task).read_text()) if flow_path(task).exists() and not fresh else None
    claim, programs, hint = None, [], None
    if flow:
        path = "replay"
        log(f"[replay] saved flow: {len(flow['programs'])} program(s), proof {flow['proof']!r}")
        okay = True
        for p in flow["programs"]:
            rec, raw, err = await phone.run(p["code"], p.get("input"))
            log("  " + rec.replace("\n", "\n  ")[:1500])
            if not ok_run(raw):
                okay = False
                hint = f"A saved program for this task failed like this (repair it):\n{rec[-1500:]}\nThe saved program:\n{p['code']}"
                break
        if okay and await proof_on_screen(phone, flow["proof"]):
            flow["replays"] += 1
            flow_path(task).write_text(json.dumps(flow, indent=2))
            return finish(task, path, True, {"proof": flow["proof"], "summary": "replayed a saved flow"}, "proof on screen (no model)", meter, t0, lines)
        log("[replay] failed: the planner repairs it")
        path = "repair"
    claim, programs, failures = await plan(phone, task, log, meter, hint)
    if not claim or not claim.get("success"):
        return finish(task, path, False, claim, "planner gave up", meter, t0, lines, programs)
    if claim.get("proof") and await proof_on_screen(phone, claim.get("proof")):
        how, ok = "proof on screen (no model)", True
    else:
        v = await verify_with_model(phone, task, claim, meter)
        how, ok = f"model verifier: {v.get('evidence')}", bool(v.get("verified"))
    # A flow is the ONE program that did the whole task (a run patched together from several is not replayable).
    if ok and len(programs) == 1 and programs[0]["ok"] and claim.get("proof"):
        p = save_flow(task, [{"code": programs[0]["code"], "input": None}], claim.get("proof"), None, claim)
        log(f"[flow] saved {p.name}: the program that did it ({len(programs[0]['code'])} chars)")
    return finish(task, path, ok, claim, how, meter, t0, lines, programs)


def is_locked(r):
    """Lock screen by its look (read 2026-11-30): app name blank, only the date, the time and 'Show Notifications';
    the keypad adds 'Enter Passcode'. Only the fallback: an app may run OVER the lock screen (Calculator did)."""
    labels = {str(e.get("label") or "") for e in r["elements"]}
    blank = not (r["app"] or "").strip()
    return "Enter Passcode" in labels or "Passcode" in " ".join(labels) or (blank and "Show Notifications" in labels)


async def device_locked(phone):
    """Locked, by what Poki itself can see. NOT devicectl: each `devicectl ... lockState` call opened a second
    CoreDevice peer, which closed Poki's service connections (2026-11-30: reads stalled for minutes after each one).
    A read that does not answer is 'maybe': a locked phone goes quiet, but so does an app whose screen never holds
    still (Weather: task h was thrown away as 'cannot unlock' while the phone sat unlocked in Weather)."""
    r = await phone.read()
    if r.get("error"):
        return None
    return is_locked(r)


UNLOCK = """async () => {
  // The keypad as {digit: {x, y}}: from the accessibility tree when it answers, else from the pixels. On a phone
  // locked for a while the tree can go quiet, and OCR reads 'Enter Passcode' and 'Emergency' but not the digits, so
  // the 3x4 grid is laid between those two anchors (measured on the 16 Pro: rows at 26/42/58/73 % of the way down).
  // Each digit is tapped only on a keypad seen just before it (tapping all six from one read once hit home-screen
  // icons when the phone unlocked part-way). No step log: the digits stay off the record.
  const keypad = async () => {
    try {
      const d = await tools.list_elements({fast: true});
      const els = d.elements || [];
      if (els.some(e => /passcode/i.test(e.label || ''))) {
        const m = {};
        for (const e of els) if (/^[0-9]$/.test(e.label || '') && e.frame.y > S.H * 0.25) m[e.label] = {x: e.frame.x + e.frame.width / 2, y: e.frame.y + e.frame.height / 2};
        const del = els.find(e => e.label === 'Delete' && e.role === 'Key');
        if (Object.keys(m).length === 10) return {m, del: del ? {x: del.frame.x + del.frame.width / 2, y: del.frame.y + del.frame.height / 2} : null};
      } else if (els.length) return null;
    } catch (e) {}
    const o = await tools.list_elements({source: 'ocr'});
    const at = re => (o.elements || []).filter(e => re.test(String(e.label || ''))).map(e => ({x: e.frame.x + e.frame.width / 2, y: e.frame.y + e.frame.height / 2}))[0];
    const top = at(/enter passcode/i), em = at(/emergency/i), right = at(/^(cancel|delete)$/i);
    if (!top || !em) return null;
    const xs = [em.x, right ? (em.x + right.x) / 2 : top.x, right ? right.x : 2 * top.x - em.x], span = em.y - top.y;
    const ys = [0.264, 0.420, 0.575, 0.729].map(f => top.y + f * span);
    const m = {};
    for (let d = 1; d <= 9; d++) m[String(d)] = {x: xs[(d - 1) % 3], y: ys[Math.floor((d - 1) / 3)]};
    m['0'] = {x: xs[1], y: ys[3]};
    return {m, del: null};
  };
  let k = await keypad();
  if (!k) {
    await tools.press_button({button: 'home', verify: false}); await tools.wait({seconds: 1.2});
    k = await keypad();
    if (!k) {
      await tools.swipe({from_x: S.W / 2, from_y: S.H - 14, to_x: S.W / 2, to_y: S.H * 0.3, duration_ms: 300, verify: false}); await tools.wait({seconds: 1.5});
      k = await keypad();
      if (!k) return {keypad: false};
    }
  }
  // Digits left by an earlier, interrupted try are deleted first.
  for (let i = 0; i < 8 && k && k.del; i++) { await tools.tap({x: k.del.x, y: k.del.y, verify: false}); await tools.wait({seconds: 0.3}); k = await keypad(); }
  let n = 0;
  for (const d of input.code) {
    if (n) k = await keypad();
    if (!k) break;
    await tools.tap({x: k.m[d].x, y: k.m[d].y, verify: false}); n++;
    await tools.wait({seconds: 0.25});
  }
  await tools.wait({seconds: 1.2});
  __log.length = 0;
  return {keypad: true, taps: n};
}"""


async def unlock_if_locked(phone, log, quiet=False):
    """The host unlocks, checks it worked, tries twice; the model never sees the passcode."""
    for attempt in (1, 2, 3):
        locked = await device_locked(phone)
        if locked is False:
            if attempt > 1:
                log("[host] unlocked")
            return
        # No answer from the tree: if something touched the phone in the last minute it cannot have locked.
        if locked is None and time.time() - phone.touched < 60:
            return
        code = os.environ.get("IPHONE_PASSCODE", "")
        if not code:
            raise SystemExit("the phone is locked and IPHONE_PASSCODE is not set in .env")
        if attempt == 3:
            raise SystemExit("could not unlock the phone (still on the lock screen after two tries)")
        log(f"[host] {'locked' if locked else 'the screen does not answer'}: unlocking (try {attempt})")
        rec, raw, err = await phone.run(UNLOCK, {"code": code})
        log("  " + rec.replace("\n", " | ")[:200])
        ok, result, error, steps, screen = parse_run(raw)
        # No keypad after Home and a swipe up: the phone was not locked at all.
        if locked is None and ok and isinstance(result, dict) and result.get("keypad") is False:
            return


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


def finish(task, path, ok, claim, how, meter, t0, lines, programs=None):
    rec = {"task": task, "path": path, "success": ok, "claim": claim, "verified_by": how, "model": MODEL, "effort": EFFORT, "model_calls": meter.calls,
           "programs": len(programs or []), "failed_programs": len([p for p in programs or [] if not p["ok"]]),
           "seconds": round(time.time() - t0, 1), "tokens": meter.t, "cost_usd": round(meter.cost(), 4), "log": lines}
    (RUNS / ("phone-" + time.strftime("%Y%m%d-%H%M%S") + ".json")).write_text(json.dumps(rec, indent=2, ensure_ascii=False))
    print(f"\n{'PASS' if ok else 'FAIL'} [{path}] verified by {how}\nmodel calls={meter.calls}  programs={rec['programs']} ({rec['failed_programs']} failed)  "
          f"{rec['seconds']}s  tokens={meter.t}  cost={rec['cost_usd']} USD")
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
