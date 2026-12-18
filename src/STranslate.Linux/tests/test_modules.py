import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import config
import history
import hotkeys
import ocr
import screenshot
import translators


class ConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_dir = config.CONFIG_DIR
        self.old_file = config.CONFIG_FILE
        config.CONFIG_DIR = Path(self.tmp.name) / "config"
        config.CONFIG_FILE = config.CONFIG_DIR / "config.json"

    def tearDown(self):
        config.CONFIG_DIR = self.old_dir
        config.CONFIG_FILE = self.old_file
        self.tmp.cleanup()

    def test_defaults_and_roundtrip(self):
        data = config.load_config()
        self.assertEqual(data["source_lang"], "auto")
        self.assertEqual(data["target_lang"], "zh-CN")
        data["backend"] = "mymemory"
        data["hotkeys"]["ocr"] = "F9"
        config.save_config(data)
        loaded = config.load_config()
        self.assertEqual(loaded["backend"], "mymemory")
        self.assertEqual(loaded["hotkeys"]["ocr"], "F9")

    def test_long_timeout_migrates_to_six_seconds(self):
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config.CONFIG_FILE.write_text(
            json.dumps({"timeout": 12, "hotkeys": {"clipboard_translate": "F9"}}),
            encoding="utf-8",
        )
        loaded = config.load_config()
        self.assertEqual(loaded["timeout"], 6)

    def test_old_translate_hotkey_migrates_to_alt_d(self):
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config.CONFIG_FILE.write_text(
            json.dumps({"hotkeys": {"translate": "Return", "ocr": "Alt+S"}}),
            encoding="utf-8",
        )
        loaded = config.load_config()
        self.assertEqual(loaded["hotkeys"]["selection_translate"], "Alt+D")
        self.assertEqual(loaded["hotkeys"]["clipboard_translate"], "Alt+Shift+D")
        self.assertEqual(loaded["hotkeys"]["ocr"], "Alt+S")
        self.assertNotIn("translate", loaded["hotkeys"])

    def test_legacy_alt_d_migrates_to_selection(self):
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config.CONFIG_FILE.write_text(
            json.dumps({"hotkeys": {"clipboard_translate": "Alt+D", "ocr": "F9"}}),
            encoding="utf-8",
        )
        loaded = config.load_config()
        self.assertEqual(loaded["hotkeys"]["selection_translate"], "Alt+D")
        self.assertEqual(loaded["hotkeys"]["clipboard_translate"], "Alt+Shift+D")
        self.assertEqual(loaded["hotkeys"]["ocr"], "F9")

    def test_custom_clipboard_hotkey_is_preserved(self):
        config.CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        config.CONFIG_FILE.write_text(
            json.dumps({"hotkeys": {"clipboard_translate": "F10"}}),
            encoding="utf-8",
        )
        loaded = config.load_config()
        self.assertEqual(loaded["hotkeys"]["selection_translate"], "Alt+D")
        self.assertEqual(loaded["hotkeys"]["clipboard_translate"], "F10")


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_dir = history.DATA_DIR
        self.old_path = history.DB_PATH
        history.DATA_DIR = Path(self.tmp.name) / "data"
        history.DB_PATH = history.DATA_DIR / "history.db"

    def tearDown(self):
        history.DATA_DIR = self.old_dir
        history.DB_PATH = self.old_path
        self.tmp.cleanup()

    def test_add_recent_clear(self):
        history.add("en", "zh-CN", "hello", "你好", "google")
        rows = history.recent()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["source_text"], "hello")
        self.assertEqual(rows[0]["translated_text"], "你好")
        history.clear()
        self.assertEqual(history.recent(), [])


class TranslatorTest(unittest.TestCase):
    def setUp(self):
        self.original = dict(translators.TRANSLATORS)

    def tearDown(self):
        translators.TRANSLATORS.clear()
        translators.TRANSLATORS.update(self.original)

    def test_split_text_respects_limit(self):
        chunks = translators.split_text("aaa\nbbbb\ncc", limit=5)
        self.assertTrue(all(len(chunk) <= 5 for chunk in chunks))
        self.assertEqual("\n".join(chunks).replace("\n", ""), "aaabbbbcc")

    def test_translate_uses_selected_backend(self):
        translators.TRANSLATORS["google"] = lambda *args: "译文"
        result, backend = translators.translate("hello", backend="google")
        self.assertEqual(result, "译文")
        self.assertEqual(backend, "google")

    def test_translate_falls_back(self):
        def boom(*args):
            raise RuntimeError("网络失败")

        translators.TRANSLATORS["google"] = boom
        translators.TRANSLATORS["google_alt"] = boom
        translators.TRANSLATORS["mymemory"] = boom
        translators.TRANSLATORS["microsoft"] = lambda *args: "回退译文"
        result, backend = translators.translate("hello")
        self.assertEqual(result, "回退译文")
        self.assertEqual(backend, "microsoft")


