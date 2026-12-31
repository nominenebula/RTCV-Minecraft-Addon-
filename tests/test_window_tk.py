"""The classic Tk window driving the worker. The window is hidden and dialogs are replaced, so
nothing appears on screen and nothing waits for a click."""
import os
import time
import tkinter as tk
import unittest
from unittest import mock

import sandbox
import cs_common
import cs_paths
import cs_settings
import cs_ui_tk as cs_ui


class Window(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        s = cs_settings.load_settings()
        s.update(sandbox.TEST_SETTINGS)
        s["target_successes"] = 1
        s["hotkeys"]["enabled"] = False
        cs_settings.save_settings(s)
        cs_paths.CAL_FILE.write_text('{"blast": [0, 0]}', encoding="utf-8")
        os.environ["CS_ENGINE"] = sandbox.ENGINE_SPEC
        self.dialogs = []
        self.answer = False
        for name in ("showinfo", "showerror", "askyesno"):
            p = mock.patch.object(cs_ui.messagebox, name, side_effect=self.dialog)
            p.start()
            self.addCleanup(p.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = cs_ui.App(self.root)

    def tearDown(self):
        if not self.window_gone():
            self.app.finish_close()          # the window's own way out
        self.app.worker.wait(10)
        os.environ.pop("CS_ENGINE", None)
        sandbox.kill_fake_games()

    def dialog(self, *args, **kwargs):
        self.dialogs.append(args)
        return self.answer

    def pump(self, until, timeout):
        end = time.time() + timeout
        while time.time() < end:
            try:
                self.root.update()
            except tk.TclError:          # the window has been closed
                return until()
            if until():
                return True
            time.sleep(0.03)
        return False

    def window_gone(self):
        try:
            return not self.root.winfo_exists()
        except tk.TclError:
            return True

    def log_text(self):
        return self.app.logbox.get("1.0", "end")

    def idle(self):
        return str(self.app.start_btn["state"]) == "normal"

    def test_start_runs_through_the_worker(self):
        with sandbox.fake_game("good"):
            self.app.do_start()
            self.assertTrue(self.app.worker.busy)
            self.assertFalse(self.idle())
            self.assertTrue(self.pump(self.idle, 60), self.log_text()[-1500:])
        self.assertEqual(self.app.stats_var.get(), "Attempts: 1    Good: 1    Failed: 0")
        self.assertEqual(self.app.runlist.size(), 1)
        self.assertIn("SUCCESS", self.log_text())
        self.assertEqual(self.dialogs, [])

    def test_stop_ends_the_run_and_its_game(self):
        with sandbox.fake_game("never_join"):
            self.app.do_start()
            self.assertTrue(self.pump(lambda: bool(sandbox.fake_games()), 30), self.log_text()[-1500:])
            self.app.do_stop()
            self.assertTrue(self.pump(self.idle, 30), self.log_text()[-1500:])
        self.assertIn("Stopped.", self.log_text())
        self.assertEqual(sandbox.fake_games(), [])
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_one_bad_message_does_not_stop_the_window(self):
        self.app.q.put(("stats", None))           # can't be shown
        self.app.q.put(("log", "still alive"))
        self.assertTrue(self.pump(lambda: "still alive" in self.log_text(), 5))
        self.assertIn("Window problem showing a 'stats' message", self.log_text())

    def test_log_keeps_only_recent_lines(self):
        for i in range(cs_ui.MAX_LOG_LINES + 300):
            self.app.log(f"line {i}")
        lines = int(self.app.logbox.index("end-1c").split(".")[0])
        self.assertLessEqual(lines, cs_ui.MAX_LOG_LINES + 1)
        self.assertIn(f"line {cs_ui.MAX_LOG_LINES + 299}", self.log_text())

    def test_leftovers_are_offered_and_deleted_on_yes(self):
        junk = cs_paths.FILESTUB_DIR / "target.jar_corrupted_2026-11-12_17-26-14.jar"
        junk.write_bytes(b"x" * 1000)
        self.answer = True
        self.app.scan_leftovers()
        self.assertTrue(self.pump(lambda: not junk.exists(), 10))
        self.assertIn("corrupted jars left in FileStub's folder", self.dialogs[0][1])
        self.assertTrue(cs_paths.TARGET_JAR.exists())

    def test_close_during_a_run_stops_it_first(self):
        self.answer = True                         # "Stop it and close?" -> yes
        with sandbox.fake_game("never_join"):
            self.app.do_start()
            self.assertTrue(self.pump(lambda: bool(sandbox.fake_games()), 30))
            self.app.on_close()
            closed = self.pump(self.window_gone, 20)
        self.assertTrue(closed)
        self.assertFalse(self.app.worker.busy)
        self.assertEqual(sandbox.fake_games(), [])


if __name__ == "__main__":
    unittest.main()
