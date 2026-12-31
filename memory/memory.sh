#!/usr/bin/env bash
set -euo pipefail
CODE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$CODE"

if [[ "${1:-}" == setup ]]; then
  if [[ ! -x .venv/bin/python ]]; then
    SOURCE_PY="$CODE/../../agentic-ai-enterprise-mastery-october/env/bin/python"
    if [[ ! -x "$SOURCE_PY" ]]; then
      SOURCE_PY="$(command -v python3)"
    fi
    "$SOURCE_PY" -m venv .venv
  fi
  if [[ -f requirements.lock ]]; then
    .venv/bin/python -m pip install -r requirements.lock
  else
    .venv/bin/python -m pip install -e '.[dev]'
  fi
  exec .venv/bin/python -m context_memory.cli configure
fi

if [[ ! -x .venv/bin/python ]]; then
  echo 'Run ./memory.sh setup first.' >&2
  exit 1
fi

export PYTHONPATH="$CODE/src${PYTHONPATH:+:$PYTHONPATH}"
exec .venv/bin/python -m context_memory.cli "$@"
