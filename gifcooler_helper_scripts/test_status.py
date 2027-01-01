"""The screen status, the warnings and the error messages. Run with: python -m unittest"""
import json
import logging
import os
import shutil
import re
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
import unittest.mock
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from gifcooler_helper_scripts import test_smoke as smoke  # points the app at a temporary folder

from gifcooler_helper_scripts import paths, settings
from gifcooler_helper_scripts import displays
from gifcooler_helper_scripts import convert
from gifcooler_helper_scripts import runner, runner_signal as signal, status
from display_type.df_cooler_320 import Screen
from gifcooler_helper_scripts import health, library, notices, server
from gifcooler_helper_scripts.library import Studio
from gifcooler_helper_scripts import tray


def tearDownModule():
    shutil.rmtree(smoke.TEMP, ignore_errors=True)


class TwoAccounts(unittest.TestCase):
    def test_a_message_for_another_account_is_ignored(self):
        self.assertEqual(signal.unwrap(f"{signal.TAG}|play cat.mp4"), "play cat.mp4")
        self.assertIsNone(signal.unwrap("0123456789ab|play cat.mp4"))
        self.assertIsNone(signal.unwrap("play cat.mp4"))

    def test_a_personal_copy_waits_for_its_turn(self):
        seen = []
        with mock.patch.object(runner, "shared_install_exists", return_value=False), \
                mock.patch.object(runner, "already_running", side_effect=[True, False]), \
                mock.patch.object(runner.status, "write_status", seen.append), \
                mock.patch.object(runner.time, "sleep"):
            runner.wait_for_turn()
        self.assertEqual(seen, ["other_user"])


class Drivers(unittest.TestCase):
    def test_setup_can_read_every_screen_file(self):
        for driver in displays.every():
            facts = {}
            for line in Path(driver.__file__).read_text().splitlines():
                found = re.match(r"^(VENDOR_ID|PRODUCT_ID|MAKER_APP\w*) = (.+)$", line)
                if found:
                    facts[found[1]] = json.loads(found[2])
            self.assertEqual(len(facts), 6, driver.__name__)
            for name, value in facts.items():
                self.assertEqual(value, getattr(driver, name))

    def test_the_plugged_in_screen_is_picked(self):
        normal, other = displays.every()[0], types.SimpleNamespace(VENDOR_ID=1, PRODUCT_ID=2, __name__="display_type.other")
        usb = types.SimpleNamespace(enumerate=lambda vendor, product: [{}] if vendor == 1 else [])
        with mock.patch.object(displays, "every", return_value=[normal, other]):
            with mock.patch.dict(sys.modules, {"hid": usb}):
                self.assertIs(displays.find(), other)
            with mock.patch.dict(sys.modules, {"hid": None}):
                self.assertIs(displays.find(), normal)


class PickingAScreen(unittest.TestCase):
    def setUp(self):
        paths = [b"\\\\?\\HID#VID_1D6B&PID_0102#7&aaa&0&0000#{guid}", b"\\\\?\\HID#VID_1D6B&PID_0102#7&bbb&0&0000#{guid}"]
        self.paths = paths
        driver = displays.every()[0]
        entries = [{"path": path, "serial_number": "", "interface_number": -1} for path in paths]
        entries.append({"path": paths[0].replace(b"&0000#", b"&0001#"), "serial_number": "", "interface_number": -1})
        usb = types.SimpleNamespace(enumerate=lambda vendor, product: entries if vendor == driver.VENDOR_ID else [])
        patcher = mock.patch.dict(sys.modules, {"hid": usb})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_two_screens_are_listed_once_each(self):
        labels = [screen["label"] for screen in displays.screens()]
        self.assertEqual(labels, ["320x320 CPU cooler #1", "320x320 CPU cooler #2"])

    def test_the_chosen_screen_is_opened(self):
        second = displays.screens()[1]
        self.assertEqual(displays.pick(second["id"])[1], self.paths[1])
        self.assertIsNone(displays.pick("")[1])
        self.assertIsNone(displays.pick("gone")[1])


