#!/usr/bin/env bash
# One worker owns PDFium, Paddle and the in-memory job registry.
set -eu
cd -- "$(dirname -- "$0")/.."
if [[ "$(uname -s)" == Darwin ]]; then
    if [[ ! -x .venv/bin/python || ! -x .runtime/pp/bin/python || ! -f .runtime/mac-ready ]]; then
        bash scripts/setup-mac.sh
    fi
    if [[ ! -s web/dist/index.html ]]; then .venv/bin/python scripts/prepare_web.py; fi
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=3 HF_HUB_OFFLINE=1 PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
    exec .venv/bin/python -m uvicorn scanstar.app:app --host 127.0.0.1 --port "${SCANSTAR_PORT:-8765}" --no-access-log
fi
export PATH="$HOME/.local/bin:$PWD/.devnode/bin:$PATH"
ready() {
    test -x .venv/bin/python && test -x .runtime/pp/bin/python &&
    test -s web/dist/index.html && test -s fixtures/demo.pdf &&
    test -s models/orientation.onnx && test -s models/paragraph.npz && test -s .runtime/office/fonts.conf &&
    { test -x .runtime/office/usr/lib/libreoffice/program/soffice || test -x /usr/lib/libreoffice/program/soffice; } || return 1
    for model in PP-OCRv5_mobile_det PP-OCRv5_server_rec PP-DocLayout-S UVDoc SLANet_plus PP-DocBlockLayout; do
        for ext in pdiparams json yml; do
            test -s "models/paddle/$model/inference.$ext" || return 1
        done
    done
}
if [[ ! -s web/dist/index.html ]]; then python3 scripts/prepare_web.py; fi
if ! ready; then
    if test -f .runtime/installed; then
        echo '本地运行组件不完整，请以安装包修复或手动执行 bash scripts/setup.sh --reuse-web。' >&2
        exit 1
    fi
    bash scripts/setup.sh --reuse-web
    ready || { echo '运行组件不完整，请查看安装日志。'; exit 1; }
fi
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=3
touch .runtime/installed
export HF_HUB_OFFLINE=1 PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
exec .venv/bin/python -m uvicorn scanstar.app:app --host 127.0.0.1 --port "${SCANSTAR_PORT:-8765}" --no-access-log