class HotkeyTest(unittest.TestCase):
    def test_parse_hotkey_spec(self):
        modifiers, key = hotkeys.parse_hotkey_spec("Ctrl+Alt+T")
        self.assertEqual(modifiers, ["Control", "Alt"])
        self.assertEqual(key, "T")

    def test_empty_hotkey_is_allowed(self):
        self.assertEqual(hotkeys.parse_hotkey_spec(""), ([], ""))

    def test_keybinder_accelerator(self):
        self.assertEqual(hotkeys.to_keybinder_accel("Alt+D"), "<Alt>d")

    def test_reject_unknown_modifier(self):
        with self.assertRaises(ValueError):
            hotkeys.parse_hotkey_spec("Foo+Bar")


class ScreenshotTest(unittest.TestCase):
    def test_selection_rectangle_converts_monitor_offset(self):
        class FakeWindow:
            def get_root_coords(self, x, y):
                return x + 1920, y + 72

        self.assertEqual(
            screenshot.root_rectangle(FakeWindow(), 10, 20, 100, 50),
            (1930, 92, 100, 50),
        )

    def test_capture_uses_logical_coordinates(self):
        class FakePixbuf:
            def savev(self, path, image_format, keys, values):
                with open(path, "wb") as handle:
                    handle.write(b"png")

        root = object()
        with mock.patch.object(
            screenshot.Gdk, "get_default_root_window", return_value=root
        ), mock.patch.object(
            screenshot.Gdk, "pixbuf_get_from_window", return_value=FakePixbuf()
        ) as capture:
            path = screenshot.capture_region(10, 20, 100, 50)
            self.assertEqual(capture.call_args[0][1:], (10, 20, 100, 50))
            os.remove(path)

    def test_monitor_rect_at_picks_monitor_under_pointer(self):
        monitors = [(0, 72, 1920, 1080), (1920, 0, 1920, 1080)]
        self.assertEqual(
            screenshot.monitor_rect_at(2000, 100, monitors), (1920, 0, 1920, 1080)
        )
        self.assertEqual(
            screenshot.monitor_rect_at(100, 200, monitors), (0, 72, 1920, 1080)
        )
        self.assertIsNone(screenshot.monitor_rect_at(5000, 500, monitors))

    def test_pointer_monitor_rect_uses_pointer_position(self):
        class FakeGeometry:
            x, y, width, height = 1920, 0, 1920, 1080

        class FakeMonitor:
            def get_geometry(self):
                return FakeGeometry()

        class FakeDisplay:
            def get_monitor_at_point(self, x, y):
                self.point = (x, y)
                return FakeMonitor()

        display = FakeDisplay()
        with mock.patch.object(
            screenshot, "pointer_position", return_value=(2000, 100)
        ), mock.patch.object(
            screenshot.Gdk.Display, "get_default", return_value=display
        ):
            self.assertEqual(
                screenshot.pointer_monitor_rect(), (1920, 0, 1920, 1080)
            )
        self.assertEqual(display.point, (2000, 100))

    def test_pointer_monitor_rect_is_none_without_display(self):
        with mock.patch.object(
            screenshot, "pointer_position", return_value=None
        ), mock.patch.object(
            screenshot.Gdk.Display, "get_default", return_value=None
        ):
            self.assertIsNone(screenshot.pointer_monitor_rect())

    def test_selector_window_is_moved_to_pointer_monitor(self):
        class FakeWindow:
            def __init__(self):
                self.moved_to = None
                self.fullscreened = False

            def set_size_request(self, width, height):
                pass

            def move(self, x, y):
                self.moved_to = (x, y)

            def fullscreen(self):
                self.fullscreened = True

        window = FakeWindow()
        with mock.patch.object(
            screenshot, "pointer_monitor_rect", return_value=(1920, 0, 1920, 1080)
        ):
            screenshot.place_on_pointer_monitor(window)
        self.assertEqual(window.moved_to, (1920, 0))
        self.assertTrue(window.fullscreened)

    def test_virtual_desktop_rect_covers_all_monitors(self):
        class FakeRoot:
            def get_width(self):
                return 3840

            def get_height(self):
                return 1152

        with mock.patch.object(
            screenshot.Gdk, "get_default_root_window", return_value=FakeRoot()
        ):
            self.assertEqual(screenshot.virtual_desktop_rect(), (0, 0, 3840, 1152))

    def test_virtual_desktop_rect_is_none_without_root(self):
        with mock.patch.object(
            screenshot.Gdk, "get_default_root_window", return_value=None
        ):
            self.assertIsNone(screenshot.virtual_desktop_rect())

    def test_place_on_rect_sets_size_and_position(self):
        class FakeWindow:
            def __init__(self):
                self.size_request = None
                self.moved_to = None

            def set_size_request(self, width, height):
                self.size_request = (width, height)

            def move(self, x, y):
                self.moved_to = (x, y)

        window = FakeWindow()
        screenshot.place_on_rect(window, (0, 0, 3840, 1152))
        self.assertEqual(window.size_request, (3840, 1152))
        self.assertEqual(window.moved_to, (0, 0))

    def test_window_covers_detects_rejected_span(self):
        class FakeGeometry:
            x, y, width, height = 0, 0, 1920, 1080

        class FakeGdkWindow:
            def get_geometry(self):
                return FakeGeometry()

        class FakeWindow:
            def get_window(self):
                return FakeGdkWindow()

        self.assertFalse(
            screenshot.window_covers(FakeWindow(), (0, 0, 3840, 1152))
        )

    def test_window_covers_accepts_full_span(self):
        class FakeGeometry:
            x, y, width, height = 0, 0, 3840, 1152

        class FakeGdkWindow:
            def get_geometry(self):
                return FakeGeometry()

        class FakeWindow:
            def get_window(self):
                return FakeGdkWindow()

        self.assertTrue(
            screenshot.window_covers(FakeWindow(), (0, 0, 3840, 1152))
        )

    def test_place_on_pointer_monitor_clears_previous_size_request(self):
        class FakeWindow:
            def __init__(self):
                self.size_request = None
                self.moved_to = None
                self.fullscreened = False

            def set_size_request(self, width, height):
                self.size_request = (width, height)

            def move(self, x, y):
                self.moved_to = (x, y)

            def fullscreen(self):
                self.fullscreened = True

        window = FakeWindow()
        with mock.patch.object(
            screenshot, "pointer_monitor_rect", return_value=(1920, 0, 1920, 1080)
        ):
            screenshot.place_on_pointer_monitor(window)
        self.assertEqual(window.size_request, (-1, -1))
        self.assertEqual(window.moved_to, (1920, 0))
        self.assertTrue(window.fullscreened)


