@echo off
if not exist "%~dp0gifcooler_helper_scripts\setup_window.ps1" (
  echo You opened install_click_here_setup.bat from inside the zip.
  echo Close this, right-click the zip, choose Extract All,
  echo then double-click install_click_here_setup.bat in the new folder.
  pause
  exit /b 1
)
rem first make sure Windows lets the setup script run at all: with -Check it ends with 42
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0gifcooler_helper_scripts\setup_window.ps1" -Check
if not "%errorlevel%"=="42" goto blocked
rem open the setup window with no black window behind it
start "" /d "%SystemRoot%" "%SystemRoot%\System32\conhost.exe" powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0gifcooler_helper_scripts\setup_window.ps1"
exit /b 0

:blocked
echo.
echo The installer could not run. Antivirus or a work or school policy may be blocking it.
echo  1. Right-click the zip you downloaded, choose Properties, tick Unblock, click OK,
echo     then extract it again and run install_click_here_setup.bat.
echo  2. Look in your antivirus for a blocked file and allow it.
echo  3. On a work or school PC, ask the person who manages it.
pause
