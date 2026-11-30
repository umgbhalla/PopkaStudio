#!/bin/sh
# pokid.sh - (re)start Poki's daemon the way phone.py needs it. Poki is a separate AGPL process; nothing is copied.
#   POKI_INPUT_IDLE_MS / READ_HOLD: one media gate and one keyboard for a whole program (patches/poki-held-keyboard.patch)
#   POKI_MCP_APPROVAL_MODE=allow:   clipboard get/set and open_url run without a human dialog on the Mac
#   POKI_RUN_CODE_MAX_*:            a multi-app program may run 15 min and 1500 device calls (patches/poki-fast.patch)
POKI="${POKI_DIR:-$(cd "$(dirname "$0")" && pwd)/poki}"   # the submodule: umgbhalla/poki, branch popka
pkill -f "node src/daemon.mjs" 2>/dev/null
pkill -f "poki-native --local-server" 2>/dev/null
sleep 1
cd "$POKI" || exit 1
POKI_INPUT_IDLE_MS=30000 POKI_INPUT_READ_HOLD_MS=60000 POKI_MCP_APPROVAL_MODE=allow POKI_NO_UPDATE_CHECK=1 \
POKI_RUN_CODE_MAX_SECONDS=900 POKI_RUN_CODE_MAX_CALLS=1500 POKI_TRUST_VIEWPORT_MS=600000 POKI_RUN_CODE_SOFT_UNKNOWN=1 POKI_OCR_FULL_RES=1 ${POKI_EXTRA_ENV:-} \
  nohup node src/daemon.mjs > /tmp/pokid.log 2>&1 &
echo "poki daemon pid $! (log /tmp/pokid.log)"
