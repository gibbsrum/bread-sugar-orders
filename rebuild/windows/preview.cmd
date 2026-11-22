@echo off
cd /d "%~dp0\..\.."
set PYTHONUTF8=1
if not exist .rebuild-venv\Scripts\python.exe (
  echo Please run rebuild\windows\build.cmd first.
  pause
  exit /b 1
)
.rebuild-venv\Scripts\python.exe -m rebuild.windows.preview %*
pause
