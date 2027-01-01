"""Where your original files are kept, and how they are moved without risking other files.

The folder can be one you chose, full of your own files, so the rules are strict:
nothing is ever written over, and a file is only deleted or moved if it is still
exactly the one the app put there.
"""
import hashlib
import tempfile
from pathlib import Path

from gifcooler_helper_scripts import convert
from gifcooler_helper_scripts.convert import CleanError
from gifcooler_helper_scripts.paths import DATA_DIR, GALLERY_DIR, ORIGINALS_DIR, safe_name

ACCEPTED = convert.VIDEO_TYPES | convert.IMAGE_TYPES


def chosen_folder(config):
    """Where new originals go."""
    value = config.get("originals_folder")
    if isinstance(value, str) and value and Path(value).is_absolute():
        return Path(value)
    return ORIGINALS_DIR


def folder_of(entry):
    """Where this item's original was put. Items stay findable if the chosen folder changes."""
    value = entry.get("folder")
    if value is None:
        return ORIGINALS_DIR
    if isinstance(value, str) and Path(value).is_absolute():
        return Path(value)
    return None


def file_of(entry, stem, open_it=True):
    """The item's original, or None if there is none or this account cannot open it."""
    name = safe_name(entry.get("original"))
    folder = folder_of(entry)
    if not name or folder is None or Path(name).stem != stem or Path(name).suffix.lower() not in ACCEPTED:
        return None
    path = folder / name
    try:
        if not path.is_file():
            return None
        if folder != ORIGINALS_DIR and path.stat().st_size != entry.get("size"):
            return None  # some other file has this name now
        if open_it:
            with path.open("rb"):
                pass
        return path
    except OSError:
        return None


def fingerprint(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def is_ours(entry, path):
    return folder_of(entry) == ORIGINALS_DIR or fingerprint(path) == entry.get("sha256")


def create(folder, name, body):
    """Writes a new file. Raises FileExistsError instead of replacing anything."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    handle = path.open("xb")
    try:
        with handle:
            handle.write(body)
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return path


def record(entry, path):
    entry.update({"original": path.name, "size": path.stat().st_size, "sha256": fingerprint(path)})
    if path.parent == ORIGINALS_DIR:
        entry.pop("folder", None)
    else:
        entry["folder"] = str(path.parent)


def move(entry, path, folder, save_record):
    """Copy, check the copy, remember the new place, and only then remove the old one."""
    before = dict(entry)
    copy = None
    try:
        if not is_ours(entry, path):
            return False
        copy = create(folder, path.name, path.read_bytes())
        if fingerprint(copy) != fingerprint(path):
            copy.unlink()
            return False
        record(entry, copy)
        save_record()
    except OSError:
        entry.clear()
        entry.update(before)
        if copy is not None:
            copy.unlink(missing_ok=True)
        return False
    try:
        path.unlink()
    except OSError:
        pass  # the old copy stays behind, which loses nothing
    return True


def usable_folder(text):
    """The folder someone picked, created if needed and checked that it can be written to."""
    text = str(text or "").strip().strip('"')
    if not text or not Path(text).is_absolute():
        raise CleanError("type the full folder path, for example C:\\Users\\you\\Pictures\\GIFs")
    try:
        folder = Path(text).resolve()
        if folder == ORIGINALS_DIR.resolve():
            return ORIGINALS_DIR
        data = DATA_DIR.resolve()
        if folder == data or data in folder.parents:
            raise CleanError("choose a folder outside GIFcooler's own data folder")
        gallery = GALLERY_DIR.resolve()
        if folder == gallery or gallery in folder.parents:
            raise CleanError("gif_gallery holds the screen-ready copies. Choose a different folder for your originals")
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=folder):
            pass
    except (OSError, ValueError):
        raise CleanError("cannot save into that folder. Choose one you are allowed to write to")
    return folder
