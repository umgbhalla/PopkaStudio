# agent/iphone — Claude drives a USB iPhone, no app on the phone

Tested 2026-11-30 on an iPhone 16 Pro (iPhone17,1), iOS 27.2, over USB from this Mac. The phone needs Developer Mode,
trust with this Mac once, and the developer disk image. Keys and the passcode come from the repo's gitignored .env
(planner: claude-sonnet-5-5, effort low). What changed on 2026-11-30 and what it measured: FABLE-UPGRADE.md; the
benchmark's table per iteration: BENCH.md.

## How it works

    task ─► router ── a saved flow? ──► replay its program: no model
              │ no
              ▼
            planner (Claude)  reads the screen as BLOCKS, writes ONE program for the whole task
              │   run(program)
              ▼
            skills.js (the prelude in front of every program, inside Poki's run_code sandbox)
              1. blocks   selector -> the block: {role, label, value, region, near, nth, menu}; never x,y
              2. verbs    tap fill type key waitFor scrollTo ...: auto-wait, fast path, one-line receipt each
              3. skills   safari.* notes.* photos.* voiceMemos.* settings.* reminders.* clipboard.* sheet.* menu.*
              ▼
            Poki daemon (separate AGPL process, patched: patches/poki.patch) ─► iPhone over USB (CoreDevice)
              ◄── step log + return value, or the error WITH the screen rows it died on
            verify: the proof text the planner names is on a fresh read (no model); a model only without proof
            flow:   a run that needed one program saves it; the same task replays it with no model

## Run it

    ./pokid.sh                                  # Poki's daemon with the env this needs (see the file)
    .venv/bin/python phone.py "make a note titled Hi saying hello from the watch"
    .venv/bin/python phone.py --fresh "..."     # ignore a saved flow
    .venv/bin/python bench.py                   # the eight benchmark tasks -> BENCH.md
    node test_skills.mjs                        # the selector engine and the guards against a fake phone (no device)
    .venv/bin/python pk.py rows                 # the screen as the planner sees it
    .venv/bin/python pk.py js prog.js           # a program with the prelude, no model (how skills are developed)

## Files

- `phone.py`: router, planner loop, proof check, flows, host-side unlock and keep-awake (the lock is read through Poki, never `devicectl`).
- `prompt.py`: the planner's briefing: blocks, verbs, skills, worked programs, recovery playbook, rules.
- `skills.js`: the prelude (selectors, verbs, app skills, the notification guard).
- `bench.py`, `bench_host.js`: the benchmark and its own no-model checks and cleanup. `BENCH.md`: results.
- `test_skills.mjs`: 18 offline tests of selectors and guards on a fake phone.
- `pk.py`: shell probe. `pokid.sh`: daemon start. `patches/poki.patch`: our changes to Poki (apply in its clone,
  `./bin/build-native`, restart).
- `flows/`: saved programs. `runs/` (gitignored): every run's record with its log, tokens and cost.
- Old stages, kept for the record: `iphone.py` (v1, pymobiledevice3 + screenshots), `session.py`, `agent2.py`,
  `agent3.py` (Poki run_code with raw tools).

## Poki

Poki is a git submodule at `agent/iphone/poki`: our fork https://github.com/umgbhalla/poki, branch `popka` (upstream
JosssphZhou/poki plus our patches: one held virtual keyboard per input session, fast paths, env-tunable limits).

    git submodule update --init agent/iphone/poki
    cd agent/iphone/poki && npm ci
    rev=$(sed -n 's/^revision=//p' bin/setup); git init -q .deps/idevice && git -C .deps/idevice fetch -q --depth 1 https://github.com/jkcoxson/idevice.git $rev && git -C .deps/idevice checkout -q FETCH_HEAD
    (cd .deps/idevice && cargo build --locked --release -p idevice-tools --bin idevice-tools --bin idevice_id)
    ./bin/build-native && cd .. && ./pokid.sh

To change Poki: commit in `agent/iphone/poki` on `popka`, push to the fork, then commit the new submodule pointer here.

## Safety rules the code holds (not only the prompt)

- The passcode is typed by the host from .env, each digit only on a keypad read just before it; no model sees it.
- A program may only type into an app it opened; if a notification pulls another app in front, the prelude leaves
  it, returns to the app it was in and repeats the tap.
- The benchmark deletes only items named `Bench …` / `Probe …`.
