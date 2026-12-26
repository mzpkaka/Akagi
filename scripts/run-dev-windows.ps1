$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$env:Path = (Join-Path $RepoRoot ".devtools\protoc\bin") + ";" + (Join-Path $env:USERPROFILE ".cargo\bin") + ";" + $env:Path
$env:PROTOC = Join-Path $RepoRoot ".devtools\protoc\bin\protoc.exe"
if (-not (Test-Path (Join-Path $RepoRoot "runtime\python\x86_64-pc-windows-msvc\python.exe"))) { throw "Bundled Python missing. Run .\scripts\setup-dev-windows.ps1 first." }
if (-not (Test-Path (Join-Path $RepoRoot "frontend\node_modules"))) { throw "Frontend dependencies missing. Run .\scripts\setup-dev-windows.ps1 first." }
if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) { throw "Cargo not on PATH. Reopen PowerShell and retry." }
Set-Location $RepoRoot
cargo run
if ($LASTEXITCODE -ne 0) { throw "Akagi exited with code $LASTEXITCODE." }
