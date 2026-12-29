#!/usr/bin/env bash
set -euo pipefail
# Thread names include the time and process id so repeated runs stay separate.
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
RUN="$(date +%s)-$$"
"$PYTHON" -m enterprise_harness.cli start --thread "happy-$RUN"
"$PYTHON" -m enterprise_harness.cli resume --thread "happy-$RUN" --actor manager
"$PYTHON" -m enterprise_harness.cli start --thread "repair-$RUN" --scenario malformed
"$PYTHON" -m enterprise_harness.cli resume --thread "repair-$RUN" --actor manager
"$PYTHON" -m enterprise_harness.cli start --thread "loop-$RUN" --scenario loop
"$PYTHON" -m enterprise_harness.cli start --thread "mismatch-$RUN" --scenario wrong_invoice
"$PYTHON" -m enterprise_harness.cli start --thread "timeout-$RUN" --scenario timeout
"$PYTHON" -m enterprise_harness.cli start --thread "unknown-$RUN" --scenario unknown_write
"$PYTHON" -m enterprise_harness.cli resume --thread "unknown-$RUN" --actor manager
"$PYTHON" -m enterprise_harness.cli reconcile --thread "unknown-$RUN" --actor manager
"$PYTHON" -m enterprise_harness.cli ledger --actor manager