class DeletedFromTheFolder(unittest.TestCase):
    def test_a_saved_gif_that_was_deleted_is_no_longer_listed(self):
        studio = library.Studio()
        meta = {"gone": {"added": 1, "position": 50}, "new": {"added": 2}}
        with mock.patch.object(library, "read_meta", return_value=meta):
            self.assertEqual(list(studio.visible_meta()), ["new"])


class FakeScreen:
    """A pretend USB screen that can be unplugged, held by another program, or refuse a file."""

    def __init__(self):
        self.plugged = True
        self.busy = False
        self.refuses = set()
        self.received = []
        self.answer = "success"

    def usb_library(self):
        return types.SimpleNamespace(device=lambda: self, enumerate=lambda *ids: [{}] if self.plugged else [])

    def open(self, *ids):
        if self.busy or not self.plugged:
            raise OSError("open failed")

    def close(self):
        pass

    def write(self, data):
        if not self.plugged:
            return -1
        payload = Screen.parse_frame(data[1:]) or b""
        self.answer = "success"
        if payload.startswith(b"POST transport "):
            name = json.loads(payload.partition(b"\r\n\r\n")[2])["fileName"]
            if name in self.refuses:
                self.answer = "fail"
            else:
                self.received.append(name)
        return len(data)

    def read(self, size, timeout):
        if not self.plugged:
            raise OSError("read error")
        return list(Screen.build_frame(b'1 200\r\n\r\n{"state":"%s","blockMaxSize":1024}' % self.answer.encode()))


class Fresh(unittest.TestCase):
    """Every test starts with an empty data folder and a screen that works."""

    def setUp(self):
        if smoke.TEMP not in paths.DATA_DIR.parents:
            raise RuntimeError("not using a temporary data folder")
        shutil.rmtree(paths.DATA_DIR, ignore_errors=True)
        shutil.rmtree(paths.GALLERY_DIR, ignore_errors=True)
        for folder in (paths.GALLERY_DIR, paths.ORIGINALS_DIR):
            folder.mkdir(parents=True)
        # the pretend GIFs below are not real videos; ScreenReady tests the check with real ones
        check = mock.patch.object(convert, "screen_problem", return_value=None)
        check.start()
        self.addCleanup(check.stop)
        settings.save_config({"port": 1024})  # never talk to a real player on this PC
        self.screen = FakeScreen()
        usb = mock.patch.dict(sys.modules, {"hid": self.screen.usb_library()})
        usb.start()
        self.addCleanup(usb.stop)
        not_running = mock.patch.object(health, "vendor_running", return_value=False)
        not_running.start()
        self.addCleanup(not_running.stop)

    def gif(self, name):
        (paths.GALLERY_DIR / name).write_bytes(b"pretend video " * 100)

    def studio(self):
        studio = Studio()
        studio.ffmpeg_found = True
        return studio

    def player(self):
        return runner.Player(settings.load_config())

    def shown(self):
        return health.screen_status(health.read_report())

    def warnings(self):
        return [item["text"] for item in self.studio().status()["warnings"]]

    def hide_all(self):
        studio = self.studio()
        for item in studio.status()["warnings"]:
            studio.hide_warnings(item["keys"])


