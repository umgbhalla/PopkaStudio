#!/bin/sh
# resume.sh - what was left when the phone came off USB on 2026-11-30 (the Mac was unplugged from its hub at ~21:35).
# Plug the iPhone back in, unlock it once by hand, then run this. About 40 minutes and well under $1 of Sonnet.
cd "$(dirname "$0")" || exit 1
./pokid.sh && sleep 4
.venv/bin/python bench.py --check c d e f                       # iteration 2's unread rows: host checks only, no model
# (a's check compares the note with the clipboard, which c and d overwrote afterwards: iteration 3 settles a)
.venv/bin/python bench.py h --label "iteration 2b (h, with the OCR read fallback)"
.venv/bin/python bench.py --label "iteration 3 (all fixes)"     # the eight core tasks, clean
.venv/bin/python bench.py --replay e g --label "replay (saved flows: no model expected)"
.venv/bin/python bench.py i j k l m n --label "stretch tier (apps with no skill)"
.venv/bin/python bench.py --budget
