#!/bin/bash
set -euo pipefail

cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8
export PYTHONUTF8=1

PYTHON_BIN="${PYTHON_BIN:-python3}"
if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
    echo "Không tìm thấy Python 3. Vui lòng cài Python 3.9+ hoặc đặt biến PYTHON_BIN."
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "Lần chạy đầu tiên: đang tạo môi trường ảo (.venv) cho macOS…"
    "$PYTHON_BIN" -m venv .venv
fi

PYTHON=".venv/bin/python"
if ! "$PYTHON" -c "import frida" >/dev/null 2>&1; then
    echo "Lần chạy đầu tiên: đang cài đặt các thư viện Python phụ thuộc…"
    "$PYTHON" -m pip install --upgrade pip
    "$PYTHON" -m pip install -r requirements.txt
fi

exec "$PYTHON" plan_a_menu.py
