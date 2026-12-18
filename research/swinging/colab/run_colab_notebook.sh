#!/usr/bin/env bash
# Run Stage-1 notebook on Colab via CLI: bash ".../run_colab_notebook.sh"
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
DATA_ZIP="$ROOT/jacksparrow_colab_data.zip"
SRC_ZIP="$ROOT/jacksparrow_src.zip"
NOTEBOOK="$SCRIPT_DIR/tcp_v2_stage1_breakout.ipynb"

cd "$ROOT"
if [[ ! -f "$DATA_ZIP" ]]; then
  powershell.exe -NoProfile -File "$(wslpath -w "$SCRIPT_DIR/pack_colab_data.ps1")"
fi
powershell.exe -NoProfile -File "$(wslpath -w "$SCRIPT_DIR/pack_colab_src.ps1")"

upload_remote() {
  local local_path="$1"
  local remote_path="$2"
  if colab upload -s "$SESSION" "$local_path" "$remote_path"; then
    return 0
  fi
  if [[ "${COLAB_FORCE_NEW:-0}" == "1" ]]; then
    colab stop -s "$SESSION" 2>/dev/null || true
    colab new -s "$SESSION"
    colab upload -s "$SESSION" "$local_path" "$remote_path"
    return $?
  fi
  echo "[colab] upload failed; try: colab stop -s ${SESSION} && COLAB_FORCE_NEW=1 $0" >&2
  return 1
}

echo "[colab] Using session ${SESSION} (set COLAB_FORCE_NEW=1 to stop/recreate)"
upload_remote "$DATA_ZIP" /content/jacksparrow_colab_data.zip
upload_remote "$SRC_ZIP" /content/jacksparrow_src.zip
TIMEOUT_SEC="${COLAB_EXEC_TIMEOUT:-86400}"
colab exec -s "$SESSION" -f "$NOTEBOOK" --timeout "$TIMEOUT_SEC"
colab download -s "$SESSION" /content/v2_stage_breakout.zip "$ROOT/v2_stage_breakout_from_colab.zip" || true
echo "Notebook finished (or download pending). colab stop -s ${SESSION} when done."