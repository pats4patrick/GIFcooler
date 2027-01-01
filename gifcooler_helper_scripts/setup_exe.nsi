; Builds GIFcooler_Setup.exe: one file to double-click, nothing to unzip.
; It unpacks the setup files into Temp and opens the same setup window as the .bat.
; Build with NSIS:  makensis -DSTAGE=<unzipped GIFcooler folder> -DOUT=<exe to write> setup_exe.nsi
Unicode true
Name "GIFcooler"
OutFile "${OUT}"
Icon "icon.ico"
RequestExecutionLevel user
SilentInstall silent
SetCompressor /SOLID lzma

; this stub is 32-bit: Sysnative reaches the real 64-bit PowerShell
!define PS "$WINDIR\Sysnative\WindowsPowerShell\v1.0\powershell.exe"
!define SETUP "$TEMP\GIFcooler_setup\gifcooler_helper_scripts\setup_window.ps1"

Section
  RMDir /r "$TEMP\GIFcooler_setup"
  SetOutPath "$TEMP\GIFcooler_setup"
  File /r "${STAGE}/*"
  SetOutPath "$WINDIR"

  ; with -Check the script ends with 42 when Windows lets it run
  nsExec::Exec '"${PS}" -NoProfile -ExecutionPolicy Bypass -File "${SETUP}" -Check'
  Pop $0
  StrCmp $0 "42" run
    MessageBox MB_ICONEXCLAMATION "Setup could not run. Antivirus or a work or school policy may be blocking it."
    Quit
  run:
  ; conhost keeps a black window from showing behind setup
  Exec '"$WINDIR\Sysnative\conhost.exe" powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "${SETUP}" -SetupExe "$EXEPATH"'
SectionEnd
