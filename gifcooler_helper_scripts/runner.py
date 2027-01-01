"""Background player: keeps the screen awake and changes GIFs on a timer."""
import ctypes
import json
import logging
import os
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from gifcooler_helper_scripts import displays
from gifcooler_helper_scripts.paths import DATA_DIR, LOG_DIR, GALLERY_DIR, is_just_me, shared_install_exists
from gifcooler_helper_scripts.play_order import PlayOrder
from gifcooler_helper_scripts import convert, status
from gifcooler_helper_scripts.runner_signal import unwrap
from gifcooler_helper_scripts.settings import load_config

PLAYABLE = {".mp4", ".jpg", ".jpeg", ".png"}
HEARTBEAT_SECONDS = 20
TRIES_PER_FILE = 3
# this many different GIFs failing in a row means the screen is the problem, not the files
SCREEN_AT_FAULT = 3

log = logging.getLogger("screen")

# what has been checked already, so a restart does not check every file again
CHECKED_FILE = DATA_DIR / "checked.json"


def setup_logging():
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(LOG_DIR / "runner.log", maxBytes=200_000, backupCount=2, encoding="utf-8")
    except OSError as error:
        # a normal account may not be allowed to write the shared log
        print("Cannot write the log file:", error)
        handler = logging.NullHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    if sys.stdout and sys.stdout.isatty():
        log.addHandler(logging.StreamHandler())


def already_running():
    if os.name != "nt":
        return False
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, "Global\\CpuGifDisplayRunner")
    error = ctypes.get_last_error()
    if not handle:
        # error 5 (access denied): a player under another account owns it
        log.info("could not take the single-copy lock (error %s)", error)
        return True
    if error == 183:
        # let go again, or this waiting copy would keep the lock alive by itself
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle(handle)
        return True
    return False


def wait_for_turn(pause=10):
    """A one-account install waits while something else drives the screen, instead of giving up."""
    last = None
    while True:
        if shared_install_exists():
            reason = "shared_install"
        elif already_running():
            reason = "other_user"
        else:
            return
        status.write_status(reason)
        if reason != last:
            log.info("waiting: %s", reason)
            last = reason
        time.sleep(pause)


def list_gallery_files():
    if not GALLERY_DIR.exists():
        return []
    return sorted(p.name for p in GALLERY_DIR.iterdir() if p.suffix.lower() in PLAYABLE and p.is_file() and not p.is_symlink())


def left_out(names):
    """GIFs and videos in the folder of a kind the screen cannot play at all."""
    if not GALLERY_DIR.exists():
        return []
    media = convert.VIDEO_TYPES | convert.IMAGE_TYPES | {".heic", ".heif"}
    return [p.name for p in GALLERY_DIR.iterdir() if p.suffix.lower() in media and p.name not in names]


def file_stamp(name):
    """Changes when the GIF is saved again, so a new version gets another chance."""
    try:
        return int((GALLERY_DIR / name).stat().st_mtime)
    except OSError:
        return 0


def can_read(path):
    try:
        path.read_bytes()
        return True
    except OSError:
        return False


