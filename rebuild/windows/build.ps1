param([string]$PythonPath = '')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $Root
$env:PYTHONUTF8 = '1'
if ($env:OS -ne 'Windows_NT') { throw 'Build on Windows 11 x64.' }
if (-not $PythonPath) {
    $PythonPath = (& py -3.13 -c 'import sys; print(sys.executable)')
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.13 x64 first.' }
}
& $PythonPath -c "import sys,platform; assert sys.version_info[:2]==(3,13) and sys.maxsize>2**32 and platform.machine().lower() in ('amd64','x86_64'); import tkinter"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 x64 with Tk required.' }
& $PythonPath -m venv .rebuild-venv
if ($LASTEXITCODE -ne 0) { throw 'Cannot create environment.' }
$Python = Join-Path $Root '.rebuild-venv\Scripts\python.exe'
& $Python -m pip install -r rebuild/windows/requirements-build.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& $Python -m unittest discover -s rebuild/tests -v
if ($LASTEXITCODE -ne 0) { throw 'Source tests failed.' }
& $Python -m PyInstaller --noconfirm --clean --distpath rebuild-dist --workpath rebuild-build rebuild/windows/Rebuild.spec
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
$Exe = Join-Path $Root 'rebuild-dist\BreadSugarRebuild\BreadSugarRebuild.exe'
$Report = Join-Path $Root 'rebuild-build\self-test.json'
$Process = Start-Process -FilePath $Exe -ArgumentList @('--self-test','--output',('"'+$Report+'"')) -Wait -PassThru
if ($Process.ExitCode -ne 0) { throw 'Packaged self-test failed. Read rebuild-build\self-test.json.' }
$Result = Get-Content -Raw -Encoding UTF8 $Report | ConvertFrom-Json
if (-not $Result.ok) { throw 'Packaged self-test did not pass.' }
& $Python -m rebuild.windows.release
if ($LASTEXITCODE -ne 0) { throw 'Release verification failed.' }
Write-Host 'PASS: releases\BreadSugarRebuild-Production-v1.7.0-Windows-x64.zip'
