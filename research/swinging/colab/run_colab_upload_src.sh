#!/usr/bin/env bash
# Re-upload fixed jacksparrow_src.zip to an existing Colab session.
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
SRC_ZIP="$ROOT/jacksparrow_src.zip"
powershell.exe -NoProfile -File "$(wslpath -w "$SCRIPT_DIR/pack_colab_src.ps1")"
colab upload -s "$SESSION" "$SRC_ZIP" /content/jacksparrow_src.zip
echo "Re-uploaded src zip to $SESSION"