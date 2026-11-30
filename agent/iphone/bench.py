#!/usr/bin/env python3
"""bench.py - the iPhone agent's benchmark: eight multi-app tasks on the real phone, checked by the host, not the model.

Each task: (1) the host deletes what an earlier run of the same task left (only items named 'Bench X', bench_host.js),
(2) phone.py runs the task with the planner (claude-sonnet-5-5, effort low), (3) the host runs its own check program
(no model) that looks at the phone: the note's text, the memo's name, the reminder's row. A task passes only when the
planner said done AND the host's check holds.

  bench.py                    the eight core tasks (a-h), appended to BENCH.md as one iteration
  bench.py --all              core + the stretch tier (i-n: apps with no skill in the prelude)
  bench.py a c g              some tasks
  bench.py --label "iter 3"   name the iteration
  bench.py --replay a         run a again WITHOUT --fresh (a saved flow replays with no model)
  bench.py --check a c        only the host's checks for these tasks (no agent run)
  bench.py --budget           what the Sonnet runs have cost so far
"""
import asyncio, json, os, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import phone as P
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

HERE = Path(__file__).resolve().parent
BUDGET_USD = 20.0
SINCE = "phone-20261130-2000"  # (the upgrade's runs start here: earlier records were the old agent)

TASKS = {
    "a": {
        "task": "Go to the home screen, open Safari in a new tab, search the web for 'ESP32-S3 datasheet PSRAM size', open a result page, copy a sentence from that page, and paste it into a new note titled 'Bench A'.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          // Pasted, not retyped: the note's body is what the clipboard still holds, and it reads as a sentence.
          const clip = (await clipboard.text()).replace(/\\s+/g, ' ').trim();
          await notes.open('Bench A');
          const n = await notes.read();
          const body = n.text.split('\\n').slice(1).join(' ').replace(/\\s+/g, ' ').trim();
          const sentence = body.split(' ').length >= 6 && /[a-z]{3,} [a-z]{2,}/.test(body);
          return {pass: sentence && clip.length > 20 && body.includes(clip.slice(0, 60)), detail: (sentence ? '' : 'not a sentence: ') + (body.includes(clip.slice(0, 60)) ? 'pasted from the clipboard: ' : 'NOT the clipboard text: ') + body.slice(0, 110)};
        }""",
    },
    "b": {
        "task": "Open Voice Memos, record for 5 seconds, stop, rename the recording 'Bench B', and confirm it is in the list.",
        "setup": "async () => ({memos: await cleanup.memos()})",
        "check": """async () => {
          await app.open('Voice Memos', {fresh: true});
          const list = await voiceMemos.list();
          return {pass: list.some(n => /^Bench B/.test(n)), detail: list.filter(n => /^Bench/.test(n)).join(' | ') || 'no Bench B in the list'};
        }""",
    },
    "c": {
        "task": "Take a screenshot of the home screen, open Photos, find that screenshot, and paste it into a new note titled 'Bench C'.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench C');
          const n = await notes.read();
          return {pass: n.attachments >= 1, detail: JSON.stringify(n).slice(0, 160)};
        }""",
    },
    "d": {
        "task": "In Photos, search for 'cat' (or any pet or animal the library has), copy the first result, and paste it into a new note titled 'Bench D'.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench D');
          const n = await notes.read();
          return {pass: n.attachments >= 1, detail: JSON.stringify(n).slice(0, 160)};
        }""",
    },
    "e": {
        "task": "In Settings, read the iOS version and the storage used (do not change anything), and write both into a new note titled 'Bench E'.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench E');
          const n = await notes.read();
          return {pass: /27\\.\\d/.test(n.text) && /\\d+(\\.\\d+)? ?GB/.test(n.text), detail: n.text.replace(/\\n/g, ' / ').slice(0, 160)};
        }""",
    },
    "f": {
        "task": "In Safari, open two tabs (wikipedia.org and apple.com), read each page's title, close the second tab, and write both titles into a new note titled 'Bench F'.",
        "setup": "async () => ({notes: await cleanup.notes(), tabs: await cleanup.tabs([/^Wikipedia/, /^Apple$/])})",
        "check": """async () => {
          await notes.open('Bench F');
          const n = await notes.read();
          await app.open('Safari');
          const url = await safari.url();
          return {pass: /wikipedia/i.test(n.text) && /apple/i.test(n.text) && !/apple\\.com/.test(url), detail: n.text.replace(/\\n/g, ' / ').slice(0, 120) + ' | front tab: ' + url};
        }""",
    },
    "g": {
        "task": "In Reminders, create a reminder 'Bench G' due tomorrow at 9 am, and confirm it shows in the list.",
        "setup": "async () => ({reminders: await cleanup.reminders()})",
        "check": """async () => {
          await app.open('Reminders', {fresh: true});
          const list = await reminders.list();
          const row = list.find(r => /^Bench G,/.test(r)) || '';
          return {pass: /Tomorrow/.test(row) && /0?9:00/.test(row), detail: row};
        }""",
    },
    "h": {
        "task": "Chain five apps: read the current temperature for the first city in Weather, the iOS version in Settings, and the result of 12 times 7 in Calculator; write all three into a new note titled 'Bench H'; then create a reminder 'Bench H review' due today at 18:00.",
        "setup": "async () => ({notes: await cleanup.notes(), reminders: await cleanup.reminders()})",
        "check": """async () => {
          await notes.open('Bench H');
          const n = await notes.read();
          await app.open('Reminders', {fresh: true});
          const row = (await reminders.list()).find(r => /^Bench H review,/.test(r)) || '';
          const ok = /27\\.\\d/.test(n.text) && /\\b84\\b/.test(n.text) && /\\d+\\s*°/.test(n.text) && /18:00/.test(row);
          return {pass: ok, detail: `ios:${/27\\.\\d/.test(n.text)} 84:${/\\b84\\b/.test(n.text)} temp:${/\\d+\\s*°/.test(n.text)} | ${row}`};
        }""",
    },
    # ---- the stretch tier: apps with NO skill in the prelude (the planner has only blocks and verbs), longer chains
    "i": {
        "task": "In Calendar, create an event titled 'Bench I {token}' tomorrow from 3 pm to 4 pm, and confirm it shows in tomorrow's day.",
        "setup": "async () => ({})",
        "check": """async () => {
          await app.open('Calendar', {fresh: true});
          await tap({label: 'Search', role: 'button'});
          await type('Bench I {token}'); await sleep(2);
          const hit = (await find({label: /Bench I {token}/})).filter(b => b.role !== 'SearchField' && b.role !== 'TextField');
          const row = hit.length ? hit[0].label : '';
          return {pass: /15:00|3:00\\s*PM|3 PM/i.test(row + ' ' + (await screenText())), detail: row.slice(0, 120) || 'no such event'};
        }""",
    },
    "j": {
        "task": "In Maps, look up directions to 'Gateway of India, Mumbai' and read the travel time and distance of the first route, then write them into a new note titled 'Bench J'. Do not start navigation.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench J');
          const n = await notes.read();
          return {pass: /\\d+\\s*(min|hr|hour)/i.test(n.text) && /\\d+(\\.\\d+)?\\s*(km|mi)/i.test(n.text), detail: n.text.replace(/\\n/g, ' / ').slice(0, 120)};
        }""",
    },
    "k": {
        "task": "In Safari open news.ycombinator.com, read the titles of the top three stories, write them as a numbered list into a new note titled 'Bench K', then take a screenshot of the page and add that screenshot to the same note.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench K');
          const n = await notes.read();
          // Notes turns a typed "1. " into a real numbered list and drops the marker from the text (the first run of
          // this check counted 0 numbered lines on a correct note): count the title lines themselves.
          const lines = n.text.split('\\n').slice(1).map(l => l.replace(/^\\s*[1-3][.)]\\s+/, '').trim()).filter(l => l.length > 12 && !/\\uFFFC/.test(l));
          return {pass: lines.length >= 3 && n.attachments >= 1, detail: `${lines.length} title lines, ${n.attachments} picture(s)`};
        }""",
    },
    "l": {
        "task": "In the Clock app's World Clock, read every city listed with its current time, and write them into a new note titled 'Bench L', one city per line. Do not add or remove cities.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench L');
          const n = await notes.read();
          const lines = n.text.split('\\n').slice(1).filter(l => /\\d{1,2}[:.]\\d{2}/.test(l));
          return {pass: lines.length >= 1, detail: `${lines.length} line(s) with a time`};
        }""",
    },
    "m": {
        "task": "Collect three numbers from three apps: how many items the Photos library holds, how many notes the Notes app's main list says it has, and the length of the newest recording in Voice Memos. Write them as three lines into a new note titled 'Bench M'.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench M');
          const n = await notes.read();
          const body = n.text.split('\\n').slice(1).join(' / ');
          return {pass: /1[12][,.]?\\d{3}/.test(body) && /\\b1\\d\\d\\b/.test(body) && /(second|minute|hour|\\d:\\d\\d)/i.test(body), detail: `photos:${/1[12][,.]?\\d{3}/.test(body)} notes:${/\\b1\\d\\d\\b/.test(body)} memo:${/(second|minute|hour|\\d:\\d\\d)/i.test(body)}`};
        }""",
    },
    "n": {
        "task": "In the Translate app, translate 'good morning, how are you?' from English to Spanish, and write the Spanish text into a new note titled 'Bench N'.",
        "setup": "async () => ({notes: await cleanup.notes()})",
        "check": """async () => {
          await notes.open('Bench N');
          const n = await notes.read();
          return {pass: /buen(os)? d[ií]as?/i.test(n.text) && /c[oó]mo est[aá]s?/i.test(n.text), detail: n.text.replace(/\\n/g, ' / ').slice(0, 100)};
        }""",
    },
}
CORE = list("abcdefgh")
TOKEN = time.strftime("%H%M")  # (a fresh name per run where the benchmark cannot delete what it made: Calendar)


