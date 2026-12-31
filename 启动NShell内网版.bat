@echo off
chcp 65001 >nul
cd /d "%~dp0"
set /p WEB_PWD=请输入内网访问保护口令（直接回车表示免口令）: 
echo 正在启动 NShell 纯离线内网版（监听 0.0.0.0:8765）...
if "%WEB_PWD%"=="" (
  ".venv\Scripts\python.exe" start_web.py --host 0.0.0.0 --port 8765
) else (
  ".venv\Scripts\python.exe" start_web.py --host 0.0.0.0 --port 8765 --password "%WEB_PWD%"
)
pause
