$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$Python = Join-Path $RepoRoot "runtime\python\x86_64-pc-windows-msvc\python.exe"
if (-not (Test-Path $Python)) { throw "Bundled Python missing. Run .\scripts\setup-dev-windows.ps1 first." }
Set-Location (Join-Path $RepoRoot "mjai_bot\ensemble")
& $Python "install_all.py"
if ($LASTEXITCODE -ne 0) { throw "Three-model installation failed (exit code $LASTEXITCODE)." }
