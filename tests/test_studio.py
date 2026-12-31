"""The Qt window, drawn off-screen (nothing appears on the desktop) with dialogs replaced.
Runs go through the real worker with the sandbox engine (fake RTC, fake game)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import subprocess  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import sandbox  # noqa: E402
import cs_common  # noqa: E402
import cs_paths  # noqa: E402
import cs_settings  # noqa: E402
import cs_theme  # noqa: E402
from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

APP = QApplication.instance() or QApplication([])
from studio import style  # noqa: E402
from studio.window import PAGES, MainWindow  # noqa: E402


class Studio(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        s = cs_settings.load_settings()
        s.update(sandbox.TEST_SETTINGS)
        s["target_successes"] = 1
        s["hotkeys"]["enabled"] = False
        cs_settings.save_settings(s)
        cs_paths.CAL_FILE.write_text('{"blast": [10, 20]}', encoding="utf-8")
        os.environ["CS_ENGINE"] = sandbox.ENGINE_SPEC
        self.dialogs = []
        self.reply = QMessageBox.No
        for name in ("information", "question", "critical", "warning"):
            p = mock.patch.object(QMessageBox, name, side_effect=self.dialog)
            p.start()
            self.addCleanup(p.stop)
        self.win = MainWindow()
        self.win.show()
        self.ctl = self.win.ctl
        self.run_page = self.win.pages["Run"]
        self.pump(lambda: False, 0.3)

    def tearDown(self):
        self.win.closed_for_real = True
        self.win.close()
        self.ctl.worker.wait(10)
        os.environ.pop("CS_ENGINE", None)
        sandbox.kill_fake_games()
        self.win.deleteLater()
        self.pump(lambda: False, 0.05)

    def dialog(self, *args, **_kw):
        self.dialogs.append(args[1:3])
        return self.reply

    def pump(self, until, timeout):
        end = time.time() + timeout
        while time.time() < end:
            APP.processEvents()
            if until():
                return True
            time.sleep(0.02)
        return until()

    def log_text(self):
        return self.win.pages["Log"].text()

    def idle(self):
        return not self.ctl.busy and self.run_page.start_btn.isEnabled()

    # ---- basics ----
    def test_pages_and_readiness(self):
        for name in PAGES:
            self.win.go(name)
            self.assertIs(self.win.stack.currentWidget(), self.win.pages[name])
        self.assertEqual(self.ctl.missing_steps(), [])
        self.assertIn("Ready", self.win.ready_btn.text())
        self.assertTrue(self.run_page.banner.isHidden())
        cs_paths.CAL_FILE.unlink()
        self.ctl.setup_changed.emit()
        self.pump(lambda: False, 0.1)
        self.assertFalse(self.run_page.banner.isHidden())
        self.assertFalse(self.run_page.start_btn.isEnabled())
        self.assertIn("1 step left", self.win.ready_btn.text())

    def test_a_run_from_start_to_kept(self):
        with sandbox.fake_game("good"):
            self.run_page.start_btn.click()
            self.assertTrue(self.ctl.busy)
            self.assertTrue(self.pump(lambda: self.idle() and self.ctl.session.attempts == 1, 60),
                            self.log_text()[-1500:])
        t = self.run_page.tiles
        self.assertEqual((t["attempts"].value.text(), t["good"].value.text(), t["thrown"].value.text()),
                         ("1", "1", "0"))
        self.assertEqual(t["rate"].value.text(), "100%")
        self.assertTrue(self.pump(lambda: self.win.pages["Runs"].list.count() == 1, 10))
        self.assertIn("SUCCESS", self.log_text())
        self.assertIsNone(self.run_page.stepper.current)
        self.assertEqual(self.dialogs, [])
        recent = self.run_page.recent.inner.findChildren(type(self.run_page.status_lbl))
        self.assertTrue(any("Good run" in r.text() for r in recent))

    def test_stop_button_ends_the_run_and_game(self):
        with sandbox.fake_game("never_join"):
            self.run_page.start_btn.click()
            self.assertTrue(self.pump(lambda: bool(sandbox.fake_games()), 30), self.log_text()[-1500:])
            self.assertTrue(self.run_page.stop_btn.isEnabled())
            self.run_page.stop_btn.click()
            self.assertTrue(self.pump(self.idle, 30), self.log_text()[-1500:])
        self.assertIn("Stopped.", self.log_text())
        self.assertEqual(sandbox.fake_games(), [])
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_close_during_a_run_stops_it_first(self):
        self.reply = QMessageBox.Yes
        with sandbox.fake_game("never_join"):
            self.run_page.start_btn.click()
            self.assertTrue(self.pump(lambda: bool(sandbox.fake_games()), 30))
            self.win.close()
            self.assertTrue(self.pump(lambda: not self.win.isVisible(), 20))
        self.assertFalse(self.ctl.busy)
        self.assertEqual(sandbox.fake_games(), [])

    def second_window(self):
        w = MainWindow()
        w.show()
        self.addCleanup(lambda: (setattr(w, "closed_for_real", True), w.close()))
        self.pump(lambda: False, 0.3)
        return w

    def test_first_start_opens_setup_and_says_what_is_left(self):
        cs_paths.CAL_FILE.unlink()
        w = self.second_window()
        self.assertIs(w.stack.currentWidget(), w.pages["Setup"])
        self.assertIn("calibrate the Blast button", w.pages["Log"].text())
        self.assertIs(self.win.stack.currentWidget(), self.win.pages["Run"])   # everything was ready

    def test_missing_add_ons_are_a_setup_step(self):
        with mock.patch.object(cs_common, "missing_addons", lambda: ["pyautogui"]):
            w = self.second_window()
        self.assertIn("install Python's add-ons", w.ctl.missing_steps())
        self.assertFalse(w.pages["Setup"].s_addons.isHidden())
        self.assertIn("pyautogui", w.pages["Setup"].addons_lbl.text())
        self.assertTrue(self.win.pages["Setup"].s_addons.isHidden())

    def test_a_target_jar_of_another_version_is_named(self):
        import zipfile
        with zipfile.ZipFile(cs_paths.TARGET_JAR, "a") as z:
            z.writestr("version.json", '{"id": "1.21.1"}')
        self.ctl.setup_changed.emit()
        self.pump(lambda: False, 0.1)
        self.assertIn("press Reinstall (target.jar is Minecraft 1.21.1, not 1.20)", self.ctl.missing_steps())
        self.win.pages["Setup"].refresh()
        self.assertEqual(self.win.pages["Setup"].s_install.chip.text(), "target.jar is 1.21.1: press Reinstall")
        self.assertFalse(self.run_page.start_btn.isEnabled())

    def test_watchdog_stops_a_runaway_run(self):
        with sandbox.fake_game("never_join"):
            self.run_page.start_btn.click()
            self.assertTrue(self.pump(lambda: bool(sandbox.fake_games()), 30))
            self.ctl.q.put(("_watchdog", "the game's log has grown to 2.0 GB (the limit is 1024 MB)"))
            self.assertTrue(self.pump(self.idle, 20), self.log_text()[-1500:])
        self.assertIn("Watchdog: the game's log has grown", self.log_text())
        self.assertEqual(sandbox.fake_games(), [])
        self.assertTrue(self.pump(lambda: any(d[0] == "Watchdog" for d in self.dialogs), 3))

    # ---- the Run page from messages ----
    def test_live_screenshot_and_failure_breakdown(self):
        png = sandbox.ROOT / "shot_1.png"
        img = QImage(320, 180, QImage.Format_RGB32)
        img.fill(QColor("#336699"))
        img.save(str(png))
        q = self.ctl.q
        q.put(("attempt_start", {"n": 4, "run_id": "a.b.c"}))
        q.put(("stage", "capture"))
        q.put(("shot", str(png)))
        self.assertTrue(self.pump(lambda: self.run_page.live.pixmap is not None, 5))
        self.assertEqual(self.run_page.live.caption, "Attempt 4 · screenshot")
        self.assertEqual(self.run_page.stepper.current, "capture")
        for n in range(5):
            q.put(("attempt_done", {"n": n, "run_id": f"a.b.{n}", "ok": False,
                                    "reason": "crashed during startup", "seconds": 9, "kept": None}))
        self.assertTrue(self.pump(lambda: self.ctl.session.attempts == 5, 5))
        self.assertEqual(self.run_page.bars.rows, [("Crashed while starting", 5)])
        self.assertIn("too strong", self.run_page.hint.text())

    def test_one_bad_message_is_skipped(self):
        self.ctl.q.put(("attempt_done", None))
        self.ctl.q.put(("log", "still alive"))
        self.assertTrue(self.pump(lambda: "still alive" in self.log_text(), 5))
        self.assertIn("Window problem handling a 'attempt_done' message", self.log_text())

    # ---- settings ----
    def test_settings_save_and_stay_in_step(self):
        sp = self.win.pages["Settings"]
        sp.w["chunk_wait"].setValue(45)
        sp.w["target_successes"].setValue(7)
        sp.w["game_ram_mb"].setValue(99999)          # the box refuses more than 16384
        self.assertEqual(self.ctl.s["chunk_wait"], 45)
        self.assertEqual(self.run_page.target.value(), 7)
        self.assertEqual(self.ctl.s["game_ram_mb"], 16384)
        self.assertTrue(self.pump(lambda: cs_settings.load_settings()["chunk_wait"] == 45, 3))
        self.assertEqual(cs_settings.load_settings()["target_successes"], 7)

    def test_every_theme_applies(self):
        for name, colours in cs_theme.THEMES.items():
            self.ctl.set_appearance("theme", name)
            self.assertEqual(style.theme()["bg"], colours["bg"])
        self.ctl.set_appearance("accent", "#ff00aa")
        self.assertEqual(style.theme()["accent"], "#ff00aa")

    # ---- the freeze test ----
    def test_50000_messages_never_freeze_the_window(self):
        gaps, last = [], [time.perf_counter()]

        def beat():
            now = time.perf_counter()
            gaps.append(now - last[0])
            last[0] = now

        heart = QTimer(interval=50)
        heart.timeout.connect(beat)
        heart.start()
        q = self.ctl.q
        for i in range(50000):
            kind = i % 5
            if kind in (0, 1, 2):
                q.put(("log", f"line {i}"))
            elif kind == 3:
                q.put(("status", f"status {i}"))
            else:
                q.put(("progress", (i, 50000)))
        q.put(("log", "the very last line"))
        self.ctl.max_tick_s = 0.0
        last[0] = time.perf_counter()
        t0 = time.time()
        self.assertTrue(self.pump(lambda: q.empty(), 120))
        took = time.time() - t0
        heart.stop()
        self.pump(lambda: False, 0.2)
        log = self.win.pages["Log"].view
        print(f"\n    50,000 messages shown in {took:.1f} s; longest tick {self.ctl.max_tick_s * 1000:.0f} ms;"
              f" longest gap between heartbeats {max(gaps) * 1000:.0f} ms", file=sys.stderr)
        self.assertLess(self.ctl.max_tick_s, 0.08)
        self.assertLess(max(gaps), 0.25)
        self.assertLessEqual(log.blockCount(), 5001)
        self.assertIn("the very last line", log.toPlainText()[-200:])

    # ---- no Windows scaling change in the window process ----
    def test_window_never_imports_the_engine(self):
        code = ("import os, sys; os.environ['QT_QPA_PLATFORM']='offscreen'; "
                f"sys.path.insert(0, r'{sandbox.PROGRAM_DIR}'); import studio.window; "
                "print('cs_win32' in sys.modules, 'cs_engine' in sys.modules, 'pyautogui' in sys.modules)")
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "False False False", out.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