def spent():
    total = 0.0
    for f in sorted(P.RUNS.glob("phone-*.json")):
        if f.name >= SINCE:
            try:
                total += json.loads(f.read_text()).get("cost_usd", 0) or 0
            except ValueError:
                pass
    return total


async def host(code):
    """One host program (prelude + bench_host.js), its own short Poki session."""
    params = StdioServerParameters(command="node", args=[str(P.POKI / "src/stdio.mjs")], env={**os.environ, "POKI_MCP_SESSION": "phone"})
    async with stdio_client(params) as (r, w), ClientSession(r, w) as mcp:
        await mcp.initialize()
        ph = P.Phone(mcp)
        await P.unlock_if_locked(ph, lambda s: None)
        rec, raw, err = await ph.run(code, host=True)
        ok, result, error, steps, screen = P.parse_run(raw)
        if os.environ.get("BENCH_VERBOSE"):
            print(rec, flush=True)
        return ok, result, error


async def run_task(key, fresh=True):
    t = {k: v.replace("{token}", TOKEN) for k, v in TASKS[key].items()}
    ok, result, error = await host(t["setup"])
    print(f"[{key}] setup: {result if ok else 'FAILED ' + str(error)[:200]}", flush=True)
    rec = await P.main(t["task"], fresh=fresh)
    ok, result, error = await host(t["check"])
    check = result if ok and isinstance(result, dict) else {"pass": False, "detail": "check failed: " + str(error)[:600].replace("\n", " / ")}
    row = {"task": key, "pass": bool(rec["success"] and check.get("pass")), "agent_said": rec["success"], "host_check": bool(check.get("pass")),
           "detail": check.get("detail", ""), "path": rec["path"], "model_calls": rec["model_calls"], "programs": rec.get("programs", 0),
           "failed_programs": rec.get("failed_programs", 0), "seconds": rec["seconds"], "cost_usd": rec["cost_usd"]}
    print(f"[{key}] {'PASS' if row['pass'] else 'FAIL'}  agent={row['agent_said']} host={row['host_check']}  {row['model_calls']} calls  {row['seconds']}s  ${row['cost_usd']}  {row['detail'][:120]}", flush=True)
    return row


