"""Warnings about things that are broken but do not stop the app, and which of them were hidden."""
import json
import os
from pathlib import Path

from gifcooler_helper_scripts.paths import CONFIG_FILE, DISMISSED_FILE, META_FILE, ORIGINALS_DIR
from gifcooler_helper_scripts.settings import damaged_copies, read_config
from gifcooler_helper_scripts import originals

REMEMBERED = 500


def warning(text, *keys):
    """A warning without keys cannot be hidden."""
    return {"text": text, "keys": list(keys)}


def hidden_keys():
    try:
        keys = json.loads(DISMISSED_FILE.read_text(encoding="utf-8"))
        return [key for key in keys if isinstance(key, str)]
    except (OSError, ValueError, TypeError):
        return []


def save_hidden(keys):
    DISMISSED_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = DISMISSED_FILE.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(keys[-REMEMBERED:]), encoding="utf-8")
    os.replace(temp, DISMISSED_FILE)


def hide(keys):
    known = hidden_keys()
    save_hidden(known + [key for key in keys if isinstance(key, str) and key not in known])


def restore():
    save_hidden([])


def can_open(folder):
    try:
        with os.scandir(folder) as entries:
            next(entries, None)
        return True
    except OSError:
        return False


def named(names):
    shown = ", ".join(f"“{name}”" for name in names[:3])
    return shown if len(names) <= 3 else f"{shown} and {len(names) - 3} more"


def folder_warnings(config, meta, hidden):
    chosen = originals.chosen_folder(config)
    used = {originals.folder_of(entry) for entry in meta.values() if entry.get("original")}
    closed = {folder for folder in used | {chosen} if folder and folder != ORIGINALS_DIR and not can_open(folder)}
    found = []
    for folder in sorted(closed):
        effect = "add or re-crop GIFs" if folder == chosen else "re-crop the GIFs whose originals are there"
        found.append(warning(f"The GIF folder {folder} cannot be opened. Saved GIFs keep playing, but you cannot {effect}. "
                             "Reconnect that drive, or click Change folder under Settings.", f"folder:{folder}"))
    missing = {}
    for stem, entry in meta.items():
        folder = originals.folder_of(entry)
        if entry.get("original") and folder not in closed and originals.file_of(entry, stem, open_it=False) is None:
            missing[f"missing:{folder}/{entry['original']}"] = stem
    new = {key: stem for key, stem in missing.items() if key not in hidden} or missing
    if new:
        names = sorted(new.values())
        subject = f"The original file for {named(names)} is" if len(names) == 1 else f"The original files for {named(names)} are"
        found.append(warning(f"{subject} missing or changed, so re-cropping is off for {'it' if len(names) == 1 else 'them'}. "
                             "Saved GIFs still play. To re-crop, delete and add again.", *sorted(new)))
    return found


def current(config, meta, report, ffmpeg_found, hidden):
    found = []
    if not ffmpeg_found:
        found.append(warning("The video converter is missing, so GIFs cannot be added or changed. Saved GIFs keep playing. "
                             "Run install_click_here_setup.bat again."))
    for item in (report or {}).get("skipped") or []:
        name = Path(str(item.get("name"))).stem
        found.append(warning(f"“{name}” would not send to the screen, so it is skipped while your other GIFs keep playing. "
                             "Open it and press Save to try again, or delete it and add it again.",
                             f"skipped:{item.get('name')}:{item.get('stamp')}"))
    for name in (report or {}).get("unready") or []:
        found.append(warning(f"“{name}” in gif_gallery is not screen-ready, so it is not played. "
                             "Drag it into this window instead, then delete the one in gif_gallery.", f"unready:{name}"))
    found += folder_warnings(config, meta, hidden)
    if not config.get("screen_off_when_pc_off", True):
        found.append(warning("“Turn screen off when PC is off” is unticked, so the screen can stay lit after the PC shuts down. "
                             "Tick it under Settings if you do not want that.", "screen-stays-on"))
    if report and report.get("listening") is False:
        found.append(warning("The screen player cannot hear this window, so a saved GIF shows at the next timer change "
                             "instead of right away. Restarting the PC usually fixes it.", f"port:{config.get('port')}"))
    for copy in damaged_copies(CONFIG_FILE)[-1:]:
        found.append(warning("Your settings file could not be read, so normal settings were used. Check the timer and folder "
                             f"under Settings. Your old file is kept as {copy}", f"damaged:{copy.name}"))
    for copy in damaged_copies(META_FILE)[-1:]:
        found.append(warning("The record of your crop choices was damaged. Your GIFs are still here, but some choices may be "
                             f"back to normal. The old record is kept as {copy}", f"damaged:{copy.name}"))
    for key in read_config()[1]:
        found.append(warning(f"settings.json has a “{key}” value that cannot be used, so the normal one is used. "
                             f"Fix or remove it in {CONFIG_FILE}", f"setting:{key}"))
    return found
