#!/usr/bin/env bash
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
OUT="$ROOT/v2_stage_breakout_from_colab.zip"
colab download -s "$SESSION" /content/v2_stage_breakout.zip "$OUT"
echo "Saved $OUT"