class ScreenStatus(Fresh):
    def expect(self, code, level, tray_kind):
        self.assertEqual((self.shown()["code"], self.shown()["level"], tray.read_status()[0]), (code, level, tray_kind))

    def test_added_but_not_saved_says_what_to_press(self):
        self.player().report_ok()
        studio = self.studio()
        self.assertEqual(studio.status()["screen"]["advice"], "Add a GIF to get started.")
        studio.add("wide.png", smoke.WIDE_PICTURE)
        self.assertIn("Save and show on screen", studio.status()["screen"]["advice"])

    def test_playing(self):
        self.gif("Cat.mp4")
        self.player().on_start(time.time())
        self.expect("playing", "good", "ok")
        self.assertEqual(self.shown()["title"], "Screen connected. Playing: Cat")
        self.assertEqual(self.warnings(), [], "a healthy setup has no warnings")

    def test_connected_with_no_gifs(self):
        player = self.player()
        player.on_start(time.time())
        player.keep_alive()
        self.expect("no_gifs", "good", "ok")

    def test_screen_not_found_then_plugged_in(self):
        self.gif("a.mp4")
        self.screen.plugged = False
        player = self.player()
        player.report_start()
        self.expect("not_found", "bad", "problem")
        player.on_start(time.time())
        self.expect("not_found", "bad", "problem")
        self.screen.plugged = True
        player.keep_alive()
        self.expect("playing", "good", "ok")

    def test_screen_unplugged_while_running_then_recovering(self):
        self.gif("a.mp4")
        player = self.player()
        player.on_start(time.time())
        self.screen.plugged = False
        for _ in range(3):
            player.keep_alive()
            self.expect("disconnected", "bad", "problem")
        self.screen.plugged = True
        self.screen.received.clear()
        player.keep_alive()
        self.expect("playing", "good", "ok")
        self.assertIn("a.mp4", self.screen.received, "the GIF is sent again")
        self.assertEqual(player.skipped, {}, "unplugging must not count against a GIF")

    def test_screen_held_by_another_program(self):
        self.gif("a.mp4")
        self.screen.busy = True
        self.player().on_start(time.time())
        self.expect("cannot_open", "bad", "problem")

    def test_missing_usb_part(self):
        self.gif("a.mp4")
        with mock.patch.dict(sys.modules, {"hid": None}):
            self.player().on_start(time.time())
        self.expect("missing_part", "bad", "problem")

    def test_test_mode(self):
        settings.save_config({"upload_enabled": False})
        self.player().keep_alive()
        self.expect("test_mode", "warn", "ok")

    def test_player_not_running(self):
        for content in (None, "[1]", json.dumps({"state": "ok", "time": time.time() - 500})):
            if content:
                status.STATUS_FILE.write_text(content)
            self.assertEqual((self.shown()["code"], self.shown()["level"]), ("not_running", "bad"), content)

    def test_screen_makers_app_takes_over_the_status(self):
        self.player().keep_alive()
        with mock.patch.object(health, "vendor_running", return_value=True):
            self.assertEqual((self.shown()["code"], self.shown()["level"]), ("vendor", "bad"))
            status.write_status("not_found")
            self.assertEqual(self.shown()["code"], "not_found")
            self.assertIn("also running", self.shown()["advice"])

    def test_every_problem_says_what_to_do(self):
        for code, (level, title, advice) in health.LOOKS.items():
            self.assertTrue(title, code)
            if level in ("bad", "warn"):
                self.assertTrue(advice, code)
        self.assertLessEqual(set(status.MESSAGES), set(health.LOOKS))


class BadGifs(Fresh):
    def run_player(self, first, beats=6):
        player = self.player()
        player.play(first, time.time(), "test")
        for _ in range(beats):
            player.keep_alive()
        return player

    def test_one_that_will_not_send_is_skipped_and_named(self):
        self.gif("Broken.mp4")
        self.gif("Good.mp4")
        self.screen.refuses = {"Broken.mp4"}
        player = self.run_player("Broken.mp4")
        self.assertEqual((player.current, self.shown()["code"]), ("Good.mp4", "playing"))
        for _ in range(5):
            player.on_timer(time.time())
            self.assertEqual(player.current, "Good.mp4")
        (text,) = self.warnings()
        self.assertIn("Broken", text)

        self.hide_all()
        self.assertEqual(self.warnings(), [])
        self.assertEqual(self.studio().status()["hidden"], 1)
        os.utime(paths.GALLERY_DIR / "Broken.mp4", (1, 1))  # saved again: a new situation
        player.on_signal("play Broken.mp4", time.time())
        for _ in range(6):
            player.keep_alive()
        self.assertEqual(len(self.warnings()), 1)

    def test_when_every_gif_fails_the_screen_is_blamed_not_the_files(self):
        for name in ("a.mp4", "b.mp4", "c.mp4", "d.mp4"):
            self.gif(name)
        self.screen.refuses = {"a.mp4", "b.mp4", "c.mp4", "d.mp4"}
        player = self.run_player("a.mp4", beats=12)
        self.assertEqual((self.shown()["code"], player.skipped), ("upload_failed", {}))
        self.screen.refuses = set()
        player.on_timer(time.time())
        self.assertEqual(self.shown()["code"], "playing")

    def test_the_only_gif_is_not_skipped(self):
        self.gif("a.mp4")
        self.screen.refuses = {"a.mp4"}
        player = self.run_player("a.mp4")
        self.assertEqual((player.current, self.shown()["code"]), ("a.mp4", "upload_failed"))


