"""Your GIF library: adding, cropping, saving and deleting."""
import json
import logging
import os
import shutil
import re
import threading
import time
from pathlib import Path

from gifcooler_helper_scripts import convert, displays
from gifcooler_helper_scripts.convert import CleanError
from gifcooler_helper_scripts.photo import HEIF_TYPES, from_heif, is_heif, upright
from gifcooler_helper_scripts.webp import webp_is_animated, webp_to_gif
from gifcooler_helper_scripts.paths import LIBRARY_DIR, META_FILE, ORIGINALS_DIR, GALLERY_DIR, STATE_FILE, UNINSTALLER, WORK_DIR, safe_name
from gifcooler_helper_scripts.runner_signal import notify_runner
from gifcooler_helper_scripts.settings import keep_damaged_copy, load_config, save_config
from gifcooler_helper_scripts import health, notices, originals, window

log = logging.getLogger("studio")

STILL_TYPES = convert.IMAGE_TYPES
ACCEPTED = originals.ACCEPTED
OUTPUT_TYPES = {".mp4", ".jpg", ".jpeg", ".png"}


def clean_stem(name):
    stem = re.sub(r"[^\w\- ]", "_", Path(name).stem).strip(" _.")[:60]
    return stem or "gif"


def check_id(stem):
    if safe_name(stem) is None:
        raise CleanError("that item name is not valid. Close this window and open GIFcooler again")


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def is_position(value):
    if isinstance(value, dict):
        return all(is_number(value.get(key)) for key in ("nx", "ny", "ns"))
    return value in ("pan", "fit") or (is_number(value) and 0 <= value <= 100)


# what each detail of an item must look like to be used
DETAILS = {
    "original": lambda value: isinstance(value, str),
    "folder": lambda value: isinstance(value, str),
    "sha256": lambda value: isinstance(value, str),
    "size": is_number,
    "added": is_number,
    "seconds": lambda value: is_number(value) and 0 < value < 10000,
    "position": is_position,
    "bgmode": lambda value: value in ("none", "solid", "rainbow"),
    "bgcolor": lambda value: isinstance(value, str) and bool(re.fullmatch(r"#[0-9a-fA-F]{6}", value)),
    "start": lambda value: is_number(value) and value >= 0,
    "length": lambda value: is_number(value) and value > 0,
    "smaller": lambda value: value in ("quality", "length"),
}


def recovered_originals():
    """When the record is damaged, the files in the app's own folder still say what belongs to what."""
    found = {}
    if ORIGINALS_DIR.is_dir():
        for path in ORIGINALS_DIR.iterdir():
            if path.suffix.lower() in ACCEPTED and path.is_file():
                found[path.stem] = {"original": path.name, "size": path.stat().st_size, "added": path.stat().st_mtime}
    return found


def read_meta():
    # meta.json is shared by every Windows user, so anything that does not look right is left out
    try:
        meta = json.loads(META_FILE.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("not a list of items")
    except FileNotFoundError:
        return {}
    except ValueError:
        keep_damaged_copy(META_FILE)
        return recovered_originals()
    good = {}
    lost = None
    for stem, entry in meta.items():
        if not safe_name(stem):
            continue
        if not isinstance(entry, dict):
            keep_damaged_copy(META_FILE)
            lost = recovered_originals() if lost is None else lost
            if stem not in lost:
                continue
            entry = lost[stem]
        good[stem] = {key: value for key, value in entry.items() if key not in DETAILS or DETAILS[key](value)}
    return good


def write_meta(meta):
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    temp = META_FILE.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(meta, indent=1))
    os.replace(temp, META_FILE)


def output_file_for(stem):
    for suffix in (".mp4", ".jpg", ".jpeg", ".png"):
        candidate = GALLERY_DIR / (stem + suffix)
        if candidate.exists():
            return candidate
    return None


def sentence(error):
    text = str(error).strip()
    return text[:1].upper() + text[1:].rstrip(".") + "."


def playing_name():
    try:
        return json.loads(STATE_FILE.read_text()).get("last")
    except Exception:
        return None


