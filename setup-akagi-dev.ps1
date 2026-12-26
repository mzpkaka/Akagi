$ErrorActionPreference = "Stop"
$Branch = "feature/three-model-integration"
$RepoDir = Join-Path $env:USERPROFILE "source\Akagi"

if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Write-Host "Installing Git..." -ForegroundColor Cyan
    $installer = Join-Path $env:TEMP "Git-for-Windows-64-bit.exe"
    $downloadUrl = $null
    $releaseTag = $null

    # Resolve the latest official release without the GitHub Releases API.
    Write-Host "Resolving the latest Git for Windows x64 installer..." -ForegroundColor Yellow
    try {
        $releasePage = Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/git-for-windows/git/releases/latest" -MaximumRedirection 10
        $releaseUri = $releasePage.BaseResponse.ResponseUri.AbsoluteUri
        if ($releaseUri -match "/releases/tag/(v[^/?#]+)") { $releaseTag = $Matches[1] }
    } catch {
        Write-Warning "Could not resolve the GitHub release page: $($_.Exception.Message)"
    }

    if ($releaseTag) {
        try {
            $assetsPage = Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/git-for-windows/git/releases/expanded_assets/$releaseTag" -MaximumRedirection 10
            $assetMatch = [regex]::Match($assetsPage.Content, '(?i)href=["'']([^"'']*/releases/download/[^"'']*/Git-[^"'']+-64-bit\.exe)["'']')
            if ($assetMatch.Success) {
                $downloadUrl = [System.Net.WebUtility]::HtmlDecode($assetMatch.Groups[1].Value)
                if ($downloadUrl.StartsWith("/")) { $downloadUrl = "https://github.com$downloadUrl" }
            }
        } catch {
            Write-Warning "Could not read the official Git release assets: $($_.Exception.Message)"
        }
    }

    if (-not $downloadUrl) {
        Write-Host "Trying the official Git download page..." -ForegroundColor Yellow
        try {
            $downloadPage = Invoke-WebRequest -UseBasicParsing -Uri "https://git-scm.com/downloads/win" -MaximumRedirection 10
            $matches = [regex]::Matches($downloadPage.Content, '(?i)(?:https?:)?//[^"''\s<>]*Git-[^"''\s<>]*-64-bit\.exe|href=["'']([^"'']*Git-[^"'']*-64-bit\.exe)["'']')
            foreach ($match in $matches) {
                $candidate = if ($match.Groups[1].Success) { $match.Groups[1].Value } else { $match.Value }
                $candidate = [System.Net.WebUtility]::HtmlDecode($candidate)
                if ($candidate.StartsWith("//")) { $candidate = "https:$candidate" }
                elseif ($candidate.StartsWith("/")) { $candidate = "https://git-scm.com$candidate" }
                if ($candidate -match '^https://') { $downloadUrl = $candidate; break }
            }
        } catch {
            Write-Warning "Could not read the official Git download page: $($_.Exception.Message)"
        }
    }

    if (-not $downloadUrl) {
        throw "Could not resolve the official Git for Windows x64 installer. Download it manually from https://git-scm.com/install/win and rerun this script."
    }

    Write-Host "Downloading Git installer..." -ForegroundColor Yellow
    Invoke-WebRequest -UseBasicParsing -Uri $downloadUrl -OutFile $installer -MaximumRedirection 10
    if (-not (Test-Path $installer) -or (Get-Item $installer).Length -lt 10MB) {
        Remove-Item $installer -Force -ErrorAction SilentlyContinue
        throw "The Git installer download was incomplete or was not an executable. Download Git manually from https://git-scm.com/install/win"
    }

    $signature = Get-AuthenticodeSignature -FilePath $installer
    if ($signature.Status -ne "Valid") {
        Remove-Item $installer -Force -ErrorAction SilentlyContinue
        throw "The downloaded Git installer did not have a valid Windows code signature. Refusing to run it."
    }

    $process = Start-Process -FilePath $installer -ArgumentList "/VERYSILENT", "/NORESTART", "/SP-", "/SUPPRESSMSGBOXES" -Wait -PassThru
    Remove-Item $installer -Force -ErrorAction SilentlyContinue
    if ($process.ExitCode -ne 0) { throw "Git for Windows installer failed with exit code $($process.ExitCode)." }

    $gitCandidates = @(
        (Join-Path $env:ProgramFiles "Git\cmd\git.exe"),
        (Join-Path $env:ProgramFiles "Git\bin\git.exe"),
        (Join-Path \${env:ProgramFiles(x86)} "Git\cmd\git.exe")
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
