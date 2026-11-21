@echo off
setlocal
set "APP=%~dp0rebuild-dist-v1.6.2\BreadSugarRebuild\BreadSugarRebuild.exe"
set "PRODUCTION=%LOCALAPPDATA%\BreadSugar\RebuildProduction"
if not exist "%APP%" (
    echo BreadSugarRebuild.exe was not found. Keep this launcher in the BuildKit folder.
    pause
    exit /b 1
)
rem Keep the existing EXE's connection profile separate from RebuildPreview.
set "LOCALAPPDATA=%PRODUCTION%\AppProfile"
start "" "%APP%" --api "https://orders.invalid" --db "%PRODUCTION%\orders.db" --device "rebuild-069df1a3d34745c8a4352d9255bc6012"
