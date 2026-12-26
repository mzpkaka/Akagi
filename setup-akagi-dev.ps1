$ErrorActionPreference = "Stop"
$Branch = "feature/three-model-integration"
$RepoDir = Join-Path $env:USERPROFILE "source\Akagi"

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "Windows Package Manager (winget) is required. Install/update App Installer from Microsoft Store."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Git..." -ForegroundColor Cyan
    winget install --id Git.Git --exact --silent --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw "Git installation failed. Install Git for Windows and rerun." }
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
if (-not (Test-Path (Join-Path $RepoDir ".git"))) {
    New-Item -ItemType Directory -Force (Split-Path $RepoDir) | Out-Null
    git clone --branch $Branch --single-branch https://github.com/mzpkaka/Akagi.git $RepoDir
    if ($LASTEXITCODE -ne 0) { throw "Could not clone the Akagi development branch." }
} else {
    Write-Host "Using existing checkout at $RepoDir. No local changes will be overwritten."
}
Set-Location $RepoDir
Set-ExecutionPolicy -Scope Process Bypass -Force
& (Join-Path $RepoDir "scripts\setup-dev-windows.ps1")
