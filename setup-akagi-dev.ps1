$ErrorActionPreference = "Stop"
$Branch = "feature/three-model-integration"
$RepoDir = Join-Path $env:USERPROFILE "source\Akagi"

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "Windows Package Manager (winget) is required. Install/update App Installer from Microsoft Store."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Git..." -ForegroundColor Cyan
    $gitInstalled = $false

    # Try winget first, repairing its default source if its local source metadata is broken.
    try {
        & winget install --id Git.Git --exact --silent --accept-package-agreements --accept-source-agreements
        if ($LASTEXITCODE -eq 0) { $gitInstalled = $true }
    } catch { Write-Warning "winget could not install Git: $($_.Exception.Message)" }
    if (-not $gitInstalled) {
        Write-Warning "Resetting winget sources and retrying Git installation..."
        try {
            & winget source reset --force
            if ($LASTEXITCODE -eq 0) {
                & winget source update
                if ($LASTEXITCODE -eq 0) {
                    & winget install --id Git.Git --exact --silent --accept-package-agreements --accept-source-agreements
                    if ($LASTEXITCODE -eq 0) { $gitInstalled = $true }
                }
            }
        } catch { Write-Warning "winget source recovery failed: $($_.Exception.Message)" }
    }

    # Do not make the bootstrap depend on winget: install Git for Windows directly.
    if (-not $gitInstalled) {
        Write-Host "Falling back to the official Git for Windows installer..." -ForegroundColor Yellow
        $release = Invoke-RestMethod -Uri "https://api.github.com/repos/git-for-windows/git/releases/latest" -Headers @{ "User-Agent" = "Akagi-Dev-Setup" }
        $asset = $release.assets | Where-Object { $_.name -match "^Git-.*-64-bit\.exe$" } | Select-Object -First 1
        if (-not $asset) { throw "Could not find the official Git for Windows x64 installer." }
        $installer = Join-Path $env:TEMP $asset.name
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $installer
        $process = Start-Process -FilePath $installer -ArgumentList "/VERYSILENT", "/NORESTART", "/SP-", "/SUPPRESSMSGBOXES" -Wait -PassThru
        Remove-Item $installer -Force -ErrorAction SilentlyContinue
        if ($process.ExitCode -ne 0) { throw "Git for Windows installer failed with exit code $($process.ExitCode)." }
    }

    $gitCandidates = @(
        (Join-Path $env:ProgramFiles "Git\cmd\git.exe"),
        (Join-Path $env:ProgramFiles "Git\bin\git.exe"),
        (Join-Path ${env:ProgramFiles(x86)} "Git\cmd\git.exe")
    )
    $gitExe = $gitCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if ($gitExe) {
        $env:Path = (Split-Path $gitExe) + ";" + (Split-Path (Split-Path $gitExe)) + ";" + $env:Path
    } else {
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw "Git was installed but is not available in this PowerShell session. Close PowerShell, reopen it, and rerun this command."
    }
}
if (-not (Test-Path (Join-Path $RepoDir ".git"))) {
    New-Item -ItemType Directory -Force (Split-Path $RepoDir) | Out-Null
    git clone --branch $Branch --single-branch https://github.com/mzpkaka/Akagi.git $RepoDir
    if ($LASTEXITCODE -ne 0) { throw "Could not clone the Akagi development branch." }
} else {
    Set-Location $RepoDir
    $dirty = git status --porcelain
    if ($LASTEXITCODE -ne 0) { throw "Could not inspect the existing Akagi checkout." }
    if ($dirty) {
        Write-Warning "Existing checkout has local changes; leaving it untouched. The setup script will use its current files."
    } else {
        git pull --ff-only origin $Branch
        if ($LASTEXITCODE -ne 0) { throw "Could not fast-forward the existing Akagi checkout." }
    }
}
Set-Location $RepoDir
Set-ExecutionPolicy -Scope Process Bypass -Force
& (Join-Path $RepoDir "scripts\setup-dev-windows.ps1")
