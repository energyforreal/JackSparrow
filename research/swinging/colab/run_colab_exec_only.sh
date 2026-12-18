#!/usr/bin/env bash
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
RUNNER="$SCRIPT_DIR/colab_remote_stage1.py"
DATA_ZIP="$ROOT/jacksparrow_colab_data.zip"
SRC_ZIP="$ROOT/jacksparrow_src.zip"
colab sessions
powershell.exe -NoProfile -File "$(wslpath -w "$SCRIPT_DIR/pack_colab_src.ps1")"

upload_remote() {
  local local_path="$1"
  local remote_path="$2"
  if colab upload -s "$SESSION" "$local_path" "$remote_path"; then
    return 0
  fi
  echo "[colab] upload failed; recreating session ${SESSION}..." >&2
  colab stop -s "$SESSION" 2>/dev/null || true
  colab new -s "$SESSION"
  colab upload -s "$SESSION" "$local_path" "$remote_path"
}

upload_remote "$DATA_ZIP" /content/jacksparrow_colab_data.zip
upload_remote "$SRC_ZIP" /content/jacksparrow_src.zip
TIMEOUT_SEC="${COLAB_EXEC_TIMEOUT:-86400}"
colab exec -s "$SESSION" -f "$RUNNER" --timeout "$TIMEOUT_SEC"
colab download -s "$SESSION" /content/v2_stage_breakout.zip "$ROOT/v2_stage_breakout_from_colab.zip" || true