class OcrTest(unittest.TestCase):
    def setUp(self):
        self.old_available = ocr.is_available
        self.old_languages = ocr.available_languages
        self.old_run = ocr.subprocess.run

    def tearDown(self):
        ocr.is_available = self.old_available
        ocr.available_languages = self.old_languages
        ocr.subprocess.run = self.old_run

    def test_recognize(self):
        ocr.is_available = lambda: True
        ocr.available_languages = lambda: {"chi_sim", "eng"}
        finished = subprocess.CompletedProcess([], 0, "识别文本\n".encode("utf-8"), b"")
        ocr.subprocess.run = lambda *args, **kwargs: finished
        self.assertEqual(ocr.recognize("/tmp/fake.png"), "识别文本")

    def test_quality_prefers_chinese_over_latin_garbage(self):
        chinese = "安全保密数智化演进:\n范式思考与工程路径"
        garbage = "ce aS eee aL\nOe ee oe Me tics"
        self.assertGreater(ocr.quality(chinese), ocr.quality(garbage))

    def test_recognize_picks_chinese_candidate_over_garbage(self):
        ocr.is_available = lambda: True
        ocr.available_languages = lambda: {"chi_sim", "eng"}
        outputs = [
            "ce aS eee aL\nOe ee oe Me tics",  # eng / psm6 乱码
            "ll\npar hs",                       # eng / psm3 乱码
            "安全保密数智化演进:\n范式思考与工程路径",  # 正确中文
        ]
        call = {"index": 0}
        def fake_run(*args, **kwargs):
            text = outputs[call["index"] % len(outputs)]
            call["index"] += 1
            return subprocess.CompletedProcess([], 0, text.encode("utf-8"), b"")
        ocr.subprocess.run = fake_run
        self.assertEqual(ocr.recognize("/tmp/fake.png"), outputs[2])


if __name__ == "__main__":
    unittest.main()