def write_md(label, rows):
    md = HERE / "BENCH.md"
    head = "# iPhone agent benchmark\n\nReal phone (iPhone 16 Pro, iOS 27.2, USB, no app on it). Agent: claude-sonnet-5-5, effort low. A task passes when the\nagent says done AND the host's own check program (bench.py, no model) finds the result on the phone.\n"
    text = md.read_text() if md.exists() else head
    passed = sum(r["pass"] for r in rows)
    out = [f"\n## {label} ({time.strftime('%Y-%m-%d %H:%M')}): {passed}/{len(rows)} pass, {sum(r['model_calls'] for r in rows)} model calls, "
           f"{sum(r['seconds'] for r in rows):.0f} s, ${sum(r['cost_usd'] for r in rows):.3f}\n",
           "| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for r in rows:
        out.append(f"| {r['task']} | {'PASS' if r['pass'] else 'FAIL'} | {r['path']} | {r['model_calls']} | {r['programs']} ({r['failed_programs']}) | {r['seconds']:.0f} | ${r['cost_usd']:.3f} | "
                   f"{redact(r['detail'])[:110].replace('|', '/')} |")
    md.write_text(text + "\n".join(out) + "\n")


def redact(s):
    """BENCH.md is public: keep the result's shape, not the phone's private words (place names, account names)."""
    import re
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "<email>", str(s))
    return s


