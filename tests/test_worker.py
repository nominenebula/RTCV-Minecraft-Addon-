"""The worker process, its protocol, Stop, and the Job Objects that keep games from
outliving the app. Workers here run the sandbox engine (fake RTCV, fake game)."""
import io
import json
import os
import queue
import subprocess
import sys
import time
import unittest

import sandbox
import cs_common
import cs_paths
import cs_protocol
import cs_settings
import psutil

WORKER = [sys.executable, str(sandbox.PROGRAM_DIR / "cs_worker.py")]


def settings(**kw):
    s = cs_settings.load_settings()
    s.update(sandbox.TEST_SETTINGS)
    s.update(kw)
    return s


class Sink(unittest.TestCase):
    def test_floods_are_thinned_but_nothing_important_is_lost(self):
        out = io.StringIO()
        sink = cs_protocol.EventSink(out)
        sink.put(("progress", (None, 9999)))
        for i in range(10000):
            sink.put(("progress", (i, None)))
            sink.put(("status", f"file {i}"))
        for i in range(300):
            sink.put(("log", f"line {i}"))
        sink.flush()
        msgs = [json.loads(line) for line in out.getvalue().splitlines()]
        kinds = [m["k"] for m in msgs]
        self.assertEqual(kinds.count("log"), 300)
        self.assertLess(kinds.count("progress"), 30)
        self.assertLess(kinds.count("status"), 30)
        self.assertIn({"k": "progress", "v": [None, 9999]}, msgs)
        self.assertEqual([m["v"] for m in msgs if m["k"] == "progress"][-1], [9999, None])
        self.assertEqual([m["v"] for m in msgs if m["k"] == "status"][-1], "file 9999")


class WorkerTasks(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        os.environ["CS_ENGINE"] = sandbox.ENGINE_SPEC
        self.events = queue.Queue()
        self.client = self.make_client()

    def tearDown(self):
        self.client.kill()
        self.client.wait(10)
        os.environ.pop("CS_ENGINE", None)
        sandbox.kill_fake_games()

    def make_client(self, worker=None):
        return cs_protocol.WorkerClient(lambda k, v: self.events.put((k, v)), worker=worker,
                                        stderr_path=sandbox.ROOT / "worker.log")

    def worker_log(self):
        try:
            return (sandbox.ROOT / "worker.log").read_text(encoding="utf-8", errors="replace")[-2000:]
        except OSError:
            return ""

    def until_done(self, timeout):
        got, end = [], time.time() + timeout
        while time.time() < end:
            try:
                got.append(self.events.get(timeout=0.5))
            except queue.Empty:
                continue
            if got[-1][0] == "done":
                return got
        self.fail(f"no 'done' within {timeout} s; last events {got[-5:]}; worker.log:\n{self.worker_log()}")

    def wait_for_fake_game(self, timeout=30):
        end = time.time() + timeout
        while not sandbox.fake_games():
            if time.time() > end:
                self.fail(f"the fake game never started; worker.log:\n{self.worker_log()}")
            time.sleep(0.1)

    def test_a_run_through_the_worker(self):
        with sandbox.fake_game("good"):
            self.assertTrue(self.client.start("run_loop", settings(target_successes=1, codeword="magic")))
            self.assertFalse(self.client.start("run_loop", settings()), "only one task at a time")
            got = self.until_done(60)
        kinds = {k for k, _ in got}
        self.assertTrue({"log", "status", "stats", "run_saved"} <= kinds, kinds)
        self.assertEqual((got[-1][0], {k: v for k, v in got[-1][1].items() if k != "task"}), ("done", {"exit": 0, "killed": False}))
        self.assertEqual([v for k, v in got if k == "stats"][-1], [1, 1, 0])
        self.assertEqual([v for k, v in got if k == "log" and str(v).startswith("[worker]")], [],
                         "something other than the protocol reached the worker's stdout")
        self.assertEqual(len([d for d in cs_paths.ARCHIVE_DIR.iterdir() if d.is_dir()]), 1)
        self.assertEqual(cs_common.find_temp_items(), [])
        self.assertEqual(sandbox.fake_games(), [])

    def test_stop_is_polite_and_cleans_up(self):
        with sandbox.fake_game("never_join"):
            self.client.start("run_loop", settings())
            self.wait_for_fake_game()
            self.client.stop(grace=15)
            got = self.until_done(30)
        self.assertEqual((got[-1][0], {k: v for k, v in got[-1][1].items() if k != "task"}), ("done", {"exit": 0, "killed": False}))
        self.assertIn(("log", "Stopped."), got)
        self.assertEqual(cs_common.find_temp_items(), [])
        self.assertEqual(sandbox.fake_games(), [])

    def test_a_stuck_task_is_ended_with_its_child(self):
        client = self.make_client([sys.executable, str(sandbox.TESTS_DIR / "stubborn_worker.py")])
        try:
            client.start("run_loop", {})
            kind, child = self.events.get(timeout=15)
            self.assertEqual(kind, "child")
            t0 = time.time()
            client.stop(grace=1)
            got = self.until_done(15)
            self.assertTrue(got[-1][1]["killed"])
            self.assertLess(time.time() - t0, 6)
            time.sleep(0.3)
            self.assertFalse(psutil.pid_exists(child), "the stuck task's child survived")
        finally:
            client.kill()
            client.wait(10)

    def test_killing_the_worker_ends_its_game(self):
        # No WorkerClient here, so the worker's own job is the only thing that can end the game.
        with sandbox.fake_game("never_join"):
            proc = subprocess.Popen(WORKER, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=cs_protocol.CREATE_NO_WINDOW)
            try:
                request = {"cmd": "run_loop", "settings": settings(), "args": {}}
                proc.stdin.write((json.dumps(request) + "\n").encode())
                proc.stdin.flush()
                self.wait_for_fake_game()
                proc.kill()                       # no chance to clean up
                end = time.time() + 5
                while sandbox.fake_games() and time.time() < end:
                    time.sleep(0.1)
                self.assertEqual(sandbox.fake_games(), [], "the game outlived its worker")
            finally:
                proc.kill()
                proc.wait()
                proc.stdin.close()
        # A hard kill leaves the attempt's temporary files; the start-up sweep finds them all.
        items = cs_common.find_temp_items()
        self.assertTrue(items)
        cs_common.delete_paths(items)
        self.assertEqual(cs_common.find_temp_items(), [])


if __name__ == "__main__":
    unittest.main()
