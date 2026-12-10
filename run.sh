#!/usr/bin/env bash
# 一键启动（Linux/macOS）
set -e
cd "$(dirname "$0")"

if [ ! -d venv ]; then
  python3 -m venv venv
  ./venv/bin/pip install -r requirements.txt
fi

if [ ! -f data.db ]; then
  echo "未发现 data.db，生成演示数据…"
  ./venv/bin/python seed_demo.py
fi

exec ./venv/bin/python app.py
