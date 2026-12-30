#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
export PATH="/Library/Frameworks/Python.framework/Versions/3.11/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
python3.11 -c 'import platform,sys; assert platform.machine()=="arm64" and sys.version_info >= (3,11,4)' || { echo "需要 Apple Silicon 原生 Python 3.11.4 或更新的 3.11 版本"; exit 1; }
python3.11 scripts/prepare_web.py
mkdir -p .runtime
rm -f .runtime/mac-ready
install_env() {
    python3.11 -m venv "$1"
    "$1/bin/python" -m pip install --upgrade pip
    "$1/bin/python" -m pip install -r "$2"
    "$1/bin/python" -m pip check
}
install_env .venv requirements-mac.txt
install_env .runtime/pp requirements-paddle-mac.txt
.venv/bin/python -c 'from scanstar import app; from scanstar.vision import lite; lite()'
.venv/bin/python scripts/models.py
test -s web/dist/index.html && test -s models/orientation.onnx && test -s models/paragraph.npz || {
    echo "项目文件不完整，请从发行包恢复前端和自训模型。" >&2
    exit 1
}
touch .runtime/mac-ready
