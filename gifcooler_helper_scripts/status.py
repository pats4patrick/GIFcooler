"""Tells the GIFcooler window and the clock icon how the player is doing, through status.json."""
import json
import logging
import os
import time

from gifcooler_helper_scripts import displays
from gifcooler_helper_scripts.paths import DATA_DIR

STATUS_FILE = DATA_DIR / "status.json"

# code: (state for the clock icon, where "ok" means fine, and the words it shows)
MESSAGES = {
    "starting": ("ok", "The screen player is starting."),
    "other_user": ("open_failed", "Another Windows account is using the screen. Yours takes over when they sign out."),
    "shared_install": ("open_failed", "GIFcooler is also installed for everyone, so this personal copy is not used. Uninstall it."),
    "playing": ("ok", "The screen is connected and working."),
    "no_gifs": ("ok", "The screen is connected. Add a GIF to get started."),
    "test_mode": ("ok", "Test mode is on, so nothing is sent to the screen."),
    "not_found": ("no_screen", "The screen was not found. Shut down the PC, check that the screen's USB cable is plugged in, then start it again. A different screen model may need other settings."),
    "disconnected": ("no_screen", "The screen was disconnected. Check its USB cable. GIFcooler keeps trying to reconnect."),
    "cannot_open": ("open_failed", "The screen is plugged in but GIFcooler cannot talk to it. Fully close the screen maker's own app (such as {maker_app}), including its icon near the clock, then restart the PC."),
    "missing_part": ("open_failed", "A part GIFcooler needs is missing. Run install_click_here_setup.bat again."),
    "upload_failed": ("upload_failed", "The GIF could not be sent to the screen. Fully close the screen maker's own app (such as {maker_app}), then restart the PC. If only one GIF fails, delete it and add it again."),
}

log = logging.getLogger("screen")


def write_status(code, **details):
    state, message = MESSAGES[code]
    message = message.replace("{maker_app}", displays.find().MAKER_APP)
    report = dict(details, state=state, code=code, message=message, time=int(time.time()))
    temp = STATUS_FILE.with_suffix(".tmp")
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(report), encoding="utf-8")
        # swapping in a finished file means the reader never sees half of one
        os.replace(temp, STATUS_FILE)
    except OSError as error:
        log.info("could not write the status file: %s", error)