class Studio:
    def __init__(self):
        self.config = load_config()
        self.ffmpeg = convert.resolve_ffmpeg()
        self.lock = threading.Lock()
        self.last_ping = time.time()
        self.seen_ping = False
        self.quitting = False
        self.ffmpeg_found = shutil.which(self.ffmpeg) is not None
        for folder in (GALLERY_DIR, WORK_DIR, LIBRARY_DIR, ORIGINALS_DIR):  # your chosen folder is made when needed
            folder.mkdir(parents=True, exist_ok=True)

    def notify(self, message):
        return notify_runner(message, int(self.config.get("port", 47653)))

    def send_to_screen(self, name):
        """True only if the player got the message and the screen was not in trouble."""
        delivered = self.notify(f"play {name}")
        report = health.read_report()
        return delivered and (report is None or report["code"] in ("playing", "starting", "no_gifs"))

    def screens(self):
        try:
            found = displays.screens()
        except Exception:
            found = []
        chosen = load_config()["screen"]
        ids = [screen["id"] for screen in found]
        return {"screens": [{"id": screen["id"], "label": screen["label"]} for screen in found],
                "chosen": chosen if chosen in ids else (ids[0] if ids else "")}

    def set_screen(self, screen_id):
        with self.lock:
            if screen_id not in [screen["id"] for screen in self.screens()["screens"]]:
                raise CleanError("that screen is not plugged in any more")
            save_config({"screen": screen_id})
            self.config["screen"] = screen_id
        self.notify("screen")
        return {"ok": True}

    def status(self):
        report = health.read_report()
        hidden = set(notices.hidden_keys())
        meta = self.visible_meta()
        warnings = notices.current(self.config, meta, report, self.ffmpeg_found, hidden)
        showing = [item for item in warnings if not item["keys"] or not hidden.issuperset(item["keys"])]
        screen = health.screen_status(report)
        if screen["code"] == "no_gifs" and meta:
            screen.update(title="Screen connected, nothing playing yet", advice="Pick a GIF and press Save and show on screen.")
        return {"screen": screen, "playing": playing_name(), "gallery": self.gallery_signature(meta),
                "warnings": showing, "hidden": len(warnings) - len(showing)}

    def hide_warnings(self, keys):
        with self.lock:
            notices.hide(keys)
        return {"ok": True}

    def restore_warnings(self):
        with self.lock:
            notices.restore()
        return {"ok": True}

    def original_path(self, meta, stem):
        return originals.file_of(meta.get(stem) or {}, stem)

    def original_named(self, name):
        stem = Path(name).stem
        path = self.original_path(read_meta(), stem)
        return path if path is not None and path.name == name else None

    def adopt(self, stem, out):
        """Keeps a copy of a finished file that has no original, so it can still be re-cropped."""
        with self.lock:
            meta = read_meta()
            entry = meta.setdefault(stem, {})
            if entry.get("original"):
                return originals.file_of(entry, stem)
            try:
                copy = originals.create(originals.chosen_folder(self.config), out.name, out.read_bytes())
            except OSError:
                return None
            originals.record(entry, copy)
            entry.setdefault("added", out.stat().st_mtime)
            write_meta(meta)
            return copy

    def visible_meta(self):
        """The record of added GIFs, without the ones since deleted from the folder."""
        meta = read_meta()
        # a "position" means it was saved once, so no screen file now means someone deleted it
        return {stem: entry for stem, entry in meta.items()
                if "position" not in entry or output_file_for(stem)}

    def gallery_signature(self, meta):
        """Changes when a GIF appears or disappears, so the window knows to redraw its list."""
        try:
            files = {path.stem for path in GALLERY_DIR.iterdir() if path.suffix.lower() in OUTPUT_TYPES}
        except OSError:
            files = set()
        return "|".join(sorted(files | set(meta)))

    def list_items(self):
        meta = self.visible_meta()
        ids = {}
        for path in GALLERY_DIR.iterdir():
            try:
                if path.is_file() and path.suffix.lower() in OUTPUT_TYPES:
                    ids[path.stem] = path.stat().st_mtime
            except OSError as error:
                log.warning("could not look at %s: %s", path, error)
        for stem, entry in meta.items():
            ids.setdefault(stem, entry.get("added", 0))
        current = playing_name()
        items = []
        for stem, stamp in sorted(ids.items(), key=lambda pair: -pair[1]):
            out = output_file_for(stem)
            original = self.original_path(meta, stem)
            if out:
                kind = "video" if out.suffix.lower() == ".mp4" else "image"
                url = f"/media/output/{out.name}?v={int(out.stat().st_mtime)}"
            else:
                kind, url = self.unsaved_thumbnail(original, stem)
            items.append({
                "id": stem,
                "saved": out is not None,
                "hasOriginal": original is not None,
                "kind": kind,
                "url": url,
                "playing": bool(out and current == out.name),
            })
        return items

    def unsaved_thumbnail(self, original, stem):
        """(kind, address) of a picture for a GIF that has not been saved yet."""
        if original is None:
            return "image", None
        suffix = original.suffix.lower()
        if suffix in STILL_TYPES or suffix == ".gif":
            return "image", f"/media/original/{original.name}"
        preview = LIBRARY_DIR / f"preview_{stem}.mp4"
        if preview.exists():
            return "video", f"/media/preview/{preview.name}"
        if suffix in (".mp4", ".webm"):
            return "video", f"/media/original/{original.name}"
        return "image", None

    def item(self, stem):
        check_id(stem)
        meta = read_meta()
        entry = meta.get(stem, {})
        out = output_file_for(stem)
        original = self.original_path(meta, stem)
        problem = None
        if original is None and entry.get("original"):
            folder = originals.folder_of(entry) or "another folder"
            problem = (f"The original is kept in {folder}. This Windows account cannot open it, "
                       "or the file was moved or changed, so it cannot be re-cropped here.")
        elif original is None and out is not None:
            original = self.adopt(stem, out)
        data = {"id": stem, "saved": out is not None, "hasOriginal": original is not None,
                "outputUrl": f"/media/output/{out.name}?v={int(out.stat().st_mtime)}" if out else None,
                "outputKind": "image" if out and out.suffix.lower() != ".mp4" else "video"}
        if original is None:
            data["problem"] = problem
            return data
        try:
            info = convert.describe(self.ffmpeg, original)
            if not info["has_video"] or not info["width"]:
                raise CleanError("the original file for this one looks damaged. Delete it and add it again to re-crop it")
            src, kind = self.editor_source(original, stem, info)
        except CleanError as error:
            # one bad file must not stop the rest of the library from working
            data.update({"hasOriginal": False, "previewFailed": True, "problem": sentence(error)})
            return data
        suffix = original.suffix.lower()
        position = entry.get("position")
        if position is None:
            position = 50
        mode = position if position in ("pan", "fit") else "crop"
        box = position if isinstance(position, dict) else None
        data.update({
            "transparent": convert.has_transparency(self.ffmpeg, original),
            "bgmode": entry.get("bgmode"), "bgcolor": entry.get("bgcolor"),
            "w": info["width"], "h": info["height"], "src": src, "kind": kind,
            "still": suffix in STILL_TYPES, "mode": mode,
            "position": 50 if (mode != "crop" or box) else int(position), "box": box,
            "seconds": int(entry.get("seconds", self.config.get("pan_seconds", 60))),
            "duration": 0 if suffix in STILL_TYPES else info["duration"] or 0, "maxSeconds": convert.MAX_SECONDS,
            "start": entry.get("start", 0), "length": entry.get("length", convert.MAX_SECONDS),
            "smaller": entry.get("smaller", "quality"), "maxMb": int(self.config["max_file_mb"]),
            "trimLimit": convert.PREVIEW_SECONDS,
        })
        return data

    def editor_source(self, original, stem, info):
        """The address and kind of what the editor shows for this original."""
        suffix = original.suffix.lower()
        # a moving GIF is edited as a video, because a GIF picture cannot be jumped around in for trimming
        if suffix == ".gif" and (info["duration"] or 0) > convert.MIN_TRIM_SECONDS:
            see_through = convert.has_transparency(self.ffmpeg, original)
            preview = LIBRARY_DIR / f"preview_{stem}.{'webm' if see_through else 'mp4'}"
            try:
                if not preview.exists() or preview.stat().st_mtime < original.stat().st_mtime:
                    convert.make_preview(self.ffmpeg, original, preview)
            except CleanError:
                return f"/media/original/{original.name}", "image"  # still editable, just without the trimmer
            return f"/media/preview/{preview.name}?v={int(preview.stat().st_mtime)}", "video"
        if suffix in STILL_TYPES or suffix == ".gif":
            return f"/media/original/{original.name}", "image"
        if convert.browser_plays(info, suffix):
            return f"/media/original/{original.name}", "video"
        preview = LIBRARY_DIR / f"preview_{stem}.mp4"
        if not preview.exists() or preview.stat().st_mtime < original.stat().st_mtime:
            convert.make_preview(self.ffmpeg, original, preview)
        return f"/media/preview/{preview.name}?v={int(preview.stat().st_mtime)}", "video"

    def add(self, filename, body):
        suffix = Path(filename).suffix.lower()
        if suffix not in ACCEPTED | HEIF_TYPES:
            names = ", ".join(sorted(ending[1:].upper() for ending in ACCEPTED | HEIF_TYPES))
            kind = f" ({suffix})" if suffix else ""
            raise CleanError(f"this file type{kind} is not supported. You can use: {names}. To add another type, "
                             "see the notes at the top of gifcooler_helper_scripts\\convert.py")
        if not body:
            raise CleanError("the file is empty. Wait for it to finish copying, then add it again")
        if len(body) > convert.MAX_INPUT_MB * 1024 * 1024:
            raise convert.too_large()
        if suffix in HEIF_TYPES or (suffix in STILL_TYPES and is_heif(body)):
            body, suffix = from_heif(body)
        if suffix == ".webp" and webp_is_animated(body):
            body = webp_to_gif(body)
            suffix = ".gif"
        if suffix in STILL_TYPES:
            body = upright(body)
        with self.lock:
            meta = read_meta()
            folder = originals.chosen_folder(self.config)
            try:
                folder.mkdir(parents=True, exist_ok=True)
                # Windows treats "Cat" and "cat" as the same file, so compare without case
                taken = {name.lower() for name in meta}
                taken |= {path.stem.lower() for place in (GALLERY_DIR, folder) for path in place.iterdir()}
                stem = clean_stem(filename)
                unique = stem
                counter = 2
                while unique.lower() in taken:
                    unique = f"{stem} {counter}"
                    counter += 1
                stored = originals.create(folder, f"{unique}{suffix}", body)
            except OSError:
                raise CleanError(f"cannot save into {folder}. Click 'Change folder' and pick one you can open")
            try:
                readable = convert.describe(self.ffmpeg, stored)["has_video"]
            except CleanError:
                stored.unlink()
                raise
            if not readable:
                stored.unlink()
                raise CleanError("this is not a readable GIF, image or video. It may be damaged, so try another copy of it")
            meta[unique] = {"added": time.time()}
            originals.record(meta[unique], stored)
            write_meta(meta)
        return unique

    def save(self, stem, mode, position, seconds, bgmode="none", bgcolor="#000000", box=None, start=0, length=None, smaller="quality"):
        check_id(stem)
        with self.lock:
            meta = read_meta()
            original = self.original_path(meta, stem)
            if original is None:
                raise CleanError("the original for this item cannot be opened, so it cannot be re-cropped. Delete it and add the file again")
            suffix = original.suffix.lower()
            final = GALLERY_DIR / (stem + (".jpg" if suffix in convert.IMAGE_TYPES else ".mp4"))
            if mode in ("pan", "fit"):
                choice = mode
            elif isinstance(box, dict):
                choice = {key: max(0.0, min(1.0, float(box[key]))) for key in ("nx", "ny", "ns")}
            else:
                choice = max(0, min(100, int(position)))
            seconds = max(20, min(300, int(seconds)))
            config = dict(self.config, pan_seconds=seconds)
            background = None
            if bgmode == "rainbow":
                background = "rainbow"
            elif bgmode == "solid" and re.fullmatch(r"#[0-9a-fA-F]{6}", bgcolor or ""):
                background = bgcolor
            old = output_file_for(stem)
            start = max(0.0, float(start or 0))
            length = max(1.0, min(float(length or convert.MAX_SECONDS), convert.MAX_SECONDS))
            target, notes, info = convert.clean_one(self.ffmpeg, original, final, config, choice, background, start, length, smaller)
            try:
                os.replace(target, final)
            except OSError:
                shutil.move(str(target), str(final))  # the folders can be on different drives
            if old is not None and old != final and old.exists():
                old.unlink()
            entry = meta.setdefault(stem, {})
            entry.update({"position": choice, "seconds": seconds, "bgmode": bgmode, "bgcolor": bgcolor, "start": start, "length": length, "smaller": smaller})
            write_meta(meta)
        return {"shown": self.send_to_screen(final.name), "notes": notes}

    def get_settings(self):
        return {"interval_minutes": int(float(self.config.get("interval_minutes", 15))), "screen_off_when_pc_off": bool(self.config.get("screen_off_when_pc_off", True))}

    def set_settings(self, minutes, screen_off=None):
        minutes = max(0, int(minutes))
        changes = {"interval_minutes": minutes}
        if screen_off is not None:
            changes["screen_off_when_pc_off"] = bool(screen_off)
        with self.lock:
            save_config(changes)
            self.config.update(changes)
        self.notify(f"interval {minutes}")
        if screen_off is not None:
            self.notify(f"screenoff {1 if screen_off else 0}")
        return {"ok": True}

    def show(self, stem):
        check_id(stem)
        out = output_file_for(stem)
        if out is None:
            raise CleanError("this one is not saved yet. Press Save first")
        if convert.screen_problem(self.ffmpeg, out, displays.find().SIZE, int(self.config["max_file_mb"]) * 1024 * 1024):
            raise CleanError("this one is not screen-ready yet. Open it and press Save first")
        return {"shown": self.send_to_screen(out.name)}

    def delete(self, stem):
        check_id(stem)
        kept = None
        with self.lock:
            meta = read_meta()
            entry = meta.get(stem) or {}
            original = self.original_path(meta, stem)
            for path in (output_file_for(stem), LIBRARY_DIR / f"preview_{stem}.mp4", LIBRARY_DIR / f"preview_{stem}.webm",
                         LIBRARY_DIR / f"preview_{stem}.png"):
                if path is not None and path.exists():
                    path.unlink()
            if entry.get("original"):
                removed = False
                if original is not None:
                    try:
                        if originals.is_ours(entry, original):
                            original.unlink()
                            removed = True
                    except OSError:
                        pass
                if not removed and originals.folder_of(entry) != ORIGINALS_DIR:
                    kept = (f"Removed from GIFcooler. Nothing was deleted in {originals.folder_of(entry)}, "
                            "because the original there could not be opened or has changed.")
            meta.pop(stem, None)
            write_meta(meta)
        self.notify("refresh")
        return {"ok": True, "kept": kept}

    def folder_info(self):
        return {"path": str(originals.chosen_folder(self.config))}

    def open_folder(self):
        folder = originals.chosen_folder(self.config)
        try:
            if folder == ORIGINALS_DIR:
                folder.mkdir(parents=True, exist_ok=True)
            if not folder.is_dir():
                raise CleanError(f"cannot find or open {folder}. Reconnect that drive, or click Change folder")
            window.show_folder(folder)
        except OSError:
            raise CleanError(f"cannot find or open {folder}. Reconnect that drive, or click Change folder")
        return {"ok": True}

    def open_gallery(self):
        try:
            GALLERY_DIR.mkdir(parents=True, exist_ok=True)
            window.show_folder(GALLERY_DIR)
        except OSError:
            raise CleanError(f"cannot open {GALLERY_DIR}. Run install_click_here_setup.bat again")
        return {"ok": True}

    def pick_folder(self):
        available, path = window.pick_folder(originals.chosen_folder(self.config))
        return {"available": available, "path": path}

    def set_folder(self, text):
        folder = originals.usable_folder(text)
        moved = stayed = 0
        with self.lock:
            meta = read_meta()
            for stem, entry in meta.items():
                if not entry.get("original"):
                    continue
                old = originals.file_of(entry, stem)
                if old is not None and old.parent.samefile(folder):
                    continue
                if old is not None and originals.move(entry, old, folder, lambda: write_meta(meta)):
                    moved += 1
                else:
                    stayed += 1
            changes = {"originals_folder": "" if folder == ORIGINALS_DIR else str(folder)}
            save_config(changes)
            self.config.update(changes)
        message = f"Folder changed. Originals moved: {moved}."
        if stayed:
            message += f" Left where they were: {stayed}."
        return dict(self.folder_info(), message=message)

    def uninstall(self):
        window.start_uninstall(UNINSTALLER)
        self.quitting = True  # the server then closes, so it holds no files open
        return {"ok": True}