class ScreenWear(Fresh):
    def test_the_timer_does_not_resend_the_only_gif(self):
        self.gif("a.mp4")
        player = self.player()
        player.on_start(time.time())
        sent = len(self.screen.received)
        self.assertTrue(sent)
        for _ in range(3):
            player.on_timer(time.time())
        self.assertEqual((len(self.screen.received), self.shown()["code"]), (sent, "playing"))

    def test_the_only_gif_is_sent_again_after_a_reconnect(self):
        self.gif("a.mp4")
        player = self.player()
        player.on_start(time.time())
        sent = len(self.screen.received)
        player.screen.close()
        player.on_timer(time.time())
        self.assertGreater(len(self.screen.received), sent)


class ScreenReady(unittest.TestCase):
    """The real check, on real pictures and videos."""

    def make(self, name, size, rate=10):
        target = smoke.TEMP / name
        subprocess.run([convert.resolve_ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                        f"testsrc=size={size}:rate={rate}:duration=1", "-pix_fmt", "yuv420p"]
                       + (["-frames:v", "1", "-pix_fmt", "yuvj420p"] if name.endswith(".jpg") else ["-c:v", "libx264"]) + [str(target)], check=True)
        return target

    def problem(self, path):
        return convert.screen_problem(convert.resolve_ffmpeg(), path, 320, 5 * 1024 * 1024)

    @unittest.skipUnless(smoke.HAS_FFMPEG, "needs ffmpeg")
    def test_only_files_that_fit_the_screen_pass(self):
        self.assertIsNone(self.problem(self.make("fits.mp4", "320x320")))
        self.assertIsNone(self.problem(self.make("fits.jpg", "320x320")))
        self.assertEqual(self.problem(self.make("huge.mp4", "1920x1080")), "wrong size")
        self.assertEqual(self.problem(self.make("huge.jpg", "2000x2000")), "wrong size")
        self.assertEqual(self.problem(self.make("fast.mp4", "320x320", 60)), "wrong video format")
        junk = smoke.TEMP / "junk.mp4"
        junk.write_bytes(b"not a video")
        self.assertEqual(self.problem(junk), "wrong size")


class FileTypes(Fresh):
    def test_an_unknown_type_lists_what_works_and_where_to_add_more(self):
        with self.assertRaises(convert.CleanError) as caught:
            self.studio().add("notes.tiff", b"data")
        for part in (".tiff", "GIF", "PNG", "HEIC", "convert.py"):
            self.assertIn(part, str(caught.exception))


class Trimmer(Fresh):
    @unittest.skipUnless(smoke.HAS_FFMPEG, "needs ffmpeg")
    def test_a_long_gif_keeps_only_the_picked_part(self):
        ffmpeg = convert.resolve_ffmpeg()
        source = smoke.TEMP / "long.gif"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x48:rate=5:duration=45", str(source)], check=True)
        studio = self.studio()
        stem = studio.add("long.gif", source.read_bytes())
        item = studio.item(stem)
        self.assertEqual((item["kind"], round(item["duration"]), item["maxSeconds"]), ("video", 45, 30))
        for start, length, expected in ((10, 5, 5), (40, 30, 5), (0, None, 30), (0, 500, 30)):
            studio.save(stem, "crop", 50, 60, start=start, length=length)
            made = convert.describe(ffmpeg, paths.GALLERY_DIR / f"{stem}.mp4")
            self.assertAlmostEqual(made["duration"], expected, delta=0.3, msg=(start, length))
        self.assertEqual(studio.item(stem)["length"], 30)


