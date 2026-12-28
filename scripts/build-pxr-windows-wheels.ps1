$ErrorActionPreference = "Stop"

$python = (Get-Command python.exe -ErrorAction Stop).Source
$pythonInfo = & $python -c "import platform,sys; print(f'{sys.version_info.major}.{sys.version_info.minor}|{platform.machine()}')"
if ($LASTEXITCODE -ne 0 -or $pythonInfo -ne "3.12|AMD64") {
    throw "需要 64 位 Python 3.12；当前检测结果：$pythonInfo"
}

$rustInfo = & rustc --version
if ($LASTEXITCODE -ne 0) { throw "未找到 Rust 编译器。" }
if ($rustInfo -notmatch 'rustc 1\.(\d+)') { throw "无法识别 Rust 版本：$rustInfo" }
if ([int]$Matches[1] -lt 88) { throw "PxR 要求 Rust 1.88 或更高版本：$rustInfo" }

$workRoot = Join-Path $env:RUNNER_TEMP "akagi-pxr-wheel-build"
$wheelDir = Join-Path $workRoot "wheelhouse"
$yamawakeDir = Join-Path $workRoot "yamawake"
$pxrDir = Join-Path $workRoot "pxr-mahjong"
New-Item -ItemType Directory -Force $wheelDir | Out-Null

Write-Host "Installing maturin..."
& $python -m pip install --upgrade pip maturin
if ($LASTEXITCODE -ne 0) { throw "安装 maturin 失败。" }

Write-Host "Checking out yamawake v0.21.1..."
& git clone --depth 1 --branch v0.21.1 https://github.com/ShintaroMinami/yamawake-mahjong-arena.git $yamawakeDir
if ($LASTEXITCODE -ne 0) { throw "检出 yamawake v0.21.1 失败。" }

Write-Host "Building yamawake CPython 3.12 Windows wheel..."
Push-Location $yamawakeDir
try {
    & maturin build --release --interpreter $python --out $wheelDir
    if ($LASTEXITCODE -ne 0) { throw "构建 yamawake wheel 失败。" }
}
finally {
    Pop-Location
}

Write-Host "Checking out pxr-mahjong v1.0.1..."
& git clone --depth 1 --branch v1.0.1 https://github.com/ShintaroMinami/pxr-mahjong.git $pxrDir
if ($LASTEXITCODE -ne 0) { throw "检出 pxr-mahjong v1.0.1 失败。" }

Write-Host "Building pxr-mahjong CPython 3.12 Windows wheel..."
Push-Location $pxrDir
try {
    & maturin build --release --interpreter $python --out $wheelDir
    if ($LASTEXITCODE -ne 0) { throw "构建 pxr-mahjong wheel 失败。" }
}
finally {
    Pop-Location
}

$yamawakeWheel = Get-ChildItem $wheelDir -Filter "yamawake-0.21.1-cp312-cp312-win_amd64.whl"
$pxrWheel = Get-ChildItem $wheelDir -Filter "pxr_mahjong-1.0.1-cp312-cp312-win_amd64.whl"
if (-not $yamawakeWheel) { throw "没有生成 yamawake 的 cp312-win_amd64 wheel。" }
if (-not $pxrWheel) { throw "没有生成 pxr-mahjong 的 cp312-win_amd64 wheel。" }

$destination = Join-Path $PSScriptRoot "..\mjai_bot\ensemble\wheelhouse\pxr"
New-Item -ItemType Directory -Force $destination | Out-Null
Copy-Item -LiteralPath $yamawakeWheel.FullName -Destination $destination -Force
Copy-Item -LiteralPath $pxrWheel.FullName -Destination $destination -Force

Write-Host ""
Write-Host "PxR Windows wheels built successfully:"
Get-ChildItem $destination -Filter "*.whl" | Select-Object Name, Length | Format-Table -AutoSize
