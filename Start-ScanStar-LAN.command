#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python || ! -x .runtime/pp/bin/python || ! -f .runtime/mac-ready ]]; then
    bash scripts/setup-mac.sh
fi
echo "手机模式允许同一子网的设备上传文件，仅在可信网络下使用。"
exec .venv/bin/python scripts/launch.py "$@"
