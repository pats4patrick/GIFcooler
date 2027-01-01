"""Every folder and file location used by the app."""
import os
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
BASE = Path(os.environ.get("CPU_GIF_BASE") or APP_ROOT)


def data_folder(os_name=os.name, environ=os.environ, app_root=APP_ROOT):
    # On Windows the app folder is read-only and every user shares one library.
    # An install for one account (marked by just_me.txt) keeps its own instead.
    if os_name == "nt" and not environ.get("CPU_GIF_BASE"):
        if (app_root / "just_me.txt").is_file():
            return Path(environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "GIFcooler"
        return Path(environ.get("ProgramData") or r"C:\ProgramData") / "GIFcooler"
    return BASE / "data"


DATA_DIR = data_folder()
LIBRARY_DIR = DATA_DIR / "library"
ORIGINALS_DIR = LIBRARY_DIR / "originals"
# in the main GIFcooler folder, where it is easy to find
GALLERY_DIR = BASE / "gif_gallery"
WORK_DIR = DATA_DIR / "work"
LOG_DIR = DATA_DIR / "logs"
META_FILE = LIBRARY_DIR / "meta.json"
CONFIG_FILE = DATA_DIR / "settings.json"
STATE_FILE = DATA_DIR / "state.json"
STUDIO_LOG = LOG_DIR / "studio.log"
DISMISSED_FILE = DATA_DIR / "dismissed.json"
HELPERS = APP_ROOT / "gifcooler_helper_scripts"
APP_ICON = HELPERS / "icon.ico"
UNINSTALLER = HELPERS / "uninstall.ps1"


def is_just_me(app_root=APP_ROOT):
    """True for an install that belongs to one Windows account."""
    return (app_root / "just_me.txt").is_file()


def shared_install_exists(environ=os.environ):
    """True if GIFcooler is also installed for everyone on this PC."""
    folder = Path(environ.get("ProgramFiles") or r"C:\Program Files") / "GIFcooler"
    return (folder / ".venv" / "Scripts" / "pythonw.exe").is_file()


def uninstall_command(script):
    """PowerShell with no window of its own: the uninstaller asks its questions in pop-up boxes."""
    powershell = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return [str(powershell), "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", str(script)]


def safe_name(name):
    """The name if it is a plain file name that stays inside its folder, else None."""
    if not isinstance(name, str) or not name.rstrip(" .") or any(c in name for c in "/\\:\0"):
        return None
    return name if Path(name).name == name else None
