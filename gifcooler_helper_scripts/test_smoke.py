"""Quick check of the editor. Run from the project folder:  python -m unittest

It works in a throwaway folder and uses a fake screen player, so it never touches
your library, your settings or the cooler screen.
"""
import io
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import urllib.error
import urllib.parse
import urllib.request
import zlib
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

TEMP = Path(tempfile.mkdtemp(prefix="gifcooler_test_")).resolve()
os.environ["CPU_GIF_BASE"] = str(TEMP)

from gifcooler_helper_scripts import paths, settings
from gifcooler_helper_scripts.runner_signal import unwrap as signal_unwrap
from gifcooler_helper_scripts import convert, webp

try:
    import PIL
except ImportError:
    PIL = None

try:
    import pillow_heif
except ImportError:
    pillow_heif = None

HAS_FFMPEG = shutil.which(convert.resolve_ffmpeg()) is not None
MESSAGES = []
player = None
# never send test requests through a company proxy
WEB = urllib.request.build_opener(urllib.request.ProxyHandler({}))

# Records everything Python does with the network or other programs while WATCHED is a list
WATCHED = None
NETWORK_EVENTS = {"socket.connect", "socket.bind", "socket.sendto", "socket.sendmsg", "socket.getaddrinfo",
                  "socket.gethostbyname", "socket.gethostbyaddr", "urllib.Request", "http.client.connect"}


def watch(event, args):
    if WATCHED is None:
        return
    if event in NETWORK_EVENTS:
        if event == "urllib.Request":
            host = urllib.parse.urlsplit(args[0]).hostname
        elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
            host = args[0]
        else:  # the second value is the address or host name
            host = args[1][0] if isinstance(args[1], tuple) else args[1]
        WATCHED.append(("network", host.decode() if isinstance(host, bytes) else str(host)))
    elif event == "subprocess.Popen":
        WATCHED.append(("program", [str(part) for part in args[1]]))


sys.addaudithook(watch)


def setUpModule():
    global player
    if TEMP not in paths.DATA_DIR.parents:
        raise RuntimeError("the app was imported before the test could point it at a temporary folder")
    player = socket.socket()
    player.bind(("127.0.0.1", 0))
    player.listen(16)

    def listen():
        while True:
            try:
                connection, _ = player.accept()
            except OSError:
                return
            with connection:
                MESSAGES.append(signal_unwrap(connection.recv(1024).decode()))

    threading.Thread(target=listen, daemon=True).start()
    settings.save_config({"port": player.getsockname()[1]})


def tearDownModule():
    player.close()
    shutil.rmtree(TEMP, ignore_errors=True)


def png(width, height, color):
    """A tiny one-colour PNG made by hand; color is (red, green, blue, alpha)."""
    rows = (b"\x00" + bytes(color) * width) * height

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


WIDE_PICTURE = png(64, 32, (200, 40, 40, 255))
SEE_THROUGH = png(64, 32, (0, 0, 0, 0))


