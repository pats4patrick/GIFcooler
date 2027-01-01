"""Default settings. Your own choices are saved in settings.json in the data folder."""
import json
import logging
import os
import shutil

from gifcooler_helper_scripts.paths import CONFIG_FILE

DEFAULTS = {
    "interval_minutes": 15,
    "screen_off_when_pc_off": True,
    "pan_seconds": 60,
    "fps": 20,
    "max_file_mb": 5,
    "upload_enabled": True,
    "originals_folder": "",
    "screen": "",
    "port": 47653,
}
LIMITS = {
    "interval_minutes": (0, 100000),
    "pan_seconds": (20, 300),
    "fps": (1, 60),
    "max_file_mb": (1, 100),
    "port": (1024, 65535),
}
YES_NO = {"true": True, "on": True, "1": True, "false": False, "off": False, "0": False}
KEPT_DAMAGED_COPIES = 3


def usable_value(key, value):
    """The value in the form the app expects, or None if it cannot be used."""
    if key in LIMITS:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        low, high = LIMITS[key]
        if isinstance(value, bool) or not low <= number <= high:
            return None
        return int(number) if number.is_integer() else number
    if isinstance(DEFAULTS.get(key), bool):
        return YES_NO.get(str(value).lower())
    if key in ("originals_folder", "screen"):
        return value if isinstance(value, str) else None
    return value


def keep_damaged_copy(path):
    """Sets aside a copy of a file that cannot be read, before anything writes over it."""
    try:
        copy = path.with_name(f"{path.stem}.damaged-{int(path.stat().st_mtime)}{path.suffix}")
        if not copy.exists():
            shutil.copyfile(path, copy)
            for old in damaged_copies(path)[:-KEPT_DAMAGED_COPIES]:
                old.unlink()
    except OSError as error:
        logging.getLogger("studio").warning("could not keep a copy of %s: %s", path, error)


def damaged_copies(path):
    return sorted(path.parent.glob(f"{path.stem}.damaged-*{path.suffix}"))


def read_config():
    """(settings, names of values in settings.json that could not be used)"""
    config = dict(DEFAULTS)
    ignored = []
    try:
        # utf-8-sig: Notepad may add an invisible mark at the start of the file
        saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
        if not isinstance(saved, dict):
            raise ValueError("not a list of settings")
    except OSError:
        return config, ignored
    except ValueError:
        keep_damaged_copy(CONFIG_FILE)
        return config, ignored
    for key, value in saved.items():
        good = usable_value(key, value)
        if good is None:
            ignored.append(key)
        else:
            config[key] = good
    return config, ignored


def load_config():
    return read_config()[0]


def save_config(changes):
    config = load_config()
    config.update(changes)
    CONFIG_FILE.parent.mkdir(parents=True, exist_ok=True)
    temp = CONFIG_FILE.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(config, indent=2))
    os.replace(temp, CONFIG_FILE)
