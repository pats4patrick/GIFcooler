"""Finds the plugged-in screens and picks the file in display_type for the one to use."""
import importlib
import pkgutil
import re

import display_type
from gifcooler_helper_scripts.settings import load_config

DEFAULT = "df_cooler_320"


def every():
    names = [module.name for module in pkgutil.iter_modules(display_type.__path__) if not module.name.startswith("_")]
    names.sort(key=lambda name: (name != DEFAULT, name))
    return [importlib.import_module(f"display_type.{name}") for name in names]


def screens():
    """Every supported screen that is plugged in, one entry each."""
    import hid
    found = []
    for driver in every():
        entries = hid.enumerate(driver.VENDOR_ID, driver.PRODUCT_ID)
        # one screen can show up several times, once for each of its USB channels
        first_channel = [entry for entry in entries if entry.get("interface_number", -1) <= 0]
        seen = {}
        for entry in first_channel or entries:
            path = entry.get("path", b"")
            where = re.sub(r"&col\d+|&\d{4}(?=#\{)", "", path.decode(errors="replace").lower())
            seen.setdefault(entry.get("serial_number") or where, path)
        name = getattr(driver, "NAME", driver.__name__.rsplit(".", 1)[-1])
        for number, (key, path) in enumerate(sorted(seen.items()), 1):
            label = f"{name} #{number}" if len(seen) > 1 else name
            found.append({"id": f"{driver.__name__}|{key}", "label": label, "driver": driver, "path": path})
    return found


def pick(chosen):
    """(driver, USB path) for the chosen screen. The path is None when there was no choice to make."""
    try:
        found = screens()
    except Exception:
        # the player reports a missing or broken USB part itself
        found = []
    for screen in found:
        if screen["id"] == chosen:
            return screen["driver"], screen["path"]
    return (found[0]["driver"] if found else every()[0]), None


def find():
    """The driver for the chosen or plugged-in screen, or the normal one if none can be seen."""
    return pick(load_config()["screen"])[0]
