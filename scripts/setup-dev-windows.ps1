[CmdletBinding()]
param([switch]$SkipModels)
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ToolsDir = Join-Path $RepoRoot ".devtools"
$ProtocDir = Join-Path $ToolsDir "protoc"
function Test-Command([string]$Name) { return [bool](Get-Command $Name -ErrorAction SilentlyContinue) }
function Install-Dependency([string]$Id, [string]$Name) {
    Write-Host ([Environment]::NewLine + "==> Installing/checking $Name") -ForegroundColor Cyan
    switch ($Id) {
        "Microsoft.VisualStudio.2022.BuildTools" {
            $base = [Environment]::GetFolderPath("ProgramFilesX86")
            $root = Join-Path $base "Microsoft Visual Studio\2022\BuildTools"
            if (-not (Test-Path (Join-Path $root "VC\Tools\MSVC"))) {
                $bootstrapper = Join-Path $env:TEMP "vs_BuildTools.exe"
                Invoke-WebRequest -UseBasicParsing -Uri "https://aka.ms/vs/17/release/vs_buildtools.exe" -OutFile $bootstrapper
                $p = Start-Process $bootstrapper -ArgumentList @("--quiet","--wait","--norestart","--installPath",("`"" + $root + "`""),"--add","Microsoft.VisualStudio.Workload.VCTools","--includeRecommended") -Wait -PassThru
                Remove-Item $bootstrapper -Force -ErrorAction SilentlyContinue
                if ($p.ExitCode -notin @(0,3010)) { throw "Visual Studio Build Tools install failed: $($p.ExitCode)" }
            }
        }
        "Git.Git" { if (-not (Test-Command "git")) { throw "Git must be installed by setup-akagi-dev.ps1 before this script runs." } }
        "Rustlang.Rustup" {
            if (-not (Test-Command "rustup")) {
                $installer = Join-Path $env:TEMP "rustup-init.exe"
                Invoke-WebRequest -UseBasicParsing -Uri "https://static.rust-lang.org/rustup/dist/x86_64-pc-windows-msvc/rustup-init.exe" -OutFile $installer
                $p = Start-Process $installer -ArgumentList @("-y","--default-toolchain","stable","--profile","minimal","--component","rustfmt","--component","clippy") -Wait -PassThru
                Remove-Item $installer -Force -ErrorAction SilentlyContinue
                if ($p.ExitCode -ne 0) { throw "rustup installation failed: $($p.ExitCode)" }
            }
        }
        "OpenJS.NodeJS.LTS" {
            if (-not (Test-Command "node") -or -not (Test-Command "npm")) {
                $index = Invoke-RestMethod -UseBasicParsing -Uri "https://nodejs.org/dist/index.json"
                $release = $index | Where-Object { $_.lts -and $_.files -contains "win-x64-msi" } | Select-Object -First 1
                if (-not $release) { throw "Could not resolve Node.js LTS installer." }
                $msi = Join-Path $env:TEMP "node-lts-x64.msi"
                Invoke-WebRequest -UseBasicParsing -Uri ("https://nodejs.org/dist/{0}/node-{0}-x64.msi" -f $release.version) -OutFile $msi
                $sig = Get-AuthenticodeSignature $msi
                if ($sig.Status -ne "Valid") { throw "Temurin installer signature validation failed." }
                $p = Start-Process msiexec.exe -ArgumentList @("/i",$msi,"/qn","/norestart") -Wait -PassThru
                Remove-Item $msi -Force -ErrorAction SilentlyContinue
                if ($p.ExitCode -notin @(0,3010)) { throw "Node.js install failed: $($p.ExitCode)" }
            }
        }
        "Python.Python.3.12" {
            $hasPython = $false
            if (Test-Command "py") {
                # Python Launcher writes a diagnostic to stderr when 3.12 is absent.
                # With ErrorActionPreference=Stop, PowerShell can treat that as a
                # terminating error instead of allowing the installer fallback below.
                try {
                    $pythonVersion = (& py -3.12 --version 2>&1 | Out-String)
                    $hasPython = ($LASTEXITCODE -eq 0 -and $pythonVersion -match "Python 3\.12")
                }
                catch {
                    $hasPython = $false
                }
            }
            if (-not $hasPython) {
                # Python 3.12.10 is the final 3.12 release with official
                # Windows executable installers. Later 3.12 security releases
                # are source-only, so the directory listing is not a valid way
                # to discover a Windows installer.
                $version = "3.12.10"
                $file = "python-$version-amd64.exe"
                $path = Join-Path $env:TEMP $file
                Invoke-WebRequest -UseBasicParsing -Uri "https://www.python.org/ftp/python/$version/$file" -OutFile $path
                $sig = Get-AuthenticodeSignature $path
                if ($sig.Status -ne "Valid") { throw "Python installer signature validation failed." }
                $p = Start-Process $path -ArgumentList @("/quiet","InstallAllUsers=0","PrependPath=1","Include_launcher=1","Include_test=0") -Wait -PassThru
                Remove-Item $path -Force -ErrorAction SilentlyContinue
                if ($p.ExitCode -ne 0) { throw "Python install failed: $($p.ExitCode)" }
            }
        }
        "EclipseAdoptium.Temurin.21.JDK" {
            $hasJava21 = $false
            if (Test-Command "java") {
                # java -version writes to stderr. Capture it through ProcessStartInfo
                # so PowerShell does not promote the native stderr stream to a
                # terminating NativeCommandError under ErrorActionPreference=Stop.
                $javaInfo = New-Object System.Diagnostics.ProcessStartInfo
                $javaInfo.FileName = (Get-Command java -ErrorAction Stop).Source
                $javaInfo.Arguments = "-version"
                $javaInfo.UseShellExecute = $false
                $javaInfo.RedirectStandardError = $true
                $javaInfo.RedirectStandardOutput = $true
                $javaInfo.CreateNoWindow = $true
                $javaProcess = New-Object System.Diagnostics.Process
                $javaProcess.StartInfo = $javaInfo
                [void]$javaProcess.Start()
                $javaVersionText = $javaProcess.StandardError.ReadToEnd() + $javaProcess.StandardOutput.ReadToEnd()
                $javaProcess.WaitForExit()
                $hasJava21 = ($javaProcess.ExitCode -eq 0 -and $javaVersionText -match 'version "21')
                $javaProcess.Dispose()
            }
            if (-not $hasJava21) {
                $msi = Join-Path $env:TEMP "temurin-jdk-21-x64.msi"
                Invoke-WebRequest -UseBasicParsing -Uri "https://api.adoptium.net/v3/installer/latest/21/ga/windows/x64/jdk/hotspot/normal/eclipse?project=jdk" -OutFile $msi
                $p = Start-Process msiexec.exe -ArgumentList @("/i",$msi,"/qn","/norestart") -Wait -PassThru
                Remove-Item $msi -Force -ErrorAction SilentlyContinue
                if ($p.ExitCode -notin @(0,3010)) { throw "Temurin JDK install failed: $($p.ExitCode)" }
            }
        }
        default { throw "Unsupported setup package: $Id" }
    }
}
Write-Host "Akagi Windows development environment setup" -ForegroundColor Green
Write-Host "Repository: $RepoRoot"
Install-Dependency "Microsoft.VisualStudio.2022.BuildTools" "Visual Studio 2022 Build Tools"
$vsBase = [Environment]::GetFolderPath("ProgramFilesX86")
$vsInstaller = Join-Path $vsBase "Microsoft Visual Studio\Installer\vs_installer.exe"
$vsRoot = Join-Path $vsBase "Microsoft Visual Studio\2022\BuildTools"
if ((Test-Path $vsInstaller) -and -not (Test-Path (Join-Path $vsRoot "VC\Tools\MSVC"))) {
    Write-Host "Adding the Visual C++ workload..." -ForegroundColor Cyan
    & $vsInstaller modify --installPath $vsRoot --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --quiet --wait --norestart
    if ($LASTEXITCODE -ne 0) { throw "Visual C++ Build Tools workload installation failed." }
}
Install-Dependency "Git.Git" "Git"
Install-Dependency "Rustlang.Rustup" "Rustup (Rust stable)"
Install-Dependency "OpenJS.NodeJS.LTS" "Node.js LTS"
Install-Dependency "Python.Python.3.12" "Python 3.12"
Install-Dependency "EclipseAdoptium.Temurin.21.JDK" "Java 21 JDK"
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") + ";" + (Join-Path $env:USERPROFILE ".cargo\bin")
$gitBash = Join-Path $env:ProgramFiles "Git\bin\bash.exe"
if (-not (Test-Path $gitBash)) { throw "Git Bash was not found after Git installation." }
New-Item -ItemType Directory -Force $ToolsDir | Out-Null
if (-not (Test-Path (Join-Path $ProtocDir "bin\protoc.exe"))) {
    Write-Host ([Environment]::NewLine + "==> Downloading Protocol Buffers compiler (protoc)") -ForegroundColor Cyan
    $releasePage = Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/protocolbuffers/protobuf/releases/latest" -MaximumRedirection 10
    $releaseUri = $releasePage.BaseResponse.ResponseUri.AbsoluteUri
    if ($releaseUri -notmatch "/releases/tag/(v[^/?#]+)") { throw "Could not resolve the latest protobuf release tag." }
    $protoTag = $Matches[1]
    $assetsPage = Invoke-WebRequest -UseBasicParsing -Uri ("https://github.com/protocolbuffers/protobuf/releases/expanded_assets/" + $protoTag) -MaximumRedirection 10
    $assetMatch = [regex]::Match($assetsPage.Content, '(?i)href="([^"]*/releases/download/[^"]*/protoc-[^"]+-win64\.zip)"')
    if (-not $assetMatch.Success) { throw "Could not locate the Windows x64 protoc archive in official release assets." }
    $assetUrl = [System.Net.WebUtility]::HtmlDecode($assetMatch.Groups[1].Value)
    if ($assetUrl.StartsWith("/")) { $assetUrl = "https://github.com" + $assetUrl }
    $asset = [pscustomobject]@{ name = "protoc-win64.zip"; browser_download_url = $assetUrl }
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
$rustupExe = Join-Path $env:CARGO_HOME "bin\rustup.exe"
if (-not (Test-Path $rustupExe)) { throw "rustup.exe was not found at $rustupExe. Close and reopen PowerShell, then rerun." }
# A stale RUSTUP_TOOLCHAIN override pointing at rustup.exe makes rustup parse
# its own executable path as a toolchain name. Remove only this invalid override.
if ($env:RUSTUP_TOOLCHAIN -and $env:RUSTUP_TOOLCHAIN -ieq $rustupExe) {
    Remove-Item Env:RUSTUP_TOOLCHAIN -ErrorAction SilentlyContinue
}
& $rustupExe toolchain install stable --profile minimal --component rustfmt --component clippy
if ($LASTEXITCODE -ne 0) { throw "Rust stable toolchain installation failed." }
& $rustupExe default stable
if ($LASTEXITCODE -ne 0) { throw "Could not set Rust stable as default." }
& $rustupExe show active-toolchain
if ($LASTEXITCODE -ne 0) { throw "Rust stable was installed but the active toolchain could not be verified." }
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
