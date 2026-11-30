# agent/iphone — Claude drives a USB iPhone, no app on the phone

Tested 2026-11-30 on an iPhone 16 Pro (iPhone17,1), iOS 27.2 (24B119), over USB from this Mac. The phone needs
Developer Mode, trust with this Mac once, and the developer disk image ('python iphone.py setup' mounts it).
Keys come from the repo's gitignored .env (claude-sonnet-5-5, effort low).

## The layers (what each repo taught)

| Layer | What we use | From |
| --- | --- | --- |
| Transport | Apple's CoreDevice services over the USB tunnel, no root (userspace tunnel) | pymobiledevice3, idevice (Rust), poki-native |
| Eyes | the native accessibility tree WITH frames, roles, values, selected/focused, app in front: ~1.6 s, text | poki-native 'ax_tree' (remoteAXService) |
| Hands | touch/keys through universalhidservice behind one held media session; Unicode by paste, clipboard restored | pymobiledevice3 hid_service, poki-native |
| Action surface | a program, not a click: one model turn writes a whole flow (run_code) with its own waits and checks; batches for fixed steps | poki run_code / batch_commands, libretto browser_exec |
| Honesty | every action is sent / not_sent / unknown; unknown is never re-sent; stale element refs refused | poki, iphone-use |
| Memory | a task done once becomes a flow that replays with no model (next) | iphone-use flows, glassbox screen graph |
| Verification | waits inside the program + an independent second model that re-reads the phone and must agree | glassbox verification, ours |

## Measured

| Run | Calls | Time | Cost | Result |
| --- | --- | --- | --- | --- |
| iphone.py v1: pymobiledevice3 CLI per action, screenshots | 4 | 25 s | $0.035 | note made; not independently verified |
| held session (session.py): tap / screenshot | – | 0.05 s / 0.32 s | – | vs ~1.8 s / 1.9 s per CLI call |
| agent3.py: Poki run_code programs + verifier (phone was locked at start) | 14 | 199 s | $0.31 | PASS, verifier quoted "PopkaWatch v3, modified 19:00, one program, many steps" |

Music pausing: each CLI action opened and closed Apple's screen-mirroring media stream (the gate iOS puts on injected
touches). One tap kept the music playing; three quick taps paused it. The fix is one held session (session.py, Poki's
helper), which also releases the stream after 1 s idle because the stream blocks the camera and microphone.

## Files

- 'iphone.py': v1, pymobiledevice3 + screenshots + verifier ('setup', 'read', 'run "task"').
- 'session.py': one tunnel + one media stream + one virtual keyboard held for a whole run.
- 'agent2.py': Poki's look/do (cua profile; needs the daemon started with POKI_TOOL_PROFILE=cua).
- 'agent3.py': Poki run_code programs + independent verifier (the current one).

Poki: clone to /Users/zeus/hub/iphone-agents/poki, 'npm ci', fetch idevice at bin/setup's revision into
.deps/idevice, 'cargo build -p idevice-tools', './bin/build-native', then 'npm start' (AGPL: run beside, not copied in).

## Next

1. Program API sheet in the prompt (exact tool argument names: the model guessed {app} for launch_app, strings for
   numbers), compact run_code receipts (140k input tokens came mostly from verbose JSON), unlock check first.
2. Flows: save a verified program per task; replay it with no model; the model only writes a new one when it fails.
3. Put this behind the Cloudflare Worker: a small Mac or Linux box holds the phone and opens an outbound WebSocket to
   the watch's Durable Object.