async def amain(argv):
    if "--budget" in argv:
        print(f"spent ${spent():.3f} of ${BUDGET_USD:.0f}")
        return
    label = "run"
    if "--label" in argv:
        i = argv.index("--label"); label = argv[i + 1]; argv = argv[:i] + argv[i + 2:]
    if "--check" in argv:  # only the host's checks (after a checker fix: what the agent left is still on the phone)
        for k in [a for a in argv if a in TASKS]:
            t = {kk: v.replace("{token}", TOKEN) for kk, v in TASKS[k].items()}
            ok, result, error = await host(t["check"])
            print(f"[{k}] check: {result if ok else 'FAILED ' + str(error)[:500]}", flush=True)
        return
    fresh = "--replay" not in argv
    keys = [a for a in argv if a in TASKS] or (list(TASKS) if "--all" in argv else CORE)
    rows = []
    for k in keys:
        if spent() > BUDGET_USD:
            print(f"budget reached (${spent():.2f}): stopping"); break
        try:
            try:
                rows.append(await run_task(k, fresh))
            except BaseException as first:  # (anyio wraps SystemExit in a group)
                if isinstance(first, KeyboardInterrupt):
                    raise
                # Poki's reads sometimes stop answering for good (seen after Weather, and after a replug): the host
                # then cannot even tell locked from unlocked. A fresh daemon answers again, so the task gets one more go.
                print(f"[{k}] crashed once ({str(first)[:80]}): restarting Poki, one more try", flush=True)
                import subprocess
                subprocess.run([str(HERE / "pokid.sh")], capture_output=True)
                await asyncio.sleep(6)
                rows.append(await run_task(k, fresh))
        except BaseException as e:  # one task's crash must not lose the rows before it (anyio wraps SystemExit in a group)
            if isinstance(e, KeyboardInterrupt):
                raise
            print(f"[{k}] crashed: {e!r}", flush=True)
            rows.append({"task": k, "pass": False, "agent_said": False, "host_check": False, "detail": f"crashed: {e!r}"[:100], "path": "-", "model_calls": 0,
                         "programs": 0, "failed_programs": 0, "seconds": 0, "cost_usd": 0})
    if rows:
        write_md(label, rows)
        (P.RUNS / ("bench-" + time.strftime("%Y%m%d-%H%M%S") + ".json")).write_text(json.dumps({"label": label, "rows": rows}, indent=2, ensure_ascii=False))
    print(f"\n{sum(r['pass'] for r in rows)}/{len(rows)} pass   spent so far ${spent():.3f}")


if __name__ == "__main__":
    asyncio.run(amain(sys.argv[1:]))
