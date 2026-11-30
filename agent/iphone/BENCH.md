# iPhone agent benchmark

Real phone (iPhone 16 Pro, iOS 27.2, USB, no app on it). Agent: claude-sonnet-5-5, effort low. A task passes when the
agent says done AND the host's own check program (bench.py, no model) finds the result on the phone.

## iteration 1 (2026-11-30 20:42): 5/8 pass (6 by the first, too lenient check), 35 model calls, 453 s, $0.097

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a | FAIL (counted PASS) | plan | 4 | 3 (1) | 178 | $0.021 | every result was a PDF; the agent then TYPED a line of its own instead of pasting one from a page. The check only asked for six words; it now requires the note to hold the clipboard's text |
| b | PASS | plan | 2 | 1 (0) | 34 | $0.006 | Bench B, 20:33 (first in the list) |
| c | PASS | plan | 2 | 1 (0) | 52 | $0.006 | {"text":"Bench C\n￼\n","attachments":1} |
| d | PASS | plan | 2 | 1 (0) | 40 | $0.007 | {"text":"Bench D\n￼\n","attachments":1} |
| e | PASS | plan | 2 | 1 (0) | 36 | $0.007 | Bench E / iOS 27.2 / Storage used: 212.84 GB of 256 GB used |
| f | PASS | plan | 2 | 1 (0) | 68 | $0.007 | Bench F / 1: Wikipedia, the free encyclopedia / 2: Apple / front tab: wikipedia.org |
| g | FAIL | plan | 12 | 6 (0) | 20 | $0.023 | harness bug: a program written `async()=>{}` (no space) was read as a body, ran nothing and returned null |
| h | FAIL | plan | 9 | 5 (0) | 24 | $0.019 | the same harness bug |

Notes: one program per task for b-f (2 model calls each: the program, then done). Fixed after this iteration: the
`async()=>` wrapper, task a's check, Safari results (PDFs are recognised on the results page and skipped).

## iteration 1b (2026-11-30 20:46-21:14): g h a again after the fixes: 1/3 pass

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| g | PASS | plan | 2 | 1 (0) | 38 | $0.022 | Bench G, Incomplete, Tomorrow, 09:00 |
| h | FAIL (twice) | plan | 2 | 2 (1) | 160 | $0.02 | the second program's first read never answered: the phone had locked itself |
| a | FAIL | plan | 3 | 2 (1) | 65 | $0.030 | every result in four screens was a PDF; the agent pasted a line of the results page; the host's check then ran on a locked phone |

What this iteration found (all three were the harness, not the planner):
- The phone auto-locks after 1-2 minutes without a touch or a key. Reads, launches and waits do not count, and a locked
  screen stops answering accessibility reads. Fixed: an F13 key (inert in every app) every 8 idle seconds, from the
  prelude inside programs and from the host between them. Measured: 150 s idle without it = lock screen, 160 s with it = awake.
- `devicectl ... lockState` (tried as a lock check) opens a second CoreDevice peer and knocks out Poki's connections.
  Removed; the lock is read through Poki, and the keypad from pixels when the tree is quiet.
- Poki ran OCR on the point-sized copy of the screenshot (402 px wide): PDF text was noise. At full resolution
  (1206 px) a datasheet page reads cleanly, so PDF results are now usable.

## iteration 2 (2026-11-30 21:23-21:36): the agent finished a-g in ONE program each; host checks: 2 pass, 5 could not be read, h lost to USB

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a | agent done, host check broken | plan | 2 | 1 (0) | 86 | $0.025 | one program: search, a PDF result read by OCR, a sentence to the clipboard, pasted into the note; the agent's own proof ("Bench A" on a fresh read) held |
| b | PASS | plan | 2 | 1 (0) | 41 | $0.006 | Bench B, 21:27 |
| c | agent done, host check broken | plan | 2 | 1 (0) | 51 | $0.006 | proof on screen |
| d | agent done, host check broken | plan | 2 | 1 (0) | 47 | $0.007 | proof on screen |
| e | agent done, host check broken | plan | 2 | 1 (0) | 44 | $0.007 | proof on screen |
| f | agent done, host check broken | plan | 2 | 1 (0) | 76 | $0.007 | proof on screen |
| g | PASS | plan | 2 | 1 (0) | 34 | $0.005 | Bench G, Incomplete, Tomorrow, 09:00 |
| h | FAIL | plan | 1 | 1 (1) | 161 | $0.01 | Weather's screen never answered an accessibility read (20 s x 3), then the iPhone dropped off USB altogether |

The five "host check broken" rows are not counted as passes. The bug was the checker's (and the cleanup's): it looked
for the note's row with role StaticText, and the same row read as `Other` in this session (roles flip between reads; in
iteration 1 it read as StaticText). Fixed: rows are found by their text. The notes are still on the phone, so
`bench.py --check c d e f` settles those rows without another agent run (a's check compares the note with the
clipboard, which c and d overwrote: it needs a fresh run).
**Settled at 23:05 with the fixed checker: c, d, e and f all PASS, so iteration 2 is 6/8 host-confirmed (b-g).**
Also fixed after this iteration: a read asks the tree for 6 s twice and then reads the screen from its pixels (OCR), so
an app like Weather cannot blind a program; `test_skills.mjs` runs the selector engine and the guards against a fake phone.

