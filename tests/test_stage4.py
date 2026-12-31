"""Stage 4 engine behaviour with the real engine code: game options, pictures during a run,
runs with no usable pictures, startup crash reasons, the adaptive load timeout, log
trimming, the watchdog's checks, and the safer Blast press and calibration."""
import json
import random
import unittest
from unittest import mock

import sandbox
import cs_common
import cs_capture
import cs_engine
import cs_paths
import cs_rtc
import fake_rtcv
from PIL import Image

RUN_ID = "m.a.b"


def kept_runs():
    return sorted(d for d in cs_paths.ARCHIVE_DIR.iterdir() if d.is_dir())


def info(run):
    return json.loads((run / "info.json").read_text(encoding="utf-8"))


def picture(seed):
    rng = random.Random(seed)
    img = Image.new("RGB", (160, 90))
    img.putdata([(rng.randint(0, 255), rng.randint(0, 255), rng.randint(0, 255)) for _ in range(160 * 90)])
    return img


class Runs(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.e = sandbox.make_engine()

    def tearDown(self):
        sandbox.kill_fake_games()

    def test_game_options_are_set_and_yours_kept(self):
        cs_paths.MC_DIR.mkdir(parents=True, exist_ok=True)
        (cs_paths.MC_DIR / "options.txt").write_text("maxFps:120\npauseOnLostFocus:true\nrenderDistance:8\n",
                                                     encoding="utf-8")
        self.e.s.update(render_distance=12, mute_game=True)
        with sandbox.fake_game("good"):
            self.assertTrue(self.e.attempt(RUN_ID)[0])
        lines = (cs_paths.MC_DIR / "options.txt").read_text(encoding="utf-8").splitlines()
        for want in ("maxFps:120", "pauseOnLostFocus:false", "renderDistance:12", "soundCategory_master:0.0"):
            self.assertIn(want, lines)
        o = self.e.options()
        self.assertEqual((o["customResolution"], o["resolutionWidth"], o["resolutionHeight"]), (True, "1280", "720"))

    def test_pictures_are_taken_without_the_game_in_front(self):
        self.e.s.update(screenshots=2, chunk_wait=2, hide_hud=False)
        seeds = iter(range(100))
        with mock.patch.object(cs_capture, "window_image", lambda h: picture(next(seeds))), \
                mock.patch.object(cs_capture, "focus_window", lambda h: self.fail("brought the game forward")), \
                sandbox.fake_game("good"):
            ok, msg = self.e.attempt(RUN_ID)
        self.assertTrue(ok, msg)
        run = kept_runs()[0]
        self.assertEqual(sorted(p.name for p in (run / "screenshots").glob("*.png")), ["shot_1.png", "shot_2.png"])
        self.assertIsNone(info(run)["pictures"])

    def test_a_run_with_no_usable_pictures_is_not_good(self):
        self.e.s.update(screenshots=2, chunk_wait=2, hide_hud=False)
        black = Image.new("RGB", (160, 90))
        with mock.patch.object(cs_capture, "window_image", lambda h: black), \
                mock.patch.object(cs_capture, "focus_window", lambda h: False), \
                mock.patch.object(cs_engine, "TERRAIN_TIMEOUT", 1), sandbox.fake_game("good"):
            ok, msg = self.e.attempt(RUN_ID)
        self.assertEqual((ok, msg), (False, "no usable pictures (black)"))
        run = kept_runs()[0]
        self.assertEqual(info(run)["status"], "no_pictures")
        self.assertEqual(info(run)["pictures"], {"shot_1.png": "black", "shot_2.png": "black"})

    def test_startup_crashes_say_why(self):
        with sandbox.fake_game("startup_crash"):
            ok, msg = self.e.attempt(RUN_ID)
        self.assertFalse(ok)
        self.assertEqual(msg, "crashed during startup (VerifyError: Bad type on operand stack in fbh.a()V)")

    def say_version(self, jar, version):
        import zipfile
        with zipfile.ZipFile(jar, "a") as z:
            z.writestr("version.json", json.dumps({"id": version}))

    def test_start_refuses_a_target_jar_from_another_version(self):
        # what happened on the real PC: target.jar became 1.21.1 while the app was set to 1.20
        self.say_version(cs_paths.TARGET_JAR, "1.21.1")
        logs = []
        self.e.log = logs.append
        self.e.run_loop()
        self.assertTrue(any("target.jar is Minecraft 1.21.1" in m for m in logs), logs)
        self.assertEqual([k for k, _v in sandbox.drain(self.e.q) if k == "attempt_start"], [])

    def test_a_blast_of_another_version_is_never_launched(self):
        self.say_version(cs_paths.TARGET_JAR, "1.21.1")
        with mock.patch.object(cs_engine.Engine, "launch", lambda *a: self.fail("launched")):
            ok, msg = self.e.attempt(RUN_ID)
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("SAFETY: RTC blasted a Minecraft 1.21.1 jar"), msg)
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_load_timeout_adapts_to_your_pc(self):
        self.assertEqual(self.e.load_timeout(), cs_engine.LOAD_TIMEOUT)
        for s in (20, 25, 22):
            self.e.remember_load_time(s)
        self.assertEqual(self.e.load_timeout(), 66)
        for s in (2, 2, 2, 2, 2):
            self.e.remember_load_time(s)
        self.assertEqual(self.e.load_timeout(), cs_engine.MIN_LOAD_TIMEOUT)

    def test_huge_logs_keep_their_start_and_end(self):
        src = sandbox.ROOT / "big.log"
        src.write_bytes(b"START" + b"x" * 10000 + b"END")
        with mock.patch.object(cs_engine, "LOG_LIMIT", 4000):
            cs_engine.keep_log(src, sandbox.ROOT / "kept.log")
        kept = (sandbox.ROOT / "kept.log").read_bytes()
        self.assertTrue(kept.startswith(b"START") and kept.endswith(b"END"))
        self.assertIn(b"left out the middle", kept)
        self.assertLess(len(kept), 3000)

    def test_watchdog_notices_a_runaway_log_and_a_full_disk(self):
        log = cs_paths.ARCHIVE_DIR / "_tmp_x.y.z" / "console.log"
        log.parent.mkdir(parents=True)
        log.write_bytes(b"x" * 300_000)
        self.assertIn("log has grown", cs_common.watchdog_problem(64, 0, 0.1))
        self.assertIn("disk space", cs_common.watchdog_problem(64, 10 ** 6, 10 ** 6))
        self.assertIsNone(cs_common.watchdog_problem(64, 0, 10 ** 6))