class Fit(Fresh):
    def corner_and_middle(self, path):
        from PIL import Image
        with Image.open(path) as picture:
            picture = picture.convert("RGB")
            self.assertEqual(picture.size, (320, 320))
            return picture.getpixel((5, 5)), picture.getpixel((160, 160))

    @unittest.skipUnless(smoke.HAS_FFMPEG and smoke.PIL, "needs ffmpeg and Pillow")
    def test_a_wide_picture_can_be_shown_whole_on_a_background(self):
        from PIL import Image
        for kind in ("png", "jpg", "webp", "bmp"):
            source = smoke.TEMP / f"wide_{kind}.{kind}"
            Image.new("RGB", (640, 200), "red").save(source)
            studio = self.studio()
            stem = studio.add(source.name, source.read_bytes())
            for background, colour, empty in (("none", "#000000", (0, 0, 0)), ("solid", "#0000ff", (0, 0, 255))):
                studio.save(stem, "fit", 50, 60, background, colour)
                corner, middle = self.corner_and_middle(paths.GALLERY_DIR / f"{stem}.jpg")
                for got, wanted in zip(corner + middle, empty + (255, 0, 0)):
                    self.assertAlmostEqual(got, wanted, delta=12, msg=(kind, background, corner, middle))
            self.assertEqual(studio.item(stem)["mode"], "fit")

    @unittest.skipUnless(smoke.HAS_FFMPEG, "needs ffmpeg")
    def test_a_wide_gif_can_be_shown_whole(self):
        ffmpeg = convert.resolve_ffmpeg()
        source = smoke.TEMP / "widegif.gif"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=96x40:rate=5:duration=1", str(source)], check=True)
        studio = self.studio()
        stem = studio.add(source.name, source.read_bytes())
        for background in ("none", "solid", "rainbow"):
            studio.save(stem, "fit", 50, 60, background, "#00ff00")
            made = convert.describe(ffmpeg, paths.GALLERY_DIR / f"{stem}.mp4")
            self.assertEqual((made["width"], made["height"]), (320, 320), background)


