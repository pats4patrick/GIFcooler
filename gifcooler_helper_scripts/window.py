"""The parts that open windows: the editor, the folder windows and the uninstaller."""
import os
import subprocess
import sys
import webbrowser

from gifcooler_helper_scripts.convert import CleanError
from gifcooler_helper_scripts.paths import uninstall_command

NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# Windows' own folder window, shown by PowerShell. The starting folder travels in a variable, never in the command
PICKER = """
Add-Type -AssemblyName System.Windows.Forms
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
$dialog = New-Object System.Windows.Forms.FolderBrowserDialog
$dialog.Description = 'Choose where GIFcooler keeps your GIFs'
$dialog.SelectedPath = $env:GIFCOOLER_START
if ($dialog.ShowDialog($owner) -eq 'OK') { [Console]::Out.Write($dialog.SelectedPath) }
"""


def open_app_window(url):
    """Opens the editor in its own app-style window (Edge or Chrome)."""
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    ]
    for browser in candidates:
        if os.path.exists(browser):
            try:
                # started outside the app folder, so an open browser never stops it being removed
                subprocess.Popen([browser, f"--app={url}", "--window-size=1280,900"], cwd=os.path.expanduser("~"))
                return True
            except OSError:
                continue
    return webbrowser.open(url)


def show_folder(folder):
    # the trailing slash means this can only ever open a folder, never run a program
    target = os.path.join(str(folder), "")
    if os.name == "nt":
        os.startfile(target)
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target])


def pick_folder(start):
    """(True, chosen path or "") from the system's folder window, or (False, "") if it cannot open."""
    powershell = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        result = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-STA", "-Command", PICKER], capture_output=True,
                                timeout=900, creationflags=NO_WINDOW, env=dict(os.environ, GIFCOOLER_START=str(start)))
    except (OSError, subprocess.TimeoutExpired):
        return False, ""
    if result.returncode != 0:
        return False, ""
    return True, result.stdout.decode("utf-8", "replace").strip()


def start_uninstall(script):
    """Starts uninstall.ps1. It does all the removing; the app deletes nothing."""
    if not script.is_file():
        raise CleanError(f"{script.name} is missing. Run install_click_here_setup.bat again, then retry")
    try:
        # from outside the app folder, which is about to be removed
        subprocess.Popen(uninstall_command(script), cwd=os.environ.get("SystemRoot"),
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError:
        raise CleanError("Windows would not start the uninstaller. Use Settings > Apps instead")