## iteration 2b (2026-11-30 23:10): h alone, 0/1

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| h | FAIL | plan | 1 | 1 (0) | 30 | $0.01 | the host's own lock check: Weather did not answer one read, "no answer" was coded as "locked", and the task was thrown away as "cannot unlock" on an unlocked phone |

Fixed: an unanswered read is "maybe"; a phone touched in the last minute is awake; an unlock that finds no keypad means
it was never locked. Poki's reads had also stopped answering altogether (three tasks in a row); a daemon restart cured
it, and bench.py now restarts Poki and gives a crashed task one more try.

## iteration 3 (all fixes) (2026-11-30 23:31): 8/8 pass, 18 model calls, 549 s, $0.082

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| a | PASS | plan | 2 | 1 (0) | 103 | $0.026 | pasted from the clipboard: It consists of high-performance dual-core microprocessor (Xtensa® 32-bit LX7), a UL |
| b | PASS | plan | 2 | 1 (0) | 41 | $0.006 | Bench B, 23:19 |
| c | PASS | plan | 2 | 1 (0) | 54 | $0.006 | {"text":"Bench C\n￼\n","attachments":1} |
| d | PASS | plan | 2 | 1 (0) | 57 | $0.006 | {"text":"Bench D\n￼\n","attachments":1} |
| e | PASS | plan | 2 | 1 (0) | 56 | $0.007 | Bench E / iOS 27.2 / Storage used: 212.3 GB of 256 GB used |
| f | PASS | plan | 2 | 1 (0) | 83 | $0.007 | Bench F / 1: Wikipedia, the free encyclopedia / 2: Apple / front tab: wikipedia.org |
| g | PASS | plan | 2 | 1 (0) | 43 | $0.006 | Bench G, Incomplete, Tomorrow, 09:00 |
| h | PASS | plan | 4 | 3 (1) | 110 | $0.017 | ios:true 84:true temp:true / Bench H review, Incomplete, Today, 18:00, Overdue |

## replay (saved flows: no model expected) (2026-11-30 23:35): 2/2 pass, 6 model calls, 171 s, $0.020

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| e | PASS | replay | 0 | 0 (0) | 47 | $0.000 | Bench E / iOS 27.2 / Storage used: 212.31 GB of 256 GB used |
| g | PASS (repaired, not a free replay) | repair | 6 | 4 (0) | 124 | $0.020 | the saved program ran every step but did not see its new row within 6 s; the planner redid it. `reminders.create` now scrolls for the row (not re-run) |

## stretch tier (apps with no skill) (2026-11-30 23:48): 4/6 pass, 33 model calls, 586 s, $0.130

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| i | FAIL | plan | 12 | 8 (0) | 134 | $0.053 | no such event: the planner opened the new-event sheet but never got through its date and time pickers in 12 turns |
| j | PASS | plan | 7 | 5 (1) | 123 | $0.026 | Bench J / Gateway of India, Mumbai / Travel time: 49 min (driving) / Distance: 24 mi |
| k | FAIL by a wrong check | plan | 3 | 2 (1) | 177 | $0.015 | the note was right: Notes turns a typed `1. ` into a real list and drops the marker from the text, and the check counted markers |
| l | PASS | plan | 3 | 2 (0) | 46 | $0.009 | 4 line(s) with a time |
| m | PASS | plan | 4 | 3 (0) | 52 | $0.013 | photos:true notes:true memo:true |
| n | PASS | plan | 4 | 3 (1) | 54 | $0.013 | Bench N /  / Buenos días, ¿cómo estás? |

## stretch k again (2026-11-30 23:52): PASS after two checker fixes

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| k | PASS | plan | 3 | 2 (0) | 143 | $0.020 | 3 title lines, 1 picture (check re-run with `--check k` after the fix below) |

The first check of this run failed too, again the checker: an earlier lookup had scrolled the Notes list down to 2024
and left it there, so the new note at the top was not seen. `notes.list()` now returns to the top first.
With k counted, the stretch tier is 5 of 6; i (Calendar) is the real failure.

## Summary (2026-11-30)

| Set | Host-confirmed | Notes |
| --- | --- | --- |
| core a-h, iteration 3 | 8/8 | a-g one program and 2 model calls each (41-103 s); h 4 calls, 110 s; $0.082 for all eight |
| flow replay | e: 0 model calls, 47 s, $0 | g's flow needed a repair (6 calls) |
| stretch i-n (no skills) | 5/6 | 3-7 model calls each; Calendar event creation failed |

Sonnet spend for every run in this file: $0.49 of the $20 budget.

## effects 1 (actions report their effect) (2026-12-01 05:10): 2/2 pass, 12 model calls, 230 s, $0.064

| Task | Pass | Path | Model calls | Programs (failed) | Seconds | Cost | What the host found |
| --- | --- | --- | --- | --- | --- | --- | --- |
| j | PASS | plan | 3 | 3 (1) | 102 | $0.015 | Bench J / Travel time: 44 min / Distance: 24 mi |
| i | PASS | plan | 9 | 7 (0) | 128 | $0.049 | Bench I 0505, from 15:00 to 16:00, <email> |
