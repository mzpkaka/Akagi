Unicode true
!include "MUI2.nsh"
!include "LogicLib.nsh"

Name "Akagi — Three Model Edition"
OutFile "dist\Akagi-Three-Model-Setup.exe"
InstallDir "$LOCALAPPDATA\Programs\Akagi"
RequestExecutionLevel user
ShowInstDetails show
ShowUninstDetails show
SetCompressor /SOLID lzma

!define MUI_ABORTWARNING
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "English"

Section "Install Akagi and three analysis models" SEC_MAIN
  SetOutPath "$INSTDIR"
  File /r "dist\installer-stage\*.*"

  CreateDirectory "$SMPROGRAMS\Akagi"
  CreateShortCut "$SMPROGRAMS\Akagi\Akagi.lnk" "$INSTDIR\akagi.exe" "" "$INSTDIR\akagi.exe" 0 SW_SHOWNORMAL "" "$INSTDIR"
  CreateShortCut "$SMPROGRAMS\Akagi\Install or repair models.lnk" "$INSTDIR\Install-Models.cmd"
  CreateShortCut "$SMPROGRAMS\Akagi\Uninstall Akagi.lnk" "$INSTDIR\Uninstall.exe"
  WriteUninstaller "$INSTDIR\Uninstall.exe"

  DetailPrint "Installing Mortal, Mikiri, Java 21 and Epsilon 3P/4P runtimes and weights..."
  nsExec::ExecToLog '"$INSTDIR\runtime\python\x86_64-pc-windows-msvc\python.exe" "$INSTDIR\mjai_bot\ensemble\install_all.py"'
  Pop $0
  \${If} $0 != "0"
    MessageBox MB_ICONEXCLAMATION|MB_OK "Akagi was installed, but model installation did not complete (exit code: $0). You can retry from Start Menu > Akagi > Install or repair models."
  \${Else}
    MessageBox MB_ICONINFORMATION|MB_OK "Akagi and the three model runtimes were installed. Start Akagi from the Start Menu. Epsilon is intended for local self-play analysis."
  \${EndIf}
SectionEnd

Section "Uninstall"
  Delete "$SMPROGRAMS\Akagi\Akagi.lnk"
  Delete "$SMPROGRAMS\Akagi\Install or repair models.lnk"
  Delete "$SMPROGRAMS\Akagi\Uninstall Akagi.lnk"
  RMDir "$SMPROGRAMS\Akagi"
  Delete "$INSTDIR\akagi.exe"
  Delete "$INSTDIR\Uninstall.exe"
  Delete "$INSTDIR\Install-Models.cmd"
  Delete "$INSTDIR\LICENSE.txt"
  Delete "$INSTDIR\NOTICE"
  Delete "$INSTDIR\README.txt"
  RMDir /r "$INSTDIR\runtime"
  RMDir /r "$INSTDIR\mjai_bot\ensemble"
  RMDir "$INSTDIR\mjai_bot"
  RMDir "$INSTDIR"
SectionEnd
