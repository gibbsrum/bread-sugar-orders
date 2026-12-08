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
$Version = & $Python -c 'from rebuild.version import VERSION; print(VERSION)'
if ($LASTEXITCODE -ne 0) { throw 'Could not determine build version.' }
$Dist = Join-Path $Root "rebuild-dist-v$Version"
$Work = Join-Path $Root "rebuild-build-v$Version"
& $Python -m PyInstaller --noconfirm --clean --distpath $Dist --workpath $Work rebuild/windows/Rebuild.spec
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
$Exe = Join-Path $Dist 'BreadSugarRebuild\BreadSugarRebuild.exe'
$Report = Join-Path $Work 'self-test.json'
$Process = Start-Process -FilePath $Exe -ArgumentList @('--self-test','--output',('"'+$Report+'"')) -Wait -PassThru
if ($Process.ExitCode -ne 0) { throw 'Packaged self-test failed. Read rebuild-build\self-test.json.' }
$Result = Get-Content -Raw -Encoding UTF8 $Report | ConvertFrom-Json
if (-not $Result.ok) { throw 'Packaged self-test did not pass.' }
if ($Version -like '*-*') {
    Write-Host "PASS: preview v$Version built and verified; no production package created."
    exit 0
}
& $Python -m rebuild.windows.release --dist $Dist --report $Report
if ($LASTEXITCODE -ne 0) { throw 'Release verification failed.' }
Write-Host "PASS: releases\BreadSugarRebuild-LAN-Production-v$Version-Windows-x64.zip"
& $Python -m rebuild.windows.build_upgrader
if ($LASTEXITCODE -ne 0) { throw 'Upgrade executable build failed.' }
$ErrorActionPreference='Stop'
$archive = Join-Path $Root "releases/BreadSugarRebuild-LAN-Production-v$Version-Windows-x64.zip"
foreach ($file in @($archive, (Join-Path $Root 'releases/订单系统升级器.exe'))) {
    $expected = ((Get-Content -Encoding UTF8 -LiteralPath ($file+'.sha256') -Raw).Trim() -split '\s+')[0]
    if ((Get-FileHash -LiteralPath $file).Hash -ne $expected) { throw 'Release checksum mismatch' }
}
& (Join-Path $PSScriptRoot 'clean_release.ps1')
