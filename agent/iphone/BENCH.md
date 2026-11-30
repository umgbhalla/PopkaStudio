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
clipboard, which c and d overwrote: it needs a fresh run). `./resume.sh` does both.
Also fixed after this iteration: a read asks the tree for 6 s twice and then reads the screen from its pixels (OCR), so
an app like Weather cannot blind a program; `test_skills.mjs` runs the selector engine and the guards against a fake phone.