class Rules(unittest.TestCase):
    def test_windows_users_share_one_data_folder(self):
        folder = paths.data_folder("nt", {"ProgramData": "shared"})
        self.assertEqual(folder, Path("shared") / "GIFcooler")

    def test_an_install_for_one_account_keeps_its_own_data(self):
        root = TEMP / "just_me_install"
        root.mkdir(exist_ok=True)
        (root / "just_me.txt").write_text("x")
        folder = paths.data_folder("nt", {"LOCALAPPDATA": "mine", "ProgramData": "shared"}, root)
        self.assertEqual(folder, Path("mine") / "GIFcooler")

    def test_data_stays_next_to_the_app_otherwise(self):
        self.assertEqual(paths.data_folder("posix", {}), paths.BASE / "data")
        self.assertEqual(paths.data_folder("nt", {"CPU_GIF_BASE": "x"}), paths.BASE / "data")

    def test_only_plain_file_names_are_accepted(self):
        for bad in ("", ".", "..", ".. ", "../x", "a/b", "a\\b", "C:x", None, 5):
            self.assertIsNone(paths.safe_name(bad), repr(bad))
        self.assertEqual(paths.safe_name("My cat 2"), "My cat 2")

    def test_the_shared_settings_file_cannot_pick_a_program(self):
        self.assertNotIn("ffmpeg_path", settings.DEFAULTS)

    def test_animated_webp_with_a_large_colour_profile_is_recognised(self):
        header = b"RIFF\x00\x00\x00\x00WEBPVP8X\x0a\x00\x00\x00"
        self.assertTrue(webp.webp_is_animated(header + b"\x22" + b"\x00" * 400))
        self.assertFalse(webp.webp_is_animated(header + b"\x20" + b"\x00" * 400))

    def test_sideways_video_reports_the_size_it_will_be_shown_at(self):
        text = ("Stream #0:0: Video: h264, yuv420p, 1920x1080, 30 fps\n"
                "      displaymatrix: rotation of -90.00 degrees\n")
        with mock.patch.object(convert, "run", return_value=(1, text)):
            info = convert.describe("ffmpeg", "clip.mp4")
        self.assertEqual((info["width"], info["height"]), (1080, 1920))

    def test_screen_makers_software_is_noticed(self):
        from gifcooler_helper_scripts import health
        listing = mock.Mock(stdout=b'"explorer.exe","1"\r\n"DF space station.exe","2"\r\n')
        with mock.patch.object(health.os, "name", "nt"), mock.patch.object(health.subprocess, "run", return_value=listing):
            self.assertTrue(health.vendor_running())
            listing.stdout = b'"explorer.exe","1"\r\n'
            self.assertFalse(health.vendor_running())

    @unittest.skipUnless(PIL, "needs Pillow")
    def test_sideways_phone_photo_is_turned_upright(self):
        from PIL import Image
        from gifcooler_helper_scripts.photo import upright
        note = Image.Exif()
        note[0x0112] = 6
        out = io.BytesIO()
        Image.new("RGB", (40, 20)).save(out, format="JPEG", exif=note)
        self.assertEqual(Image.open(io.BytesIO(upright(out.getvalue()))).size, (20, 40))


