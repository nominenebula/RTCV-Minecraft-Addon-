"""
Whole attempts, start to finish, through the real engine code: blast, the "really corrupted"
check, version and world setup, the real launch command and its safety check, waiting for
the player to join, the chunk wait, closing the game, keeping or discarding the run, and
the clean-up afterwards. Only the RTC click (fake_rtcv) and the game (fake_game) are fakes.
They pinned down v1's behaviour before the rewrite; where Stage 1 deliberately changed
it, the test says so.
"""
import json
import os
import queue
import threading
import time
import unittest
from unittest import mock

import sandbox
import cs_common
import cs_engine
import cs_patch
import cs_paths

RUN_ID = "magic.tree.chaos"


def kept_runs():
    return sorted(d for d in cs_paths.ARCHIVE_DIR.iterdir() if d.is_dir())


def info(run):
    return json.loads((run / "info.json").read_text(encoding="utf-8"))


class Attempt(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.e = sandbox.make_engine()

    def tearDown(self):
        sandbox.kill_fake_games()

    def attempt(self, behaviour, **blast):
        self.e.blast_options = blast
        with sandbox.fake_game(behaviour):
            return self.e.attempt(RUN_ID)

    def assertNoLeftovers(self):
        self.assertEqual(cs_common.find_temp_items(), [])
        self.assertEqual(sandbox.fake_games(), [])

    def assertKeptForReview(self):
        [run] = kept_runs()
        self.assertEqual(info(run)["status"], "crashed_after_join")

    def test_good_run_is_kept_with_its_proof(self):
        ok, msg = self.attempt("good", seed=1)
        self.assertTrue(ok, msg)
        [run] = kept_runs()
        self.assertEqual(msg, f"saved as {run.name}")
        self.assertTrue(run.name.endswith("_" + RUN_ID))
        i = info(run)
        self.assertEqual((i["status"], i["run_id"], i["version"]), ("success", RUN_ID, "1.20"))
        v = i["verification"]
        self.assertTrue(v["jar_differs_from_clean"])
        self.assertFalse(v["clean_jar_on_classpath"])
        self.assertTrue(v["running_game_has_corrupted_jar_open"])
        self.assertNotEqual(v["corrupted_jar_sha256"], v["clean_jar_sha256"])
        # since Stage 3 the corruption is kept as a small patch instead of the whole jar
        self.assertTrue((run / cs_patch.PATCH_NAME).exists())
        self.assertEqual(list(run.glob("*.jar")), [])
        self.assertEqual(cs_patch.read_manifest(run / cs_patch.PATCH_NAME)["corrupted_sha256"],
                         v["corrupted_jar_sha256"])
        self.assertTrue((run / "world" / "level.dat").exists())
        self.assertTrue((run / "world" / "region" / "r.0.0.mca").exists())
        self.assertFalse((run / "world" / "playerdata").exists())
        console = (run / "console.log").read_text(encoding="utf-8")
        self.assertIn("logged in with entity id", console)
        self.assertIn("mx2048M", console)          # the game ran with the memory cap
        self.assertNoLeftovers()

    def test_filestub_outputs_from_this_task_are_cleared(self):
        stuck = cs_paths.FILESTUB_DIR / "target.jar_corrupted_2026-11-15_02-02-44.jar"
        stuck.write_bytes(b"a blast FileStub was still holding when its attempt ended")
        self.attempt("startup_crash", seed=10)
        self.assertFalse(stuck.exists())
        self.assertTrue(cs_paths.TARGET_JAR.exists())
        self.assertNoLeftovers()

    def test_filestub_outputs_from_before_are_left_for_the_window_to_ask_about(self):
        old = cs_paths.FILESTUB_DIR / "target.jar_corrupted_2026-11-12_17-26-14.jar"
        old.write_bytes(b"old blast")
        week_ago = time.time() - 7 * 86400
        os.utime(old, (week_ago, week_ago))
        self.attempt("startup_crash", seed=12)
        self.assertTrue(old.exists())
        self.assertEqual(cs_common.find_temp_items(), [old])

    def test_stop_while_saving_still_keeps_the_run(self):
        engine = self.e

        class StopWhenClosing(queue.Queue):
            def put(self, item, *a, **k):
                super().put(item, *a, **k)
                if item == ("status", "Closing the game and saving the world..."):
                    engine.stop.set()

        self.e.q = StopWhenClosing()
        ok, msg = self.attempt("slow_exit", seed=11)
        self.assertTrue(ok, msg)
        self.assertEqual(info(kept_runs()[0])["status"], "success")
        self.assertNoLeftovers()

    def test_startup_crash_is_thrown_away(self):
        ok, msg = self.attempt("startup_crash", seed=2)
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("crashed during startup"), msg)   # since Stage 4 it says why
        self.assertEqual(kept_runs(), [])
        self.assertNoLeftovers()

    def test_crash_after_join_is_kept_for_review(self):
        self.e.s["chunk_wait"] = 5
        self.assertEqual(self.attempt("crash_after_join", seed=3),
                         (False, "crashed while generating chunks"))
        self.assertKeptForReview()
        self.assertNoLeftovers()

    def test_crash_right_after_joining_is_kept_for_review(self):
        # v1 called this a startup crash and threw it away (fixed in Stage 1).
        self.assertEqual(self.attempt("crash_on_join", seed=9),
                         (False, "crashed while generating chunks"))
        self.assertKeptForReview()

    def test_crash_after_join_can_be_thrown_away(self):
        self.e.s.update(chunk_wait=5, keep_crashed_after_join=False)
        self.assertEqual(self.attempt("crash_after_join", seed=3)[0], False)
        self.assertEqual(kept_runs(), [])
        self.assertNoLeftovers()

    def test_hang_on_exit_is_killed_and_kept_for_review(self):
        with mock.patch.object(cs_engine, "EXIT_TIMEOUT", 2):
            self.assertEqual(self.attempt("hang_on_exit", seed=4),
                             (False, "hung on exit (world not saved)"))
        self.assertKeptForReview()
        self.assertNoLeftovers()

    def test_bad_exit_code_is_kept_for_review(self):
        self.assertEqual(self.attempt("exit_code_on_close", seed=5), (False, "exited with code 3"))
        self.assertKeptForReview()
        self.assertNoLeftovers()

    def test_safe_mode_screen_ends_the_attempt_at_once(self):
        t0 = time.time()
        self.assertEqual(self.attempt("safe_mode", seed=9), (False, cs_engine.DATA_FAIL_REASON))
        self.assertLess(time.time() - t0, 20, "it waited for the load timeout instead")
        self.assertEqual(kept_runs(), [])
        self.assertEqual(sandbox.fake_games(), [])
        self.assertNoLeftovers()

    def test_never_joining_times_out(self):
        with mock.patch.object(cs_engine, "LOAD_TIMEOUT", 3):
            self.assertEqual(self.attempt("never_join", seed=6),
                             (False, "never joined the world (timeout after 3 s)"))
        self.assertEqual(kept_runs(), [])
        self.assertNoLeftovers()

    def test_no_saved_chunks_is_a_failure(self):
        self.assertEqual(self.attempt("no_chunks", seed=7), (False, "no chunks were saved"))
        self.assertEqual(kept_runs(), [])
        self.assertNoLeftovers()

    def test_unchanged_blast_is_never_launched(self):
        with mock.patch.object(cs_engine.Engine, "launch") as launch:
            ok, msg = self.attempt("good", identical=True)
        launch.assert_not_called()
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("RTCV: the blast left the jar identical"), msg)
        self.assertNoLeftovers()

    def test_stop_during_an_attempt_cleans_up(self):
        result = {}

        def go():
            try:
                result["returned"] = self.attempt("never_join", seed=8)
            except cs_engine.StopRequested:
                result["stopped"] = True

        with mock.patch.object(cs_engine, "LOAD_TIMEOUT", 60):
            t = threading.Thread(target=go)
            t.start()
            deadline = time.time() + 15
            while not sandbox.fake_games() and time.time() < deadline:
                time.sleep(0.1)
            self.assertTrue(sandbox.fake_games(), "the fake game never started")
            self.e.stop.set()
            t.join(30)
        self.assertEqual(result, {"stopped": True})
        self.assertNoLeftovers()


