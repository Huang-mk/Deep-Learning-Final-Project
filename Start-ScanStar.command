#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python || ! -x .runtime/pp/bin/python || ! -f .runtime/mac-ready ]]; then
    bash scripts/setup-mac.sh
fi
exec .venv/bin/python scripts/launch.py --local "$@"
