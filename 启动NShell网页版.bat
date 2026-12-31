@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动 NShell 纯离线网页版（默认监听 http://127.0.0.1:8765）...
".venv\Scripts\python.exe" start_web.py --host 127.0.0.1 --port 8765
pause
