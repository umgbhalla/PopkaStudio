# iPhone control: the design (2026-11-30)

From the control-repos research (docs/agent/research/control-repos.md, every claim cited there) and our runs on the
user's iPhone 16 Pro, iOS 27.2, over USB, no app on the phone. Goal: the watch says what to do; the phone does it, fast,
cheap and provably. The model plans and writes code; it does not click.

## The shape

    voice on the watch
      -> Cloudflare Durable Object (one per user)          "what does the user want"
        -> Router                                          a saved flow for this?  yes: replay it, no model
          -> Planner (Claude, effort low)                  no: read the screen once, write ONE program
            -> Phone API (ours, MIT, thin)                 typed calls, compact reads, diffs, receipts
              -> Device host (Mac now, small Linux box later)
                   Poki daemon, unmodified (AGPL, separate process): AX tree with frames, HID, paste
                     -> iPhone over USB (CoreDevice: Developer Mode + DDI)
            <- receipts: confirmed | unchanged | unknown | not_sent | refused
          -> Verifier                                      the program's own expects first; a model only when needed
        -> Flow store                                      a verified program becomes a flow (replay = free)
      <- spoken answer on the watch

## Layers and their contracts

1. **Device host.** Runs Poki's daemon as-is, one helper holding one tunnel (on iOS 27.2 a second RSD peer
   re-attaches the device and closes every service: never run pymobiledevice3 sessions beside it). Opens an OUTBOUND
   WebSocket to the user's Durable Object (no inbound ports). Owns: lock check, keep-awake, passcode unlock (from its
   own env, never shown to a model).
2. **Phone API (ours).** The only surface the planner sees.
   - observe(): rows 'ref Role "label" val="value" [x,y,w,h] flags', no unlabeled/decorative rows, <=120 rows with
     the count of omitted; after any action a DIFF ('+ ~ -' or 'no change; focused=...'), the full list only when
     the app changes. No image unless asked (images break the prompt cache and cost tokens).
   - run(program): Poki run_code (<=60 calls, <=120 s, no timers: tools.wait). Programs target by TEXT; refs die after
     any input or 30 s. Exact argument sheet generated from poki/src/data/tools.json.
   - receipts with one vocabulary (cua's): confirmed (the expected change was read back), unchanged, unknown (may have
     landed: never re-sent), not_sent, refused (ambiguous/occluded target).
3. **Planner.** claude-sonnet-5-5 at effort low. One read, one program per turn, the program returns its proof text.
   Prompt = system + API sheet + tools (cached) + the conversation, with a cache breakpoint on the newest block each
   turn and NO rewriting of old turns (rewrites were 92% of the $0.31 run's cost).
4. **Verifier.** First deterministic: a fresh read must contain the proof text the program returned (wait_for).
   A second model only for side-effect tasks or when there is no proof text; text-only, 200 tokens.
5. **Flows.** A verified program is saved as a flow: name, app (bundle id), risk (read_only | navigation |
   side_effect), inputs, steps with expects, verified_on {ios build, poki commit, date}. The router matches a request to
   a flow and replays it with no model; a failing step hands the receipt back to the planner, which repairs and re-saves.
   (iphone-use-flows' MIT JSON shape; libretto measured cached replay 10x faster and free.)
6. **Policy.** read_only runs freely; navigation runs freely; side_effect (send, buy, delete, call, settings) needs a
   spoken "yes" on the watch before the program's first side-effect step. The model never sees or types a passcode.

## As built on 2026-11-30 (agent/iphone/FABLE-UPGRADE.md, BENCH.md)

The Phone API (layer 2) became a prelude, `agent/iphone/skills.js`, that runs in front of every program inside Poki's
run_code: the screen as blocks, selectors resolved on the host (`{role, label, region, near, nth, menu ...}`; no
coordinates anywhere the planner can see), verbs that wait for their target, and app skills (Safari, Notes, Photos,
Voice Memos, Settings, Reminders, clipboard, sheets, menus). The planner's briefing is `prompt.py` (13 worked programs).
What changed against the contracts below:
- Poki is no longer run unmodified: `agent/iphone/patches/poki.patch` adds the AX-only read, a trusted viewport, the
  run_code caps (15 min, 1500 calls), catchable unknown deliveries, key typing, an F13 key, a Shift tap on keyboard
  attach and OCR at full resolution. It is still a separate AGPL process.
- observe() is the prelude's `rows()`: `Role "label" val="value" (region) flags`, the same words a selector matches.
  A failed program returns its step log AND the screen rows, so there is no diff read between turns.
- Receipts are the prelude's step log (one line per verb), not Poki's per-call JSON.
- The host owns three more things: the keep-awake nudge (the phone locks after 1-2 min without a touch or key, and
  reads do not count), a guard that leaves an app a notification pulled in front, and the refusal to type into an app
  the program did not open.
- A flow is saved only when ONE program did the whole task.

## Budgets (what done looks like)

| | agent3 (measured) | Target | 2026-11-30, after the upgrade (measured) |
| --- | --- | --- | --- |
| first-time task (Notes: write a note) | 5 calls, 130 s, $0.031 | <= 3 calls, <= 45 s, <= $0.03 | Settings -> Notes: 2 calls, 36-45 s, $0.007 (prompt cached) to $0.024 (cold) |
| a multi-app task (web -> clipboard -> Notes) | not attempted | - | 2 calls, 86 s, $0.025, one program |
| repeat task (a saved flow) | n/a | 0 model calls, <= 15 s, $0 | saved for six tasks; replay of the new ones not yet run on the phone |
| read of a screen | 1.6 s (Poki) | 0.5 s (ipb's batched attr-52 read, MIT; upstream to Poki) | 1.0 s (tree only, no screenshot) |
| tap | 6 s inside a program (gate re-warm) | <= 0.5 s (one gate per program) | 0.5 s; a selector action with its reads about 2 s |

## Phases (each ends with a run on the phone, committed)

1. **Phone API + caching** (agent/iphone/phone_api.py, planner.py): observe/diff/receipts, cache breakpoints, no history
   rewrites, label/value fix, proof-text verifier. Test: the Notes task 3x; cost and time logged per run.
2. **Flows** (agent/iphone/flows/): save on verified PASS, router, replay, repair. Test: run the Notes task twice; the
   second must replay with 0 model calls.
3. **Device host over the network**: the Mac's host process dials the Durable Object; the watch's Talk turns call it.
   Test: a spoken "make a note saying hi" on the watch ends with the note verified on the phone.
4. **Speed**: batched AX read and one gate per program (upstream issues to Poki); measure taps and reads.

