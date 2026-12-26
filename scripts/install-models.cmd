@echo off
setlocal
cd /d "%~dp0"
set "PYTHON=%~dp0runtime\python\x86_64-pc-windows-msvc\python.exe"
if not exist "%PYTHON%" (
  echo Akagi's bundled Python runtime was not found.
  pause
  exit /b 1
)
"%PYTHON%" "%~dp0mjai_bot\ensemble\install_all.py"
if errorlevel 1 (
  echo.
  echo Model installation failed. Check the error above and run this file again to retry.
) else (
  echo.
  echo All three model runtimes are installed.
)
pause
