# The iPhone agent, upgraded (2026-11-30)

The user's words: "it can be extremely more ambitious ... push the system to its breaking point ... more examples in
the context ... block control / block selection instead of predicting XY ... converge all of that". One session, on the
real phone (iPhone 16 Pro, iOS 27.2, USB, no app on it), planner claude-sonnet-5-5 at effort low. Results per iteration:
BENCH.md. How to run: README.md.

## What was built

**1. Blocks, not pixels** (`skills.js`, the prelude in front of every program). The screen is read as blocks
(`Button "New note" (bottom-right)`), and a program names one with a selector that the host resolves against the
accessibility tree: a string or RegExp, or `{role, label, value, region, near, below, above, leftOf, rightOf, sameRow,
nth, last, menu, exact, selected, focused, enabled}`. Regions come from frames (thirds, corners, navbar, tabbar,
keyboard, sheet, content). No program holds an x or a y; the rows the planner reads carry none either. Two different
blocks under one selector is an error that lists the candidates with their `nth`; a miss lists the closest blocks and
the screen.

**2. Verbs that wait.** `tap fill type key longPress doubleTap waitFor waitAny exists find scroll scrollTo swipe settle
rows screenText readMatch ocrText`. Each waits for its target (no sleeps between steps), scrolls for it when it is
below the fold, acts on Poki's unverified fast path and writes one line of receipt. `tap(sel, {expect})` checks its
own effect and repeats the tap once.

**3. App skills**, each written from what the phone really showed and each checking its own result: `safari.open /
search / results / openResult / readPage / sentences / title / tabs / newTab / closeTab`, `notes.create / append /
read / open / list / exists`, `photos.openLatest / search / openResult / copy / share`, `voiceMemos.record / rename /
list`, `settings.about / storage / open / go`, `reminders.create / list`, `clipboard.*`, `device.screenshot / home /
back / openUrl`, `sheet.choose / dismiss`, `menu.longPressChoose / moreChoose`, `spotlight.open`, `alerts.handle`,
plus a shortcut table (the hardware keyboard Poki attaches makes Cmd-T, Cmd-L, Cmd-W, Cmd-Shift-3 real).

**4. The planner's briefing** (`prompt.py`): the block model, every verb and skill with its signature, 13 worked
programs (multi-app chains, exploring an app with no skill, branching, context menus, long lists), a recovery
playbook, and plain permission to do the whole task in one long program. A failed program comes back with its step
log and the rows of the screen it died on, so the repair needs no extra look.

**5. Speed** (Poki patches in `patches/poki.patch`, measured on the phone):

| | Before | After | How |
| --- | --- | --- | --- |
| read the screen | 1.5 s | 1.0 s | `list_elements {fast}`: the tree only, no screenshot |
| tap | 6-8 s verified, 0.9 s unverified | 0.5 s | `verify:false` + the viewport trusted for 10 min (each tap took a screenshot to size the screen) |
| key | 6-8 s | 0.6-0.8 s | `verify:false` |
| app launch | 4-14 s | 1.6 s | `launch_app {verify:false}` (it read the screen back twice) |
| one selector action (wait, read, tap, read) | 8-10 s | about 2 s | the prelude's own read is the check |
| a benchmark task end to end | not possible in one program (120 s / 60 calls) | 34-86 s, one program | run_code caps from env (15 min, 1500 calls) |

**6. Verification and flows stay.** The proof text is checked on a fresh read with no model; a run that needed one
program saves it as a flow and the same task replays it with no model; a flow that fails goes to the planner with its
receipt. The benchmark adds a second, independent check per task: a host program with no model.

**7. Things the phone taught the hard way** (each is now code, not advice):
- *A notification banner steals a tap.* A WhatsApp banner slid under a tap on Voice Memos' Cancel and the tap opened a
  group chat (nothing was typed; the chat was marked read). The prelude now leaves an app that came to the front
  uninvited, returns and repeats the tap, and refuses to type or press a key in an app the program did not open.
- *The phone locks after 1-2 minutes without a touch or key*; reads, launches and waits do not count, and a locked
  screen stops answering reads. An F13 key (inert everywhere) goes out every 8 idle seconds, in programs and between
  model turns. Measured: 150 s idle = lock screen; 160 s with the nudge = still in the app.
