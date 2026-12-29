import glob
import os
import sys
import tempfile
import unittest

SRC_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if SRC_ROOT not in sys.path:
    sys.path.insert(0, SRC_ROOT)

import core.elevation as elevation


def _read_src(*parts):
    with open(os.path.join(SRC_ROOT, *parts), "r", encoding="utf-8") as fh:
        return fh.read()


class ElevationAuditTests(unittest.TestCase):
    def test_run_elevated_python_cleans_temp_dir(self):
        before = set(glob.glob(os.path.join(tempfile.gettempdir(), "renik_elev_*")))
        res = elevation.run_elevated_python("RESULT = 40 + 2", timeout=10.0)
        after = set(glob.glob(os.path.join(tempfile.gettempdir(), "renik_elev_*")))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["output"], "42")
        self.assertEqual(after - before, set())


class CapabilityPackAuditTests(unittest.TestCase):
    def test_shell_command_rejects_empty_and_newlines(self):
        src = _read_src("core", "capability_pack.py")
        self.assertIn("MAX_BRIDGE_BYTES = 16 * 1024 * 1024", src)
        self.assertIn("RENIK_BRIDGE_TOKEN", src)
        ns = {"sys": sys}
        start = src.index("    @staticmethod\n    def _shell_command(command):")
        end = src.index("    def _tool_automation_delete", start)
        fn_src = "\n".join(line[4:] for line in src[start:end].splitlines())
        exec(fn_src.replace("@staticmethod\n", ""), ns)
        fn = ns["_shell_command"]
        self.assertEqual(fn("echo hi")[-1], "echo hi")
        with self.assertRaises(ValueError):
            fn("   ")
        with self.assertRaises(ValueError):
            fn("echo ok\nrm -rf /")
        with self.assertRaises(ValueError):
            fn("echo ok\x00bad")


class UIAuditFixesTests(unittest.TestCase):
    def test_chat_header_bar_has_no_hardcoded_path(self):
        src = _read_src("ui", "chat_header_bar.py")
        self.assertNotIn('QPushButton("c:\\\\RenikAI_v0.8.0")', src)
        self.assertNotIn('setText("c:\\\\RenikAI_v0.8.0")', src)
        self.assertIn("self.cloud_btn.setToolTip", src.split("def retranslate_ui")[1])

    def test_media_background_does_not_autostart_timer_before_reload(self):
        src = _read_src("ui", "media_background.py")
        init_body = src.split("def _default_path")[0]
        self.assertNotIn("self.animation.start(", init_body)
        self.assertIn("self.animation.setInterval(", init_body)

    def test_main_window_pauses_media_background_and_avatar_on_minimize(self):
        src = _read_src("ui", "main_window.py")
        ce = src.split("def changeEvent(self, event):")[1].split("def hideEvent(self, event):")[0]
        self.assertIn("media_background", ce)
        self.assertIn("frame_timer", ce)
        self.assertIn("voice_card", ce)

    def test_theme_engine_ai_bubble_has_high_readability_opacity(self):
        src = _read_src("ui", "theme_engine.py")
        self.assertIn("rgba(13, 17, 26, 0.88)", src)
        self.assertIn("rgba(13, 17, 25, 0.90)", src)
        self.assertNotIn("rgba(13, 17, 26, 0.66)", src)


if __name__ == "__main__":
    unittest.main(verbosity=2)
