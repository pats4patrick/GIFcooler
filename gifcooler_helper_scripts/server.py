"""Runs the editor window: a small web server that only this PC can reach."""
import ctypes
import errno
import json
import logging
import mimetypes
import os
import secrets
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from gifcooler_helper_scripts.convert import CleanError
from gifcooler_helper_scripts.paths import APP_ICON, LIBRARY_DIR, LOG_DIR, GALLERY_DIR, STUDIO_LOG, safe_name
from gifcooler_helper_scripts.library import Studio
from gifcooler_helper_scripts.window import open_app_window

WEB_DIR = Path(__file__).resolve().parent
WEB_FILES = ("app.js", "style.css")
# the page may only load things from this app, never from the internet
PAGE_RULES = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}

# minimised or hidden windows may only ping once a minute, so wait well past that
IDLE_SECONDS = 150

mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("video/webm", ".webm")


log = logging.getLogger("studio")


def setup_logging():
    """Technical details go to a small log file, never to the window."""
    if log.handlers:
        return
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(STUDIO_LOG, maxBytes=200_000, backupCount=1, encoding="utf-8", delay=True)
    except OSError:
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)


def plain_words(error):
    log.error("request failed", exc_info=error)
    if isinstance(error, PermissionError):
        return "Windows would not let GIFcooler open or save a file. Close other programs using it, or run install_click_here_setup.bat again"
    if isinstance(error, OSError) and error.errno == errno.ENOSPC:
        return "the disk is full. Free up some space and try again"
    return f"something unexpected went wrong. Try again, or close GIFcooler and open it again. Details are saved in {STUDIO_LOG}"


def make_handler(studio, base):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body=b"", ctype="application/json", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            for key, value in (extra or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def json(self, value, code=200):
            self.reply(code, json.dumps(value).encode())

        def serve_file(self, path):
            if not path.is_file():
                return self.reply(404)
            body = path.read_bytes()
            ctype = mimetypes.guess_type(str(path))[0] or "application/octet-stream"
            rng = self.headers.get("Range")
            if rng and rng.startswith("bytes="):
                start, _, end = rng[6:].partition("-")
                start = int(start or 0)
                end = int(end) if end else len(body) - 1
                chunk = body[start:end + 1]
                return self.reply(206, chunk, ctype, {"Content-Range": f"bytes {start}-{start + len(chunk) - 1}/{len(body)}",
                                                      "Accept-Ranges": "bytes"})
            self.reply(200, body, ctype, {"Accept-Ranges": "bytes"})

        def route(self):
            parsed = urlparse(self.path)
            if not parsed.path.startswith(base):
                return None, None
            return parsed.path[len(base):] or "/", parse_qs(parsed.query)

        def do_GET(self):
            path, query = self.route()
            if path is None:
                return self.reply(404)
            try:
                if path == "/":
                    page = (WEB_DIR / "index.html").read_text(encoding="utf-8").replace("__BASE__", base).encode()
                    return self.reply(200, page, "text/html; charset=utf-8", PAGE_RULES)
                if path == "/icon.ico":
                    return self.serve_file(APP_ICON)
                if path.startswith("/web/"):
                    name = path[len("/web/"):]
                    return self.serve_file(WEB_DIR / name) if name in WEB_FILES else self.reply(404)
                if path == "/api/settings":
                    return self.json(studio.get_settings())
                if path == "/api/library":
                    return self.json({"items": studio.list_items()})
                if path == "/api/item":
                    return self.json(studio.item(query["id"][0]))
                if path == "/api/status":
                    return self.json(studio.status())
                if path == "/api/screens":
                    return self.json(studio.screens())
                if path == "/api/folder":
                    return self.json(studio.folder_info())
                if path.startswith("/media/original/"):
                    name = safe_name(unquote(path[len("/media/original/"):]))
                    original = studio.original_named(name) if name else None
                    return self.serve_file(original) if original else self.reply(404)
                for prefix, folder in (("/media/output/", GALLERY_DIR), ("/media/preview/", LIBRARY_DIR)):
                    if path.startswith(prefix):
                        name = safe_name(unquote(path[len(prefix):]))
                        return self.serve_file(folder / name) if name else self.reply(404)
            except CleanError as error:
                return self.json({"error": str(error)}, 400)
            except Exception as error:
                return self.json({"error": plain_words(error)}, 500)
            self.reply(404)

        def do_POST(self):
            path, query = self.route()
            if path is None:
                return self.reply(404)
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b""
            try:
                if path == "/api/ping":
                    studio.last_ping = time.time()
                    studio.seen_ping = True
                    return self.json({"ok": True})
                if path == "/api/add":
                    return self.json({"id": studio.add(unquote(query["name"][0]), raw)})
                payload = json.loads(raw or b"{}")
                if path == "/api/save":
                    return self.json(studio.save(payload["id"], payload.get("mode", "crop"), payload.get("position", 50), payload.get("seconds", 60), payload.get("bgmode", "none"), payload.get("bgcolor", "#000000"), payload.get("box"), payload.get("start", 0), payload.get("length"), payload.get("smaller", "quality")))
                if path == "/api/settings":
                    return self.json(studio.set_settings(payload["interval_minutes"], payload.get("screen_off_when_pc_off")))
                if path == "/api/warnings/hide":
                    return self.json(studio.hide_warnings(payload["keys"]))
                if path == "/api/warnings/restore":
                    return self.json(studio.restore_warnings())
                if path == "/api/uninstall":
                    return self.json(studio.uninstall())
                if path == "/api/screen":
                    return self.json(studio.set_screen(payload["id"]))
                if path == "/api/show":
                    return self.json(studio.show(payload["id"]))
                if path == "/api/delete":
                    return self.json(studio.delete(payload["id"]))
                if path == "/api/folder":
                    return self.json(studio.set_folder(payload["path"]))
                if path == "/api/folder/pick":
                    return self.json(studio.pick_folder())
                if path == "/api/gallery/open":
                    return self.json(studio.open_gallery())
                if path == "/api/folder/open":
                    return self.json(studio.open_folder())
            except CleanError as error:
                return self.json({"error": str(error)}, 400)
            except Exception as error:
                return self.json({"error": plain_words(error)}, 500)
            self.reply(404)

    return Handler


def tell(text):
    """For problems that happen before there is a window to show them in."""
    if os.name == "nt":
        ctypes.windll.user32.MessageBoxW(None, text, "GIFcooler", 0x10)
    else:
        print(text)


def main():
    setup_logging()
    token = secrets.token_urlsafe(8)
    base = f"/{token}"
    try:
        studio = Studio()
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(studio, base))
    except Exception:
        log.exception("could not start")
        tell(f"GIFcooler could not start. Restart the PC, or run install_click_here_setup.bat again.\n\nDetails are saved in {STUDIO_LOG}")
        return
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}{base}/"
    if "--no-window" not in sys.argv:
        if open_app_window(url) is False:
            tell("GIFcooler could not open a browser window. Install or repair Microsoft Edge or Google Chrome, then try again.")
            return
    started = time.time()
    while True:
        time.sleep(2)
        if studio.quitting:
            time.sleep(1)  # let the last reply reach the window
            break
        if studio.seen_ping and time.time() - studio.last_ping > IDLE_SECONDS:
            break
        if not studio.seen_ping and time.time() - started > 120:
            break
    server.shutdown()


if __name__ == "__main__":
    main()
