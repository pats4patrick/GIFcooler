@echo off
if not exist "%~dp0uninstall.ps1" (
  echo Please unzip first: right-click the zip, choose Extract All,
  echo then double-click Uninstall.bat in the new folder.
  pause
  exit /b 1
)
rem One line on purpose: this file may be deleted while it is running
cd /d "%SystemRoot%" & start "" "%SystemRoot%\System32\conhost.exe" powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0uninstall.ps1" & exit /b
