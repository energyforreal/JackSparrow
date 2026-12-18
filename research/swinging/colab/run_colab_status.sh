#!/usr/bin/env bash
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TIMEOUT_SEC="${COLAB_EXEC_TIMEOUT:-120}"
colab exec -s "$SESSION" -f "$SCRIPT_DIR/colab_remote_status.py" --timeout "$TIMEOUT_SEC"