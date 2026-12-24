#!/usr/bin/env bash
# 自动化视频剪辑系统 V1.0 - Linux/macOS 启动
# 无参数开界面；带参数走 CLI，如 ./start.sh render ./examples/test-project
set -e
cd "$(dirname "$0")"
command -v python3 >/dev/null || { echo "未找到 python3"; exit 1; }
command -v ffmpeg >/dev/null || { echo "未找到 ffmpeg"; exit 1; }
if [ $# -eq 0 ]; then
  exec python3 vae.py gui
else
  exec python3 vae.py "$@"
fi