@unittest.skipUnless(HAS_FFMPEG, "needs ffmpeg (pip install -r gifcooler_helper_scripts/requirements.txt)")
class Editor(unittest.TestCase):
    def setUp(self):
        from gifcooler_helper_scripts.library import Studio
        from gifcooler_helper_scripts.server import make_handler
        shutil.rmtree(paths.LIBRARY_DIR, ignore_errors=True)
        shutil.rmtree(paths.GALLERY_DIR, ignore_errors=True)
        settings.save_config({"originals_folder": ""})
        self.studio = Studio()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.studio, "/secret"))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.mine = Path(tempfile.mkdtemp(dir=TEMP, prefix="my pictures "))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def fetch(self, path, body=None):
        if isinstance(body, dict):
            body = json.dumps(body).encode()
        try:
            with WEB.open(urllib.request.Request(self.url + path, data=body), timeout=60) as reply:
                return reply.status, reply.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def add(self, name, content=WIDE_PICTURE):
        code, body = self.fetch(f"/secret/api/add?name={name}", content)
        self.assertEqual(code, 200, body)
        return json.loads(body)["id"]

    def meta(self):
        return json.loads(paths.META_FILE.read_text())

    def pixel(self, path):
        raw = subprocess.run([self.studio.ffmpeg, "-loglevel", "error", "-i", str(path), "-frames:v", "1",
                              "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        return tuple(raw[:3])

    def test_page_needs_the_secret_address(self):
        for path in ("/secret/", "/secret/web/app.js", "/secret/icon.ico", "/secret/api/folder", "/secret/api/status"):
            self.assertEqual(self.fetch(path)[0], 200, path)
        self.assertEqual(self.fetch("/")[0], 404)
        self.assertEqual(self.fetch("/secret/media/output/..")[0], 404)

    def test_add_save_show_delete(self):
        stem = self.add("picture.png")
        code, body = self.fetch("/secret/api/save", {"id": stem, "mode": "crop", "box": {"nx": 0, "ny": 0, "ns": 1}})
        self.assertEqual(code, 200, body)
        out = paths.GALLERY_DIR / f"{stem}.jpg"
        info = convert.describe(self.studio.ffmpeg, out)
        self.assertEqual((info["width"], info["height"]), (320, 320))
        self.assertEqual(self.fetch("/secret/api/show", {"id": stem})[0], 200)
        self.assertEqual(self.fetch("/secret/api/delete", {"id": stem})[0], 200)
        self.assertFalse(out.exists())
        self.assertFalse((paths.ORIGINALS_DIR / "picture.png").exists())
        self.assertIn(f"play {stem}.jpg", MESSAGES)

    def test_background_colour_is_saved_into_a_still_picture(self):
        stem = self.add("hole.png", SEE_THROUGH)
        self.studio.save(stem, "crop", 50, 60, "solid", "#ff0000")
        red, green, blue = self.pixel(paths.GALLERY_DIR / f"{stem}.jpg")
        self.assertTrue(red > 230 and green < 30 and blue < 30, (red, green, blue))

    def test_same_name_in_another_case_does_not_overwrite(self):
        self.assertNotEqual(self.add("Same.png").lower(), self.add("same.png").lower())

    def test_broken_file_is_refused_and_not_kept(self):
        code, body = self.fetch("/secret/api/add?name=broken.gif", b"this is not a picture")
        self.assertEqual(code, 400, body)
        self.assertFalse((paths.ORIGINALS_DIR / "broken.gif").exists())

    def test_missing_converter_is_explained_and_leaves_nothing_behind(self):
        self.studio.ffmpeg = str(TEMP / "no-such-ffmpeg")
        code, body = self.fetch("/secret/api/add?name=cat.png", WIDE_PICTURE)
        self.assertEqual(code, 400)
        self.assertIn("Run install_click_here_setup.bat again", json.loads(body)["error"])
        self.assertFalse((paths.ORIGINALS_DIR / "cat.png").exists())

    def test_too_large_and_unsupported_files_are_explained(self):
        with mock.patch.object(convert, "MAX_INPUT_MB", 0):
            self.assertIn(b"is over 0 MB", self.fetch("/secret/api/add?name=big.png", WIDE_PICTURE)[1])
        self.assertIn(b"not supported", self.fetch("/secret/api/add?name=notes.txt", b"hello")[1])

    def test_uninstall_button_only_starts_the_uninstaller(self):
        from gifcooler_helper_scripts import library, window
        stem = self.add("cat.png")
        self.assertEqual(self.fetch("/secret/api/uninstall")[0], 404, "a plain visit must not uninstall")
        self.assertEqual(self.fetch("/api/uninstall", {})[0], 404, "needs the secret address")
        with mock.patch.object(window.subprocess, "Popen") as start:
            with mock.patch.object(library, "UNINSTALLER", TEMP / "missing" / "uninstall.ps1"):
                code, body = self.fetch("/secret/api/uninstall", {})
                self.assertEqual(code, 400)
                self.assertIn(b"is missing", body)
            start.assert_not_called()
            self.assertFalse(self.studio.quitting)
            self.assertEqual(self.fetch("/secret/api/uninstall", {})[0], 200)
            command = start.call_args.args[0]
            self.assertEqual(command[-2:], ["-File", str(paths.UNINSTALLER)])
        self.assertTrue(self.studio.quitting)
        self.assertTrue((paths.ORIGINALS_DIR / f"{stem}.png").exists(), "the app must not delete anything itself")

    def sample(self, name, *options):
        """A short test pattern made by ffmpeg itself, or None if this ffmpeg cannot write that type."""
        target = self.mine / name
        done = subprocess.run([self.studio.ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                               "testsrc=size=64x48:rate=10:duration=1", *options, str(target)], capture_output=True)
        return target.read_bytes() if done.returncode == 0 else None

    def test_every_accepted_type_can_still_be_read(self):
        still = ["-frames:v", "1"]
        kinds = {"a.gif": [], "b.mp4": [], "c.mov": [], "d.mkv": [], "e.avi": [], "f.m4v": ["-f", "mp4"],
                 "g.webm": [], "h.png": still, "i.jpg": still, "j.jpeg": still, "k.bmp": still, "l.webp": still,
                 "m.png": ["-f", "apng"]}
        for name, options in kinds.items():
            content = self.sample(name, *options)
            if content is None:
                continue
            with self.subTest(name):
                stem = self.add(name, content)
                self.studio.save(stem, "crop", 50, 60)

    def test_iphone_video_gets_a_preview_the_browser_can_play(self):
        content = self.sample("IMG_1.MOV", "-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1", "-f", "mov")
        if content is None:
            self.skipTest("this ffmpeg cannot write HEVC")
        stem = self.add("IMG_1.MOV", content)
        item = self.studio.item(stem)
        self.assertEqual((item["kind"], item["still"], item["w"], item["h"]), ("video", False, 64, 48))
        self.assertTrue(item["src"].startswith("/media/preview/"), item["src"])
        code, preview = self.fetch("/secret" + item["src"])
        self.assertEqual(code, 200)
        saved = self.mine / "preview.mp4"
        saved.write_bytes(preview)
        info = convert.describe(self.studio.ffmpeg, saved)
        self.assertTrue(convert.browser_plays(info, ".mp4"), info["text"])
        self.studio.save(stem, "crop", 50, 60)
        self.studio.save(stem, "pan", 50, 20)
        self.studio.delete(stem)
        self.assertEqual(list(paths.LIBRARY_DIR.glob("preview_*")), [])

    def test_a_video_the_browser_already_plays_is_shown_as_it_is(self):
        content = self.sample("plain.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p")
        item = self.studio.item(self.add("plain.mp4", content))
        self.assertEqual((item["src"], item["kind"]), ("/media/original/plain.mp4", "video"))

    @unittest.skipUnless(pillow_heif and PIL, "needs pillow-heif (pip install -r gifcooler_helper_scripts/requirements.txt)")
    def test_iphone_heic_photo_is_kept_as_an_upright_jpg(self):
        from PIL import Image
        pillow_heif.register_heif_opener()
        note = Image.Exif()
        note[0x0112] = 6  # turn a quarter
        out = io.BytesIO()
        Image.new("RGB", (64, 32), "red").save(out, format="HEIF", exif=note.tobytes())
        for name in ("IMG_2.HEIC", "IMG_3.heif", "renamed.jpg"):
            stem = self.add(name, out.getvalue())
            self.assertEqual(self.meta()[stem]["original"], stem + ".jpg")
            item = self.studio.item(stem)
            self.assertEqual((item["still"], item["w"], item["h"]), (True, 32, 64), name)
            self.studio.save(stem, "crop", 50, 60)

    def test_heic_without_the_extra_part_is_explained(self):
        with mock.patch.dict(sys.modules, {"pillow_heif": None}):
            code, body = self.fetch("/secret/api/add?name=IMG_4.HEIC", b"\x00\x00\x00\x18ftypheic")
        self.assertEqual(code, 400)
        self.assertIn("install_click_here_setup.bat", json.loads(body)["error"])
        self.assertEqual(self.studio.list_items(), [])

    def test_a_playlist_dressed_up_as_a_gif_cannot_make_ffmpeg_connect(self):
        trap = socket.socket()
        trap.bind(("127.0.0.1", 0))
        trap.listen(4)
        trap.settimeout(0.5)
        url = f"http://127.0.0.1:{trap.getsockname()[1]}/clip.ts"
        traps = [f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{url}\n#EXT-X-ENDLIST\n",
                 f"ffconcat version 1.0\nfile {url}\n",
                 "v=0\no=- 0 0 IN IP4 127.0.0.1\ns=x\nc=IN IP4 127.0.0.1\nt=0 0\nm=video 5004 RTP/AVP 96\n"]
        for number, text in enumerate(traps):
            for suffix in (".gif", ".mp4"):
                code, body = self.fetch(f"/secret/api/add?name=trap{number}{suffix}", text.encode())
                self.assertEqual(code, 400, body)
        with self.assertRaises(socket.timeout):
            trap.accept()
        trap.close()

    def test_item_names_cannot_leave_the_data_folder(self):
        outside = TEMP / "keep.png"
        outside.write_bytes(WIDE_PICTURE)
        for action in ("save", "show", "delete"):
            self.assertEqual(self.fetch(f"/secret/api/{action}", {"id": "../../keep"})[0], 400, action)
        paths.META_FILE.write_text(json.dumps({"trick": {"original": "../../../keep.png"}, "../../keep": {}}))
        self.assertEqual(self.fetch("/secret/api/delete", {"id": "trick"})[0], 200)
        self.assertTrue(outside.exists())

    def test_changing_folder_moves_only_the_apps_own_originals(self):
        (self.mine / "holiday.png").write_bytes(b"not the app's")
        stem = self.add("cat.png")
        code, body = self.fetch("/secret/api/folder", {"path": str(self.mine)})
        self.assertEqual(code, 200, body)
        self.assertEqual((self.mine / "cat.png").read_bytes(), WIDE_PICTURE)
        self.assertFalse((paths.ORIGINALS_DIR / "cat.png").exists())
        self.assertEqual(self.fetch("/secret/media/original/cat.png"), (200, WIDE_PICTURE))
        self.studio.save(stem, "crop", 50, 60)
        self.assertTrue((paths.GALLERY_DIR / "cat.jpg").exists(), "converted files must stay in the data folder")
        self.studio.set_folder(str(paths.ORIGINALS_DIR))
        self.assertTrue((paths.ORIGINALS_DIR / "cat.png").exists())
        self.assertEqual((self.mine / "holiday.png").read_bytes(), b"not the app's")

    def test_your_own_files_are_never_overwritten(self):
        (self.mine / "Cat.png").write_bytes(b"mine")
        first = self.add("dog.png")
        (self.mine / "dog.png").write_bytes(b"also mine")
        self.studio.set_folder(str(self.mine))
        self.assertTrue((paths.ORIGINALS_DIR / "dog.png").exists(), "it should stay where it was")
        self.assertIsNotNone(self.studio.item(first).get("src"))
        second = self.add("cat.png")
        self.assertNotEqual(second.lower(), "cat")
        self.assertEqual((self.mine / "Cat.png").read_bytes(), b"mine")
        self.assertEqual((self.mine / "dog.png").read_bytes(), b"also mine")

    def test_a_replaced_file_is_not_deleted(self):
        self.studio.set_folder(str(self.mine))
        stem = self.add("cat.png")
        replacement = png(64, 32, (1, 2, 3, 255)) + b"something else"
        (self.mine / "cat.png").write_bytes(replacement)
        self.assertIn("Nothing was deleted", self.studio.delete(stem)["kept"])
        self.assertEqual((self.mine / "cat.png").read_bytes(), replacement)

    def test_unreachable_original_is_left_alone(self):
        self.studio.set_folder(str(self.mine))
        stem = self.add("cat.png")
        self.studio.save(stem, "crop", 50, 60)
        before = self.meta()
        self.mine.rename(self.mine.with_name("moved away " + self.mine.name))
        item = self.studio.item(stem)
        self.assertFalse(item["hasOriginal"])
        self.assertIn("cannot be re-cropped", item["problem"])
        self.assertEqual(self.meta(), before)
        self.assertFalse((paths.ORIGINALS_DIR / "cat.jpg").exists(), "the output must not stand in for the original")
        self.assertEqual(self.fetch("/secret/api/save", {"id": stem})[0], 400)

    def test_folder_choice_is_checked(self):
        for bad in ("", "relative/folder", str(paths.GALLERY_DIR), str(paths.DATA_DIR)):
            self.assertEqual(self.fetch("/secret/api/folder", {"path": bad})[0], 400, bad)

    def test_folder_link_only_opens_a_folder(self):
        from gifcooler_helper_scripts import window
        with mock.patch.object(window, "show_folder") as show:
            self.assertEqual(self.fetch("/secret/api/folder/open", {})[0], 200)
            show.assert_called_once_with(paths.ORIGINALS_DIR)
            settings.save_config({"originals_folder": str(paths.CONFIG_FILE)})
            self.studio.config.update(settings.load_config())
            self.assertEqual(self.fetch("/secret/api/folder/open", {})[0], 400)
            show.assert_called_once()


def fake_usb():
    """Stands in for the USB library and a screen that says yes to everything."""
    from display_type.df_cooler_320 import Screen
    answer = list(Screen.build_frame(b'1 200\r\n\r\n{"state":"success","blockMaxSize":1024}'))
    device = mock.Mock()
    device.read.return_value = answer
    device.write.return_value = 1025
    return types.SimpleNamespace(device=lambda: device, enumerate=lambda *ids: [{}])


@unittest.skipUnless(HAS_FFMPEG and PIL, "needs the packages in requirements.txt")
class NothingLeavesThisPC(unittest.TestCase):
    """Uses every part of the app while watching what it connects to and what it runs."""

    def setUp(self):
        shutil.rmtree(paths.LIBRARY_DIR, ignore_errors=True)
        shutil.rmtree(paths.GALLERY_DIR, ignore_errors=True)
        settings.save_config({"originals_folder": ""})

    def test_only_talks_to_this_pc_and_ffmpeg_only_gets_local_files(self):
        global WATCHED
        source = TEMP / "source.mov"
        subprocess.run([convert.resolve_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:duration=1",
                        str(source)], check=True)
        clip = source.read_bytes()
        WATCHED = seen = []
        try:
            socket.getaddrinfo("192.0.2.1", 80)  # an address that is never used: proves the watcher sees it
            self.assertIn(("network", "192.0.2.1"), seen)
            seen.clear()
            self.use_the_editor(clip)
            self.use_the_screen_player()
            self.use_the_tray_icon()
        finally:
            WATCHED = None
        hosts = {value for kind, value in seen if kind == "network"}
        self.assertTrue(hosts)
        self.assertLessEqual(hosts, {"127.0.0.1", "::1", "localhost"}, "something reached outside this PC")
        commands = [value for kind, value in seen if kind == "program"]
        self.assertTrue(any("-i" in command for command in commands))
        for command in commands:
            for place, part in enumerate(command):
                if part == "-i":
                    source = command[place + 1]
                    self.assertTrue(os.path.isabs(source) and "://" not in source, source)
                    self.assertEqual(command[place - 4:place], convert.LOCAL_ONLY)

    def use_the_editor(self, clip):
        from PIL import Image
        from gifcooler_helper_scripts import server, window
        from gifcooler_helper_scripts.library import Studio
        frames = [Image.new("RGB", (64, 32), colour) for colour in ("red", "blue")]
        animation = io.BytesIO()
        frames[0].save(animation, format="WEBP", save_all=True, append_images=frames[1:], duration=100)

        opened = []
        with mock.patch.object(server, "open_app_window", lambda url: opened.append(url) or False), \
                mock.patch.object(server, "tell"), \
                mock.patch.object(sys, "argv", ["server"]):
            server.main()
        self.assertTrue(opened[0].startswith("http://127.0.0.1:"), opened[0])
        for path in ("", "api/library", "api/status", "api/settings", "api/folder"):
            WEB.open(opened[0] + path, timeout=60).read()

        studio = Studio()
        stem = studio.add("moving.webp", animation.getvalue())
        studio.item(stem)
        studio.save(stem, "crop", 50, 60, "rainbow")
        studio.save(stem, "pan", 50, 20)
        still = studio.add("still.png", WIDE_PICTURE)
        studio.save(still, "crop", 50, 60)
        studio.show(still)
        studio.item(studio.add("clip.mov", clip))
        studio.set_settings(15, True)
        studio.set_folder(tempfile.mkdtemp(dir=TEMP))
        with mock.patch.object(window, "show_folder"):
            studio.open_folder()
        studio.status()
        studio.delete(still)

    def use_the_screen_player(self):
        from gifcooler_helper_scripts import runner
        config = settings.load_config()
        listener = runner.listen(0)
        with mock.patch.dict(sys.modules, {"hid": fake_usb()}):
            screen = runner.Player(config)
            screen.on_start(time.time())
            screen.keep_alive()
            for message in ("interval 15", "screenoff 1", "refresh"):
                screen.on_signal(message, time.time())
        listener.close()

    def use_the_tray_icon(self):
        from gifcooler_helper_scripts import tray
        with mock.patch.dict(sys.modules, {"pystray": mock.MagicMock()}):
            tray.main()
        tray.draw_icon(tray.read_status()[0])
        with mock.patch.object(tray.subprocess, "Popen"):
            tray.open_app()
            tray.uninstall()

    def test_the_window_loads_nothing_from_the_internet(self):
        from gifcooler_helper_scripts import server
        for page in [server.WEB_DIR / name for name in ("index.html", *server.WEB_FILES)]:
            self.assertNotIn("://", page.read_text(encoding="utf-8"), page.name)
        self.assertIn("default-src 'self'", server.PAGE_RULES["Content-Security-Policy"])


if __name__ == "__main__":
    unittest.main()