class TrimAndSize(Fresh):
    @unittest.skipUnless(smoke.HAS_FFMPEG, "needs ffmpeg")
    def test_short_clips_can_be_trimmed_and_see_through_ones_stay_see_through(self):
        ffmpeg = convert.resolve_ffmpeg()
        source = smoke.TEMP / "short.gif"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=6", str(source)], check=True)
        studio = self.studio()
        stem = studio.add("short.gif", source.read_bytes())
        item = studio.item(stem)
        self.assertEqual(item["kind"], "video")
        self.assertIn(".mp4", item["src"])
        notes = studio.save(stem, "crop", 50, 60, "none", "#000000", None, 2, 3)["notes"]
        self.assertTrue(any("kept 3s of 6s" in note for note in notes), notes)
        with unittest.mock.patch.object(convert, "has_transparency", return_value=True):
            item = studio.item(stem)
        self.assertIn(".webm", item["src"])
        self.assertTrue((paths.LIBRARY_DIR / f"preview_{stem}.webm").stat().st_size > 0)

    @unittest.skipUnless(smoke.HAS_FFMPEG, "needs ffmpeg")
    def test_too_big_can_lose_quality_or_length(self):
        ffmpeg = convert.resolve_ffmpeg()
        source = smoke.TEMP / "noisy.mp4"
        subprocess.run([ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "nullsrc=size=320x320:rate=20:duration=12",
                        "-vf", "geq=random(1)*255:128:128", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", str(source)], check=True)
        config = dict(self.studio().config, max_file_mb=3)
        for smaller, shortened in (("quality", False), ("length", True)):
            target, notes, _ = convert.clean_one(ffmpeg, source, smoke.TEMP / f"{smaller}.mp4", config, smaller=smaller)
            self.assertLessEqual(target.stat().st_size, 3 * 1024 * 1024)
            seconds = convert.describe(ffmpeg, target)["duration"]
            self.assertEqual(seconds < 11, shortened, (smaller, seconds, notes))


class Unready(Fresh):
    def test_a_file_that_does_not_fit_is_never_sent_and_is_named(self):
        self.gif("Huge.mp4")
        self.gif("Good.mp4")
        self.gif("Dropped.gif")
        with mock.patch.object(convert, "screen_problem", side_effect=lambda f, path, *a: "wrong size" if path.name == "Huge.mp4" else None):
            player = self.player()
            player.on_start(time.time())
            for _ in range(4):
                player.on_timer(time.time())
        self.assertNotIn("Huge.mp4", self.screen.received)
        self.assertNotIn("Dropped.gif", self.screen.received)
        self.assertIn("Good.mp4", self.screen.received)
        text = " ".join(self.warnings())
        self.assertIn("Huge.mp4", text)
        self.assertIn("Dropped.gif", text)


class Thumbnails(Fresh):
    def test_a_gif_that_is_not_saved_yet_shows_its_picture(self):
        studio = self.studio()
        studio.add("wide.png", smoke.WIDE_PICTURE)
        item = studio.list_items()[0]
        self.assertEqual((item["saved"], item["kind"]), (False, "image"))
        self.assertTrue(item["url"].startswith("/media/original/"))


class Warnings(Fresh):
    def record(self, stem, folder):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{stem}.png").write_bytes(smoke.WIDE_PICTURE)
        meta = json.loads(paths.META_FILE.read_text()) if paths.META_FILE.exists() else {}
        meta[stem] = {"original": f"{stem}.png", "size": len(smoke.WIDE_PICTURE), "folder": str(folder)}
        paths.META_FILE.write_text(json.dumps(meta))

    def test_screen_staying_on_can_be_hidden_and_shown_again(self):
        settings.save_config({"screen_off_when_pc_off": False})
        self.assertIn("stay lit", self.warnings()[0])
        self.hide_all()
        self.assertEqual(self.warnings(), [])
        self.assertEqual(self.studio().status()["hidden"], 1)
        self.studio().restore_warnings()
        self.assertEqual(len(self.warnings()), 1)

    def test_an_unreachable_folder_is_one_warning_per_folder(self):
        first = Path(tempfile.mkdtemp(dir=smoke.TEMP)) / "usb stick"
        self.record("Cat", first)
        settings.save_config({"originals_folder": str(first)})
        self.assertEqual(self.warnings(), [])
        shutil.rmtree(first)
        (text,) = self.warnings()
        self.assertIn(str(first), text)
        self.hide_all()
        self.assertEqual(self.warnings(), [])
        settings.save_config({"originals_folder": str(first.parent / "other stick")})
        (text,) = self.warnings()
        self.assertIn("other stick", text)

    def test_missing_originals_are_grouped_and_a_new_one_is_new(self):
        folder = Path(tempfile.mkdtemp(dir=smoke.TEMP))
        for stem in ("Cat", "Dog", "Eel"):
            self.record(stem, folder)
        (folder / "Cat.png").unlink()
        (folder / "Dog.png").unlink()
        (text,) = self.warnings()
        self.assertIn("Cat", text)
        self.assertIn("Dog", text)
        self.hide_all()
        self.assertEqual(self.warnings(), [])
        (folder / "Eel.png").unlink()
        (text,) = self.warnings()
        self.assertIn("Eel", text)
        self.assertNotIn("Cat", text)

    def test_a_damaged_settings_file_is_kept_and_normal_settings_used(self):
        paths.CONFIG_FILE.write_text('{"originals_folder": "C:\\Users')
        self.assertEqual(settings.load_config()["interval_minutes"], 15)
        (copy,) = settings.damaged_copies(paths.CONFIG_FILE)
        settings.save_config({"interval_minutes": 30})
        self.assertIn(str(copy), self.warnings()[0])
        self.hide_all()
        self.assertEqual(self.warnings(), [])

    def test_a_value_that_cannot_be_used_falls_back(self):
        paths.CONFIG_FILE.write_text('\ufeff{"interval_minutes": "often", "fps": null, "port": "1024"}', encoding="utf-8")
        config = settings.load_config()
        self.assertEqual((config["interval_minutes"], config["fps"], config["port"]), (15, 20, 1024))
        self.assertEqual(self.studio().get_settings()["interval_minutes"], 15)
        self.assertEqual(len(self.warnings()), 2)

    def test_a_damaged_record_loses_no_gif(self):
        (paths.ORIGINALS_DIR / "Cat.png").write_bytes(smoke.WIDE_PICTURE)
        self.gif("Cat.jpg")
        paths.META_FILE.write_text("{ broken")
        studio = self.studio()
        (item,) = studio.list_items()
        self.assertEqual((item["id"], item["hasOriginal"]), ("Cat", True))
        (copy,) = settings.damaged_copies(paths.META_FILE)
        self.assertEqual(copy.read_text(), "{ broken")
        self.assertIn(str(copy), self.warnings()[0])

    def test_nonsense_in_one_record_does_not_break_the_others(self):
        (paths.ORIGINALS_DIR / "Cat.png").write_bytes(smoke.WIDE_PICTURE)
        self.gif("Dog.mp4")
        paths.META_FILE.write_text(json.dumps({"Cat": 5, "Dog": {"added": "yesterday", "position": [1], "seconds": "x"}}))
        studio = self.studio()
        self.assertEqual({item["id"] for item in studio.list_items()}, {"Cat", "Dog"})
        self.assertEqual(library.read_meta()["Dog"], {})

    def test_port_in_use_is_mentioned(self):
        player = self.player()
        player.listening = False
        player.keep_alive()
        self.assertIn("next timer change", self.warnings()[0])

    def test_missing_converter_cannot_be_hidden(self):
        studio = self.studio()
        studio.ffmpeg_found = False
        (item,) = studio.status()["warnings"]
        self.assertEqual(item["keys"], [])

    def test_the_window_can_hide_and_restore(self):
        settings.save_config({"screen_off_when_pc_off": False})
        web = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(self.studio(), "/secret"))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)

        def call(path, body=None):
            data = json.dumps(body).encode() if body is not None else None
            with smoke.WEB.open(f"http://127.0.0.1:{web.server_address[1]}/secret/api/{path}", data=data) as reply:
                return json.loads(reply.read())

        keys = [key for item in call("status")["warnings"] for key in item["keys"]]
        self.assertIn("screen-stays-on", keys)
        call("warnings/hide", {"keys": keys})
        self.assertNotIn("screen-stays-on", json.dumps(call("status")["warnings"]))
        self.assertEqual(json.loads(notices.DISMISSED_FILE.read_text()), keys)
        call("warnings/restore", {})
        self.assertIn("screen-stays-on", json.dumps(call("status")["warnings"]))