def read_checked():
    try:
        checked = json.loads(CHECKED_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return checked if isinstance(checked, dict) else {}


def write_checked(checked):
    try:
        CHECKED_FILE.write_text(json.dumps(checked), encoding="utf-8")
    except OSError as error:
        log.info("could not remember the checked files: %s", error)


def probe():
    screen = displays.find().Screen()
    try:
        screen.open()
        info = screen.handshake()
        print("Screen answered:", json.dumps(info, indent=2))
    except Exception as error:
        print("Could not talk to the screen:", error)
        print("Close the vendor's screen app completely and try again.")
    finally:
        screen.close()


class Player:
    def __init__(self, config):
        self.config = config
        try:
            self.interval = self.seconds_for(config["interval_minutes"])
        except (TypeError, ValueError):
            self.interval = self.seconds_for(15)
        self.order = PlayOrder()
        self.chosen = config.get("screen", "")
        self.driver, path = displays.pick(self.chosen)
        self.screen = self.driver.Screen()
        self.screen.path = path
        self.screen.blank_after = self.blank_seconds(config.get("screen_off_when_pc_off", True))
        self.current = None
        self.deadline = 0
        self.tries = 0
        self.skipped = {}  # name of a GIF that would not send -> which version of it
        self.failed_in_a_row = set()
        self.ever_connected = False
        self.listening = True
        self.sending = False
        self.on_screen = None  # (name, version) of the last GIF that was sent
        self.code = "starting"
        self.ffmpeg = convert.resolve_ffmpeg()
        self.checked = read_checked()  # which version of a file -> why it must not be sent, or None
        self.unready = []

    def files(self):
        """What may be sent to the screen."""
        names = list_gallery_files()
        max_bytes = int(self.config.get("max_file_mb", 5)) * 1024 * 1024
        good = []
        self.unready = left_out(names)
        seen = {}
        for name in names:
            path = GALLERY_DIR / name
            try:
                key = f"{name}|{file_stamp(name)}|{path.stat().st_size}|{self.driver.SIZE}|{max_bytes}"
            except OSError:
                continue
            if key not in self.checked:
                self.checked[key] = convert.screen_problem(self.ffmpeg, path, self.driver.SIZE, max_bytes)
                seen[key] = True  # something new, so it is saved below
            if self.checked[key]:
                self.unready.append(name)
            else:
                good.append(name)
        if seen:
            write_checked(self.checked)
        return good

    @staticmethod
    def blank_seconds(screen_off_when_pc_off):
        return 60 if screen_off_when_pc_off in (True, "1", 1, "on", "true") else 86400

    @staticmethod
    def seconds_for(minutes):
        minutes = float(minutes)
        return minutes * 60 if minutes > 0 else 10 ** 9

    def playable(self, files):
        good = [name for name in files if self.skipped.get(name) != file_stamp(name)]
        return good or files

    def report(self, code):
        self.code = code
        skipped = [{"name": name, "stamp": stamp} for name, stamp in self.skipped.items() if file_stamp(name) == stamp]
        status.write_status(code, playing=self.current, skipped=skipped, listening=self.listening, unready=sorted(self.unready))

    def report_ok(self):
        if not self.config["upload_enabled"]:
            self.report("test_mode")
        elif self.current is None:
            self.report("no_gifs")
        elif self.tries >= TRIES_PER_FILE:
            self.report("upload_failed")
        else:
            self.report("playing")

    def plugged_in(self):
        try:
            return self.screen.is_plugged_in()
        except ImportError:
            raise
        except Exception:
            return True

    def report_problem(self):
        try:
            plugged_in = self.plugged_in()
        except ImportError:
            self.report("missing_part")
            return
        if not plugged_in:
            self.report("disconnected" if self.ever_connected else "not_found")
        elif self.sending:
            self.report("upload_failed")
        else:
            self.report("cannot_open")

    def report_start(self):
        try:
            missing = self.config["upload_enabled"] and not self.screen.is_plugged_in()
        except Exception:
            missing = False
        self.report("not_found" if missing else "starting")

    def use_plugged_screen(self):
        """Changes driver if a different screen is now the one plugged in."""
        driver, path = displays.pick(self.chosen)
        if driver is self.driver and path == getattr(self.screen, "path", None):
            return
        blank_after = self.screen.blank_after
        self.driver = driver
        self.screen = driver.Screen()
        self.screen.blank_after = blank_after
        self.screen.path = path
        self.on_screen = None

    def connect(self, reason):
        """Open the screen fresh and put the current GIF on it."""
        self.sending = False
        self.screen.close()
        self.use_plugged_screen()
        self.screen.open()
        self.ever_connected = True
        # a GIF the screen keeps refusing is not uploaded forever
        if self.current is None or self.tries >= TRIES_PER_FILE:
            self.screen.start_session()
            return
        # a long upload should not make the status look out of date
        self.report("playing" if self.code == "playing" else "starting")
        self.sending = True
        self.screen.show(GALLERY_DIR / self.current)
        self.on_screen = (self.current, file_stamp(self.current))
        self.sending = False
        self.tries = 0
        self.failed_in_a_row.clear()
        log.info("now playing (%s): %s", reason, self.current)

    def count_failure(self, error):
        """True if the current GIF was just given up on and another one was picked."""
        try:
            if not self.sending or not self.plugged_in():
                return False
        except ImportError:
            return False
        # a lost connection says nothing about the file
        if isinstance(error, (OSError, ValueError)) and can_read(GALLERY_DIR / self.current):
            return False
        self.tries += 1
        if self.tries < TRIES_PER_FILE:
            return False
        files = self.files()
        self.failed_in_a_row.add(self.current)
        if len(self.failed_in_a_row) >= min(SCREEN_AT_FAULT, len(files)):
            for name in self.failed_in_a_row:
                self.skipped.pop(name, None)
            return False
        log.info("skipping %s, it would not send", self.current)
        self.skipped[self.current] = file_stamp(self.current)
        self.current = self.order.next(self.playable(files))
        self.order.save()
        self.tries = 0
        return True

    def show_current(self, reason):
        """Sends the current GIF. One that keeps failing is skipped so the others still play."""
        try:
            self.connect(reason)
            self.report_ok()
        except Exception as error:
            log.info("could not show %s: %s", self.current, error)
            self.screen.close()
            if self.count_failure(error):
                self.show_current("skipped a GIF")
            else:
                self.report_problem()

    def play(self, name, now, reason):
        self.current = name
        self.tries = 0
        self.deadline = now + self.interval
        self.order.played(name)
        self.order.save()
        # every upload wears the screen's memory, so the timer never resends what is already showing
        if reason == "timer" and self.screen.device is not None and self.on_screen == (name, file_stamp(name)):
            self.report_ok()
            return
        if not self.config["upload_enabled"]:
            log.info("SAFE MODE would play (%s): %s", reason, name)
            self.report_ok()
            return
        self.show_current(reason)

    def on_start(self, now):
        files = self.files()
        if not files:
            self.current = None
            return
        self.order.load()
        self.play(self.order.next(self.playable(files)), now, "start")

    def on_signal(self, message, now):
        if message.strip() == "screen":
            self.switch_screen(now)
            return
        files = self.files()
        parts = message.strip().split(None, 1)
        if len(parts) == 2 and parts[0] == "screenoff":
            self.screen.blank_after = self.blank_seconds(parts[1].lower() in ("1", "on", "true"))
            try:
                if self.screen.device is not None:
                    self.screen.set_blank_after(self.screen.blank_after)
                log.info("screen blank timeout is now %s s", self.screen.blank_after)
            except Exception as error:
                log.info("could not set blank timeout: %s", error)
                self.screen.close()
        elif len(parts) == 2 and parts[0] == "interval":
            try:
                self.interval = self.seconds_for(parts[1])
                self.deadline = now + self.interval
                log.info("cycle interval is now %s min", parts[1])
            except ValueError:
                pass
        elif len(parts) == 2 and parts[0] == "play" and Path(parts[1]).name in files:
            # asked for by name, so try it again even if it failed before
            self.skipped.pop(Path(parts[1]).name, None)
            self.failed_in_a_row.discard(Path(parts[1]).name)
            self.play(Path(parts[1]).name, now, "new file")
        elif self.current not in files:
            self.on_timer(now)

    def switch_screen(self, now):
        """Another screen was picked in the app."""
        self.chosen = load_config()["screen"]
        self.screen.close()
        self.on_screen = None
        self.ever_connected = False
        self.tries = 0
        if self.current not in self.files():
            self.on_timer(now)
        elif self.config["upload_enabled"]:
            self.show_current("screen picked")

    def keep_alive(self):
        if not self.config["upload_enabled"]:
            self.report_ok()
            return
        deleted = self.current is not None and not (GALLERY_DIR / self.current).exists()
        if deleted or (self.current is None and self.files()):
            self.on_timer(time.time())
            if self.current is not None:
                return
        if self.screen.device is None:
            self.show_current("reconnect")
            return
        try:
            self.sending = False
            self.screen.heartbeat()
            self.report_ok()
        except Exception as error:
            log.info("heartbeat failed, will reopen: %s", error)
            self.screen.close()
            self.report_problem()

    def on_resume(self, now):
        log.info("PC woke up or the clock changed, reconnecting the screen")
        self.deadline = now + self.interval
        self.screen.close()
        self.tries = 0
        if self.current not in self.files():
            self.on_timer(now)
        else:
            self.keep_alive()

    def on_timer(self, now):
        files = self.files()
        if not files:
            self.current = None
            self.deadline = now + self.interval
            return
        self.play(self.order.next(self.playable(files)), now, "timer")


def listen(port):
    import socket
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", port))
    server.listen(4)
    return server


def main():
    setup_logging()
    config = load_config()
    if "--probe" in sys.argv:
        probe()
        return
    if is_just_me():
        wait_for_turn()
    elif already_running():
        log.info("another copy is already running, exiting")
        return
    player = Player(config)
    port = config.get("port", 47653)
    server = None
    try:
        server = listen(int(port))
    except Exception as error:
        player.listening = False
        log.info("could not listen on port %s (%s); timer only", port, error)
    player.report_start()
    log.info("runner started, interval %s min, upload_enabled=%s", config["interval_minutes"], config["upload_enabled"])
    try:
        player.on_start(time.time())
    except Exception as error:
        log.info("error at start: %s", error)
    while True:
        before_wait = time.time()
        wait = max(1.0, min(player.deadline - before_wait, HEARTBEAT_SECONDS))
        try:
            connection = None
            if server is None:
                time.sleep(wait)
            else:
                server.settimeout(wait)
                try:
                    connection, _ = server.accept()
                except OSError:
                    pass
            # far more (or less) time passed than we waited: sleep, hibernate, Fast Startup
            elapsed = time.time() - before_wait
            if elapsed > wait + HEARTBEAT_SECONDS or elapsed < -HEARTBEAT_SECONDS:
                player.on_resume(time.time())
            if connection is not None:
                with connection:
                    connection.settimeout(2)
                    message = unwrap(connection.recv(1024).decode(errors="replace"))
                if message is not None:
                    player.on_signal(message, time.time())
                continue
            if time.time() >= player.deadline:
                player.on_timer(time.time())
            else:
                player.keep_alive()
        except Exception as error:
            log.info("error (will retry): %s", error)
            time.sleep(5)


if __name__ == "__main__":
    main()
