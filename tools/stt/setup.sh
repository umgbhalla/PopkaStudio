#!/bin/bash
# Speech for the Notes app: the recognizer built and its model fetched (32 MB; TinyASR, github.com/dkaraush/tinyasr).
#   tools/stt/setup.sh
set -euo pipefail
cd "$(dirname "$0")"
REV=c2e03f2
mkdir -p models
for f in en-ru-uk.tzf silero_vad.onnx; do
  [ -s "models/$f" ] && continue
  echo "fetching $f…"
  curl -fL --progress-bar "https://raw.githubusercontent.com/dkaraush/tinyasr/$REV/models/$f.gz" -o "models/$f.gz"
  gunzip -f "models/$f.gz"
done
command -v cargo >/dev/null || { echo "Rust is needed: https://rustup.rs" >&2; exit 1; }
cargo build --release
echo "ready: .venv/bin/python studio/stt.py runs it for the watch; the studio starts it by itself"
