# Remove reproducible PyInstaller work directories after a verified release.
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$items = Get-ChildItem -LiteralPath $root -Force
foreach ($item in $items) {
    $path = (Resolve-Path -LiteralPath $item.FullName).Path
    if ((Split-Path -Parent $path) -ne $root -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
    if ($item.PSIsContainer -and $item.Name -match '^rebuild-build-v\d+\.\d+\.\d+$') {
        $children = @(Get-ChildItem -LiteralPath $path -Recurse -Force)
        if ($children | Where-Object { ($_.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $_.Name -match '\.(db|sqlite3?|pem|key)$|^(host|primary|secondary)\.json$' }) { continue }
        if (-not (Test-Path -LiteralPath (Join-Path $path 'Rebuild/Analysis-00.toc'))) { continue }
        Remove-Item -LiteralPath $path -Recurse -Force
    } elseif (-not $item.PSIsContainer -and $item.Name -match '^(release\d+-(tests|build|upgrader)|build-dual|build-test2|rebuild-test-build|test-dual|test2|upgrader-lockfix)\.log$') {
        Remove-Item -LiteralPath $path -Force
    }
}
