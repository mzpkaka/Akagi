[CmdletBinding()]
param([switch]$SkipModels)
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ToolsDir = Join-Path $RepoRoot ".devtools"
$ProtocDir = Join-Path $ToolsDir "protoc"
function Test-Command([string]$Name) { return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }
function Install-WingetPackage([string]$Id, [string]$Name) {
    Write-Host ([Environment]::NewLine + "==> Installing/checking $Name") -ForegroundColor Cyan
    # Avoid "winget list": it refreshes every source and can fail before installation
    # with "Failed in attempting to update the source: winget".
    & winget install --id $Id --exact --silent --disable-interactivity --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -eq 0) { return }

    $firstExitCode = $LASTEXITCODE
    Write-Warning "winget failed (exit code $firstExitCode). Resetting its package sources and retrying once..."
    & winget source reset --force
    if ($LASTEXITCODE -ne 0) {
        throw "winget source reset failed. Open Microsoft Store, update App Installer, then run 'winget source reset --force' in an Administrator PowerShell and retry."
    }
    & winget install --id $Id --exact --silent --disable-interactivity --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) {
        throw "Installing $Name still failed (winget exit code $LASTEXITCODE). Update App Installer in Microsoft Store, then retry. You can also install '$Name' manually and rerun this script."
    }
}
Write-Host "Akagi Windows development environment setup" -ForegroundColor Green
Write-Host "Repository: $RepoRoot"
if (-not (Test-Command "winget")) { throw "winget is required. Install/update App Installer from Microsoft Store, then rerun." }
Install-WingetPackage "Microsoft.VisualStudio.2022.BuildTools" "Visual Studio 2022 Build Tools"
$vsBase = [Environment]::GetFolderPath("ProgramFilesX86")
$vsInstaller = Join-Path $vsBase "Microsoft Visual Studio\Installer\vs_installer.exe"
$vsRoot = Join-Path $vsBase "Microsoft Visual Studio\2022\BuildTools"
if ((Test-Path $vsInstaller) -and -not (Test-Path (Join-Path $vsRoot "VC\Tools\MSVC"))) {
    Write-Host "Adding the Visual C++ workload..." -ForegroundColor Cyan
    & $vsInstaller modify --installPath $vsRoot --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --quiet --wait --norestart
    if ($LASTEXITCODE -ne 0) { throw "Visual C++ Build Tools workload installation failed." }
}
Install-WingetPackage "Git.Git" "Git"
Install-WingetPackage "Rustlang.Rustup" "Rustup (Rust stable)"
Install-WingetPackage "OpenJS.NodeJS.LTS" "Node.js LTS"
Install-WingetPackage "Python.Python.3.12" "Python 3.12"
Install-WingetPackage "EclipseAdoptium.Temurin.21.JDK" "Java 21 JDK"
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") + ";" + (Join-Path $env:USERPROFILE ".cargo\bin")
$gitBash = Join-Path $env:ProgramFiles "Git\bin\bash.exe"
if (-not (Test-Path $gitBash)) { throw "Git Bash was not found after Git installation." }
New-Item -ItemType Directory -Force $ToolsDir | Out-Null
if (-not (Test-Path (Join-Path $ProtocDir "bin\protoc.exe"))) {
    Write-Host ([Environment]::NewLine + "==> Downloading Protocol Buffers compiler (protoc)") -ForegroundColor Cyan
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/protocolbuffers/protobuf/releases/latest" -Headers @{ "User-Agent" = "Akagi-Dev-Setup" }
    $asset = $release.assets | Where-Object { $_.name -match "win64\.zip$" } | Select-Object -First 1
    if (-not $asset) { throw "Could not find a Windows x64 protoc archive in latest protobuf release." }
    $archive = Join-Path $env:TEMP $asset.name
    Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $archive
    $staging = Join-Path $ToolsDir "protoc-extract"
    if (Test-Path $staging) { Remove-Item $staging -Recurse -Force }
    Expand-Archive -LiteralPath $archive -DestinationPath $staging -Force
    if (Test-Path $ProtocDir) { Remove-Item $ProtocDir -Recurse -Force }
    New-Item -ItemType Directory -Force $ProtocDir | Out-Null
    Move-Item (Join-Path $staging "bin") $ProtocDir
    Remove-Item $staging -Recurse -Force
    Remove-Item $archive -Force
}
$env:Path = (Join-Path $ProtocDir "bin") + ";" + $env:Path
$env:CARGO_HOME = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" }
$env:Path = (Join-Path $env:CARGO_HOME "bin") + ";" + $env:Path
Write-Host ([Environment]::NewLine + "==> Installing Rust stable toolchain") -ForegroundColor Cyan
if (-not (Test-Command "rustup")) { throw "rustup not found. Close and reopen PowerShell, then rerun." }
& rustup toolchain install stable --profile minimal --component rustfmt --component clippy
if ($LASTEXITCODE -ne 0) { throw "Rust stable toolchain installation failed." }
& rustup default stable
if ($LASTEXITCODE -ne 0) { throw "Could not set Rust stable as default." }
Write-Host ([Environment]::NewLine + "==> Installing frontend dependencies") -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot "frontend")
try { & npm ci; if ($LASTEXITCODE -ne 0) { throw "npm ci failed." } } finally { Pop-Location }
Write-Host ([Environment]::NewLine + "==> Fetching Akagi bundled Python 3.12 and uv") -ForegroundColor Cyan
$env:PYTHON_VERSION = "3.12.13"
$env:PBS_RELEASE = "20260414"
$env:UV_VERSION = "0.11.8"
& $gitBash (Join-Path $RepoRoot "scripts/fetch-runtime.sh") "x86_64-pc-windows-msvc"
if ($LASTEXITCODE -ne 0) { throw "Fetching bundled Python/uv failed." }
Write-Host ([Environment]::NewLine + "Development environment is ready.") -ForegroundColor Green
Write-Host "Launch Akagi: .\scripts\run-dev-windows.ps1"
if (-not $SkipModels) { Write-Host "Install model weights: .\scripts\install-models-windows.ps1" }
