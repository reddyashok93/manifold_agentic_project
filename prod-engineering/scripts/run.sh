#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
CODE_DIR="$(dirname -- "$SCRIPT_DIR")"
REPO_DIR="$(dirname -- "$CODE_DIR")"
if [[ -n "${HARNESS_PYTHON:-}" ]]; then
  PYTHON="$HARNESS_PYTHON"
else
  PYTHON=""
  for candidate in "$CODE_DIR/.venv/bin/python" "$REPO_DIR/env/bin/python"; do
    if [[ -x "$candidate" ]]; then PYTHON="$candidate"; break; fi
  done
  if [[ -z "$PYTHON" ]]; then PYTHON="$(command -v python3)"; fi
fi
cd "$CODE_DIR"
export PYTHONPATH="$CODE_DIR/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" "$SCRIPT_DIR/run.py" "$@"
