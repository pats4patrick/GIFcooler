"""Icon next to the clock that shows whether the screen player is working."""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from gifcooler_helper_scripts.paths import DATA_DIR, UNINSTALLER, uninstall_command

APP_DIR = Path(__file__).resolve().parents[1]
STATUS_FILE = DATA_DIR / "status.json"
ICON_FILE = Path(__file__).with_name("icon.ico")
STALE_SECONDS = 120
CHECK_SECONDS = 5
DOT_COLORS = {"ok": "#22c55e", "problem": "#f59e0b", "stopped": "#9ca3af"}


def read_status():
    """Returns (kind, text) where kind is ok, problem or stopped."""
    try:
        status = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
        age = time.time() - float(status["time"])
        state = status["state"]
    except (OSError, ValueError, KeyError, TypeError):
        return "stopped", "Screen player is not running"
    if age > STALE_SECONDS:
        return "stopped", "Screen player is not running"
    if state == "ok":
        return "ok", "Screen is running"
    return "problem", str(status.get("message") or "Something is wrong with the screen")


def draw_icon(kind):
    from PIL import Image, ImageDraw
    with Image.open(ICON_FILE) as icon:
        image = icon.convert("RGBA").resize((64, 64))
    draw = ImageDraw.Draw(image)
    draw.ellipse((36, 36, 63, 63), fill=DOT_COLORS[kind], outline="#ffffff", width=3)
    return image


def tooltip(text):
    # Windows cuts off tray tooltips, and longer ones raise an error
    return f"GIFcooler: {text}"[:127]


def open_app():
    subprocess.Popen([sys.executable, "-m", "gifcooler_helper_scripts.server"], cwd=APP_DIR)


def uninstall():
    # asks before removing anything, and for administrator rights only if it needs them
    subprocess.Popen(uninstall_command(UNINSTALLER), cwd=os.environ.get("SystemRoot"),
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def already_showing():
    # one icon per signed-in user
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW(None, False, "Local\\GIFcoolerTray")
    return ctypes.get_last_error() == 183


def main():
    if already_showing():
        return
    import pystray

    current = {"status": read_status()}
    stopping = threading.Event()

    def hide(icon):
        # pystray still calls the icon "visible" after stop(), so the watcher needs its own signal
        stopping.set()
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: current["status"][1][:60], None, enabled=False),
        pystray.MenuItem("Open GIFcooler", lambda icon, item: open_app(), default=True),
        pystray.MenuItem("Hide this icon (GIFs keep playing)", lambda icon, item: hide(icon)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Uninstall GIFcooler...", lambda icon, item: uninstall()),
    )
    kind, text = current["status"]
    tray = pystray.Icon("GIFcooler", draw_icon(kind), tooltip(text), menu)

    def watch(icon):
        icon.visible = True
        shown = current["status"]
        while not stopping.wait(CHECK_SECONDS):
            current["status"] = read_status()
            if current["status"] == shown:
                continue
            shown = current["status"]
            icon.icon = draw_icon(shown[0])
            icon.title = tooltip(shown[1])
            icon.update_menu()

    try:
        tray.run(setup=watch)
    finally:
        stopping.set()


if __name__ == "__main__":
    main()
