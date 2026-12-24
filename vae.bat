@echo off
chcp 65001 >nul
rem 用法示例：vae.bat render D:\projects\my-project
rem           vae.bat qc D:\projects\my-project
rem           vae.bat export D:\projects\my-project --dest D:\exports
cd /d %~dp0
python vae.py %*
pause
