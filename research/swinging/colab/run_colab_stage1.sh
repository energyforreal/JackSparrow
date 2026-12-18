#!/usr/bin/env bash
# Run from WSL: bash "/mnt/d/ATTRAL/Projects/Trading Agent 2/research/swinging/colab/run_colab_stage1.sh"
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
command -v colab >/dev/null 2>&1 || {
  echo "Install: uv tool install google-colab-cli  (or pipx install google-colab-cli)" >&2
  exit 127
}
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
DATA_ZIP="$ROOT/jacksparrow_colab_data.zip"
SRC_ZIP="$ROOT/jacksparrow_src.zip"
RUNNER="$ROOT/research/swinging/colab/colab_remote_stage1.py"

cd "$ROOT"
if [[ ! -f "$DATA_ZIP" ]]; then
  powershell.exe -NoProfile -File "$(wslpath -w "$SCRIPT_DIR/pack_colab_data.ps1")"
fi
powershell.exe -NoProfile -File "$(wslpath -w "$SCRIPT_DIR/pack_colab_src.ps1")"

echo "[colab] Using session $SESSION"
if ! colab upload -s "$SESSION" "$DATA_ZIP" /content/jacksparrow_colab_data.zip; then
  echo "[colab] upload failed — run: colab stop -s $SESSION && bash \"$0\"" >&2
  exit 1
fi
colab upload -s "$SESSION" "$SRC_ZIP" /content/jacksparrow_src.zip
TIMEOUT_SEC="${COLAB_EXEC_TIMEOUT:-86400}"
colab exec -s "$SESSION" -f "$RUNNER" --timeout "$TIMEOUT_SEC"
colab download -s "$SESSION" /content/v2_stage_breakout.zip "$ROOT/v2_stage_breakout_from_colab.zip"
echo "Done. Session $SESSION still running — colab stop -s $SESSION when finished."