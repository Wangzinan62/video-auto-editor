@echo off
chcp 65001 >nul
rem Video Auto Editor - Windows launcher
rem 前提：已安装 Python 3.10+ 与 FFmpeg 并加入 PATH
rem   Python: https://www.python.org/downloads/ （勾选 Add to PATH）
rem   FFmpeg: winget install Gyan.FFmpeg  或 https://www.gyan.dev/ffmpeg/builds/
cd /d %~dp0
where python >nul 2>nul || (echo 未找到 python，请先安装 Python 并加入 PATH & pause & exit /b 1)
where ffmpeg >nul 2>nul || (echo 未找到 ffmpeg，请先安装 FFmpeg 并加入 PATH & pause & exit /b 1)
python vae.py gui %*
pause
