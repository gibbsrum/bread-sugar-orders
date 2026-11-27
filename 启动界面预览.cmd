@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if not exist ".rebuild-venv\Scripts\python.exe" goto failed
".rebuild-venv\Scripts\python.exe" -m rebuild.windows.preview
if errorlevel 1 goto failed
exit /b 0

:failed
echo Could not start the offline BreadSugar preview.
pause
exit /b 1