class PlainWords(Fresh):
    def setUp(self):
        super().setUp()
        log = logging.getLogger("studio")
        self.addCleanup(setattr, log, "handlers", list(log.handlers))
        log.handlers = []
        server.setup_logging()
        self.addCleanup(lambda: [handler.close() for handler in log.handlers])

    def test_unexpected_problems_are_logged_not_shown(self):
        text = server.plain_words(KeyError("secret_internal_name"))
        self.assertNotIn("secret_internal_name", text)
        self.assertIn(str(paths.STUDIO_LOG), text)
        self.assertIn("secret_internal_name", paths.STUDIO_LOG.read_text())

    def test_converter_messages_are_logged_not_shown(self):
        error = convert.failed("moov atom not found 0x55d")
        self.assertNotIn("moov", str(error))
        self.assertIn(str(paths.STUDIO_LOG), str(error))
        self.assertIn("moov", paths.STUDIO_LOG.read_text())

    @unittest.skipUnless(smoke.HAS_FFMPEG, "needs ffmpeg")
    def test_a_preview_that_fails_only_affects_that_video(self):
        studio = self.studio()
        clip = paths.DATA_DIR / "clip.mkv"
        subprocess.run([studio.ffmpeg, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                              "testsrc=size=64x48:duration=1", str(clip)], check=True)
        stem = studio.add("clip.mkv", clip.read_bytes())
        other = studio.add("still.png", smoke.WIDE_PICTURE)
        with mock.patch.object(convert, "make_preview", side_effect=convert.CleanError("could not make a preview of this video")):
            item = studio.item(stem)
            self.assertEqual((item["hasOriginal"], item["previewFailed"]), (False, True))
            self.assertEqual(item["problem"], "Could not make a preview of this video.")
            self.assertTrue(studio.item(other)["hasOriginal"])


if __name__ == "__main__":
    unittest.main()
