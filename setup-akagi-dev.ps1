$ErrorActionPreference = "Stop"
$Branch = "feature/three-model-integration"
$RepoDir = Join-Path $env:USERPROFILE "source\Akagi"

if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
    throw "Windows Package Manager (winget) is required. Install/update App Installer from Microsoft Store."
}
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Git..." -ForegroundColor Cyan
    $gitInstalled = $false

    # The machine's winget source is known to be broken; avoid invoking winget here.
    # Resolve the current x64 installer link from the official Git for Windows download page.
    Write-Host "Downloading Git from the official Git for Windows site..." -ForegroundColor Yellow
    $downloadPage = Invoke-WebRequest -Uri "https://git-scm.com/downloads/win" -MaximumRedirection 10 -Headers @{ "User-Agent" = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36" }
    $pageHtml = $downloadPage.Content
    $downloadMatch = [regex]::Match($pageHtml, '(?i)https?://[^"''\s<>]+/Git-[^"''\s<>]*-64-bit\.exe')
    if (-not $downloadMatch.Success) {
        $downloadMatch = [regex]::Match($pageHtml, '(?i)href=["'']([^"'']*Git-[^"'']*-64-bit\.exe)["'']')
        if ($downloadMatch.Success) {
            $downloadUrl = [System.Net.WebUtility]::HtmlDecode($downloadMatch.Groups[1].Value)
            if ($downloadUrl.StartsWith("/")) { $downloadUrl = "https://git-scm.com$downloadUrl" }
        }
    } else {
        $downloadUrl = [System.Net.WebUtility]::HtmlDecode($downloadMatch.Value)
    }
    if (-not $downloadUrl) {
        throw "Could not locate the x64 installer link on the official Git download page. Please download Git manually from https://git-scm.com/downloads/win"
    }
    $installer = Join-Path $env:TEMP "Git-for-Windows-64-bit.exe"
    Invoke-WebRequest -Uri $downloadUrl -OutFile $installer -MaximumRedirection 10
    if (-not (Test-Path $installer) -or (Get-Item $installer).Length -lt 10MB) {
        throw "The official Git for Windows download was incomplete. Please download Git manually from https://git-scm.com/downloads/win"
    }
    if (-not $gitInstalled) {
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