class Loop(unittest.TestCase):
    def setUp(self):
        sandbox.reset()

    def tearDown(self):
        sandbox.kill_fake_games()

    def stats(self, e):
        return [v for kind, v in sandbox.drain(e.q) if kind == "stats"]

    def test_stops_after_the_target_number_of_good_runs(self):
        e = sandbox.make_engine(target_successes=2, codeword="magic")
        with sandbox.fake_game("good"):
            e.run_loop()
        runs = kept_runs()
        self.assertEqual(len(runs), 2)
        self.assertTrue(all("_magic." in r.name for r in runs))
        self.assertEqual(self.stats(e)[-1], (2, 2, 0))
        self.assertFalse((cs_paths.ARCHIVE_DIR / "failures.log").exists())

    def failing_loop(self):
        e = sandbox.make_engine()
        e.blast_options = {"identical": True}
        e.run_loop()
        return e

    def test_three_rtcv_failures_in_a_row_stop_the_loop(self):
        self.failing_loop()
        lines = (cs_paths.ARCHIVE_DIR / "failures.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)
        self.assertTrue(all("RTCV:" in line for line in lines))

    def test_counter_includes_the_attempt_that_stopped_the_loop(self):
        # v1 stopped before sending the last count (fixed in Stage 1).
        self.assertEqual(self.stats(self.failing_loop())[-1], (3, 0, 3))


if __name__ == "__main__":
    unittest.main()
