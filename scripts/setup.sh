#!/usr/bin/env bash
# Ubuntu 24.04 x86-64 / WSL. Keep all runtime components in this checkout.
set -euo pipefail
cd -- "$(dirname -- "$0")/.."
export PATH="$HOME/.local/bin:$PWD/.devnode/bin:$PATH"
if [[ "${1:-}" == "--reuse-web" ]]; then python3 scripts/prepare_web.py; fi
mkdir -p .runtime .devnode
if ! command -v uv >/dev/null; then
    python3 -m venv .runtime/installer || { echo '请先安装 python3-venv。'; exit 1; }
    .runtime/installer/bin/python -m pip install uv
    export PATH="$PWD/.runtime/installer/bin:$PATH"
fi
export UV_HTTP_TIMEOUT=120
export UV_DEFAULT_INDEX="${UV_DEFAULT_INDEX:-https://pypi.org/simple}"
for spec in ".venv:requirements.txt" ".runtime/pp:requirements-paddle.txt"; do
    venv="${spec%%:*}"
    if ! test -x "$venv/bin/python"; then uv venv --python /usr/bin/python3 "$venv"; fi
    uv pip install --python "$venv/bin/python" -r "${spec#*:}"
done
python3 scripts/models.py
if ! test -x .runtime/office/usr/lib/libreoffice/program/soffice && ! test -x /usr/lib/libreoffice/program/soffice; then python3 scripts/office.py; fi
python3 scripts/relocate_office.py
test -s models/orientation.onnx || { echo '请先恢复自训模型或按 training/README.md 重新训练。'; exit 1; }
if ! test -s fixtures/demo.pdf; then .venv/bin/python scripts/demo.py; fi
test -s models/paragraph.npz || { echo '缺少段落模型，请从发行包恢复 models/paragraph.npz。'; exit 1; }
.venv/bin/python -c 'from scanstar import app; from scanstar.vision import lite; lite()'
touch .runtime/installed
if [[ "${1:-}" == "--reuse-web" && -s web/dist/index.html ]]; then
    echo '已使用随包提供的前端构建。'
    exit 0
fi
if ! test -x .devnode/bin/node; then
    file=node-v22.16.0-linux-x64.tar.xz
    curl -fsSL --retry 2 -o ".devnode/$file" "https://nodejs.org/dist/v22.16.0/$file" ||
        curl -fsSL --retry 2 -o ".devnode/$file" "https://npmmirror.com/mirrors/node/v22.16.0/$file"
    echo "f4cb75bb036f0d0eddf6b79d9596df1aaab9ddccd6a20bf489be5abe9467e84e  .devnode/$file" | sha256sum -c -
    tar -xJf ".devnode/$file" --strip-components=1 -C .devnode
fi
(cd web && npm ci --no-audit --no-fund && npm run build)
echo 'ScanStar 已就绪。'
