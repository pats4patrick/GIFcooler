"""The screen's status in words anyone can act on."""
import csv
import fnmatch
import json
import os
import subprocess
import time
from pathlib import Path

from gifcooler_helper_scripts import displays
from gifcooler_helper_scripts.paths import CONFIG_FILE
from gifcooler_helper_scripts.status import STATUS_FILE

STALE_SECONDS = 120  # the player can be busy sending a large file
NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# code: (colour, short text, what to do next)
LOOKS = {
    "starting": ("info", "Connecting to the screen...", ""),
    "playing": ("good", "Screen connected and playing", ""),
    "no_gifs": ("good", "Screen connected, no GIFs yet", "Add a GIF to get started."),
    "test_mode": ("warn", "Test mode: nothing is sent to the screen", f"To turn it off, set upload_enabled to true in {CONFIG_FILE}, then restart the PC."),
    "other_user": ("warn", "Another Windows account is using the screen", "Yours takes over when they sign out."),
    "shared_install": ("warn", "GIFcooler is also installed for everyone", "This personal copy is not used. Uninstall it from Settings > Apps > GIFcooler (just me)."),
    "not_found": ("bad", "Screen not found", "Shut down the PC, check the screen's USB cable, then start it again. A different screen model may need other settings."),
    "disconnected": ("bad", "Screen disconnected, trying again", "Check the USB cable. It reconnects by itself; if it has not after a minute, restart the PC."),
    "cannot_open": ("bad", "Cannot connect to the screen", "Close the screen maker's own app (such as {maker_app}), including its icon near the clock, then restart the PC."),
    "missing_part": ("bad", "A part GIFcooler needs is missing", "Run install_click_here_setup.bat again."),
    "upload_failed": ("bad", "Cannot send GIFs to the screen", "Close the screen maker's own app (such as {maker_app}), then restart the PC. If only one GIF fails, delete it and add it again."),
    "not_running": ("bad", "The screen player is not running", "Restart the PC. If this stays, check Task Manager > Startup apps, or run install_click_here_setup.bat again."),
    "vendor": ("bad", "{maker_app} is running", "It will fight for the screen. Close it (also check the icons near the clock), or run install_click_here_setup.bat again."),
}


def read_report():
    """The background player's last report, or None if it is missing or old."""
    try:
        report = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        state = report["state"]
        fresh = abs(time.time() - float(report["time"])) <= STALE_SECONDS
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not fresh:
        return None
    if report.get("code") not in LOOKS:
        report["code"] = "playing" if state == "ok" else "upload_failed"
    return report


def vendor_running():
    """True when the screen maker's own software is running. Only looks, never closes it."""
    if os.name != "nt":
        return False
    tasklist = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe")
    try:
        result = subprocess.run([tasklist, "/FO", "CSV", "/NH"], capture_output=True, timeout=15, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    rows = csv.reader(result.stdout.decode(errors="replace").splitlines())
    return any(row and fnmatch.fnmatch(row[0].lower(), displays.find().MAKER_APP_PROGRAM) for row in rows)


def screen_status(report):
    code = report["code"] if report else "not_running"
    level, title, advice = LOOKS[code]
    if code == "playing" and isinstance(report.get("playing"), str):
        title = f"Screen connected. Playing: {Path(report['playing']).stem}"
    if vendor_running() and code != "test_mode":
        if code in ("not_found", "disconnected", "missing_part", "not_running"):
            advice += " {maker_app} is also running, so close it too."
        else:
            code = "vendor"
            level, title, advice = LOOKS[code]
    maker_app = displays.find().MAKER_APP
    title, advice = (text.replace("{maker_app}", maker_app) for text in (title, advice))
    return {"code": code, "level": level, "title": title, "advice": advice}
