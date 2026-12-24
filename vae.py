#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动化视频剪辑系统 V1.0 入口。
用法: python vae.py <init|check|render|qc|replace|export|watch|gui> ...
无参数时打开图形界面。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from video_auto_editor.cli import main

if __name__ == "__main__":
    if len(sys.argv) == 1:
        sys.argv.append("gui")
    sys.exit(main())
