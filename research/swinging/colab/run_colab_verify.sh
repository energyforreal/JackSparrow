#!/usr/bin/env bash
set -euo pipefail
export PATH="${HOME}/.local/bin:${PATH}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SESSION="${COLAB_SESSION:-tcp-v2-stage1}"
colab exec -s "$SESSION" -f "$SCRIPT_DIR/colab_verify_unzip.py" | tee "$SCRIPT_DIR/verify_unzip.log"