class BlastPress(unittest.TestCase):
    """The real Engine.blast (the sandbox engine replaces it), with the screen faked."""

    def setUp(self):
        sandbox.reset()
        self.e = cs_engine.Engine(__import__("queue").Queue())
        cs_paths.CAL_FILE.write_text(json.dumps({"blast": [100, 200]}), encoding="utf-8")
        self.logged = []
        self.e.log = self.logged.append

    def blast_jar(self):
        return fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, seed=3)

    def test_nothing_is_pressed_if_the_spot_is_not_rtc(self):
        with mock.patch.object(cs_rtc, "check_spot", lambda x, y: "the spot is covered by 'Notepad'"), \
                mock.patch.object(cs_engine.pyautogui, "click", lambda *a: self.fail("clicked")), \
                mock.patch.object(cs_rtc, "press_without_mouse", lambda x, y: self.fail("pressed")):
            with self.assertRaises(RuntimeError) as ctx:
                self.e.blast()
        self.assertTrue(str(ctx.exception).startswith("RTCV: didn't press Blast because the spot is covered"))

    def test_pressed_without_the_mouse(self):
        made = []
        with mock.patch.object(cs_rtc, "check_spot", lambda x, y: None), \
                mock.patch.object(cs_rtc, "press_without_mouse", lambda x, y: (made.append(self.blast_jar()), (True, "pressed"))[1]), \
                mock.patch.object(cs_engine.pyautogui, "click", lambda *a: self.fail("clicked")):
            self.assertEqual(self.e.blast(), made[0])

    def test_mouse_click_when_rtc_ignores_the_press(self):
        clicks = []
        with mock.patch.object(cs_rtc, "check_spot", lambda x, y: None), \
                mock.patch.object(cs_rtc, "press_without_mouse", lambda x, y: (True, "pressed")), \
                mock.patch.object(cs_engine, "NO_MOUSE_WAIT", 0.5), \
                mock.patch.object(cs_engine.pyautogui, "click", lambda x, y: clicks.append(self.blast_jar())):
            jar = self.e.blast()
        self.assertEqual([jar], clicks)
        self.assertTrue(self.e.mouse_only)
        self.assertIn("clicking it instead", self.logged[0])

    def test_calibration_refuses_a_spot_that_is_not_rtc(self):
        before = cs_paths.CAL_FILE.read_text(encoding="utf-8")
        with mock.patch.object(cs_engine.pyautogui, "position", lambda: (5, 5)), \
                mock.patch.object(cs_rtc, "describe", lambda x, y: {"exe": "notepad.exe", "title": "Notes",
                                                                   "offset": [5, 5], "known": True, "rtc": False}), \
                mock.patch.object(self.e, "sleep", lambda s: None):
            self.e.calibrate()
        self.assertEqual(cs_paths.CAL_FILE.read_text(encoding="utf-8"), before)
        self.assertIn("Not saved", self.logged[-1])

    def test_calibration_remembers_rtcs_window(self):
        with mock.patch.object(cs_engine.pyautogui, "position", lambda: (300, 400)), \
                mock.patch.object(cs_rtc, "describe", lambda x, y: {"exe": "standalonertc.exe", "title": "RTC",
                                                                   "offset": [40, 60], "known": True, "rtc": True}), \
                mock.patch.object(self.e, "sleep", lambda s: None):
            self.e.calibrate()
        cal = json.loads(cs_paths.CAL_FILE.read_text(encoding="utf-8"))
        self.assertEqual(cal["window"], {"exe": "standalonertc.exe", "title": "RTC", "offset": [40, 60]})


if __name__ == "__main__":
    unittest.main()