- *An app can run over the lock screen* (Calculator), so "which app is in front" does not say unlocked.
- *`devicectl` breaks Poki*: its second CoreDevice peer closes Poki's connections for minutes. Never call it beside Poki.
- *Unlock*: all six digits tapped from one read hit home-screen icons when the phone unlocked part-way (it opened an
  app). Each digit is now tapped only on a keypad seen just before it; the keypad is found in the tree, or laid out
  from OCR anchors when the tree is quiet.
- *The first key chord after the keyboard attaches lost its modifiers* (a title typed in capitals, a Command-A that
  did nothing). The bridge now taps Shift once on attach.
- *Roles flip.* The same list row reads as StaticText, Other or Button from one read to the next: rows are found by text.
- *OCR ran on a 402 px copy of a 1206 px screenshot.* At full resolution a datasheet PDF reads cleanly.
- *Tapping a Voice Memos title starts multi-select*; rename goes through More > Rename.

## Results

Core tasks a-h (BENCH.md has every row with what the host found):

| Run | Host confirmed | Model calls per task | Seconds per task | Cost |
| --- | --- | --- | --- | --- |
| iteration 1 | 5 of 8 | 2 (a: 4) | 34-68 (a: 178) | $0.10 |
| iteration 2 | 6 of 8 (four of them settled later by the fixed checker) | 2 | 34-86 | $0.06 |
| **iteration 3** | **8 of 8** | 2 (h: 4) | 41-103 (h: 110) | $0.08 |
| flow replay | e: no model, 47 s, $0; g: repaired by the planner (6 calls) | | | $0.02 |
| stretch tier i-n (Calendar, Maps, Safari+screenshot, Clock, three-app count, Translate: no skills) | 5 of 6 | 3-7 | 46-177 | $0.15 |

Every pass above is the agent saying done AND a host program with no model finding the result on the phone.
Before this session the measured task was "make a note": 4-7 model calls, 60-110 s, $0.015-0.03.
Total Sonnet spend: $0.49 of the $20 budget.

## What still fails, said plainly

- **Calendar (stretch i)**: the planner opened the new-event sheet and could not drive its date and time pickers in 12
  turns. Pickers (wheels, inline calendars) are the breaking point of text selectors; they need a skill.
- **Flows are not yet dependable**: e replayed free; g's saved program ran but missed its own final check and went to
  repair. `reminders.create` now scrolls for the new row; that change has not been re-run.
- **Poki's reads sometimes stop answering for good** (three tasks in a row after the replug). A daemon restart cures
  it and bench.py now does that once per crashed task, but phone.py itself does not, and the cause is not found.
- **My checkers were wrong four times** (six words was enough; role StaticText; typed list markers; a list left
  scrolled). Each wrong result is marked in BENCH.md and none is counted as a pass until re-checked.
- `safari.title()` failed once on news.ycombinator.com (the page menu did not open its Share row) and cost 85 s.
- Never run on the phone: `spotlight.open`, `menu.longPressChoose`, `photos.share`, `safari.back`, worked programs
  10 and 12 of the prompt, the OCR fallback for reads (no read needed it after it was written), the notification
  guard and the typing refusal (covered only by `test_skills.mjs`, 18 tests on a fake phone).
- A PDF's "copied sentence" is OCR of the page: faithful to a letter or two, and it can glue two sentences.
- `reminders.create` only knows the quick menu's dates and times. Search results are read for Google's markup.
- The Mac was unplugged from its hub from about 21:35 to 23:00; the work resumed when the phone came back.
- Done to the phone, for the user to know: a WhatsApp group chat was opened once by a stolen tap (nothing typed; it is
  marked read); Rapido was opened once by the old unlock; a Maps directions lookup to Gateway of India was made for
  task j. Left behind: about ten screenshots in Photos and several Safari tabs (wikipedia, apple, a Google search,
  Hacker News) made by the runs: I did not delete them because I cannot prove each one is mine. A 'Bench I' Calendar
  event may exist half-made. The Bench notes, memo and reminders are deleted.

## Next

1. A picker skill (date, time, wheel) and Calendar on top of it; then stretch i again.
1b. Find why Poki's reads go dead, and move the restart-and-retry from bench.py into phone.py.
2. Reads at 0.5 s: one held accessibility subscription instead of a new one per read (ipb's batched read).
3. Skills for Calendar, Maps, Clock, Files, Mail-as-draft; custom date/time in Reminders.
4. Policy from the design doc: side-effect steps wait for a spoken yes on the watch.
5. Put the host behind the Cloudflare Durable Object (the watch's Talk turn calls it).
