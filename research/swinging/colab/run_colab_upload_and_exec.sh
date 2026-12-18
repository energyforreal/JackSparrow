#!/usr/bin/env bash
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
bash "$DIR/run_colab_upload_src.sh"
# Prefer notebook via CLI (same cells as Colab UI). Override: RUN_NOTEBOOK=0 for .py runner.
if [[ "${RUN_NOTEBOOK:-1}" == "1" ]]; then
  bash "$DIR/run_colab_notebook.sh"
else
  bash "$DIR/run_colab_exec_only.sh"
fi