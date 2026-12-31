"""The Run page's numbers: outcomes, reasons, timing and hints."""
import unittest

import sandbox  # noqa: F401  (must come first)
from studio.session import Session, fmt_duration, friendly_reason


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def done(n, ok=False, reason="", seconds=30.0, kept=None):
    return {"n": n, "run_id": f"m.a.{n}", "ok": ok, "reason": reason, "seconds": seconds, "kept": kept}


class Sessions(unittest.TestCase):
    def test_every_attempt_ends_as_good_review_or_thrown(self):
        s = Session()
        s.start(target=3)
        s.attempt_done(done(1, ok=True, seconds=40, kept="2026_m.a.1"))
        s.attempt_done(done(2, reason="crashed while generating chunks", kept="2026_m.a.2"))
        s.attempt_done(done(3, reason="crashed during startup", seconds=10))
        self.assertEqual((s.attempts, s.good, s.review, s.thrown), (3, 1, 1, 1))
        self.assertEqual(dict(s.reasons), {"Crashed in the world": 1, "Crashed while starting": 1})
        self.assertEqual([r["outcome"] for r in s.recent], ["thrown", "review", "good"])
        self.assertAlmostEqual(s.success_rate, 1 / 3)
        self.assertAlmostEqual(s.avg_seconds, 80 / 3)
        self.assertAlmostEqual(s.eta_seconds, 2 * 80)        # 2 more good runs at 80 s per good run

    def test_no_eta_without_target_or_good_runs(self):
        s = Session()
        s.start(target=0)
        s.attempt_done(done(1, ok=True))
        self.assertIsNone(s.eta_seconds)
        s.start(target=5)
        s.attempt_done(done(1, reason="crashed during startup"))
        self.assertIsNone(s.eta_seconds)

    def test_stage_timer(self):
        clock = Clock()
        s = Session(clock)
        s.start(1)
        s.attempt_started(1, "m.a.1")
        clock.t = 5
        s.stage_reached("load")
        clock.t = 17
        self.assertEqual((s.stage, s.stage_elapsed), ("load", 12))
        s.attempt_done(done(1, ok=True))
        self.assertIsNone(s.stage)
        self.assertIsNone(s.current)

    def test_hints(self):
        s = Session()
        s.start(10)
        for i in range(5):
            s.attempt_done(done(i, reason="crashed during startup"))
        self.assertIn("too strong", s.hint())
        s.start(10)
        for i in range(2):
            s.attempt_done(done(i, reason="RTCV: no new .jar appeared"))
        self.assertIn("calibrate", s.hint())
        s.start(10)
        for i in range(8):
            s.attempt_done(done(i, ok=True))
        self.assertIn("higher intensity", s.hint())
        s.start(10)
        s.attempt_done(done(1, ok=True))
        self.assertEqual(s.hint(), "")

    def test_reason_labels(self):
        self.assertEqual(friendly_reason("exited with code 3"), "Closed with an error")
        self.assertEqual(friendly_reason("SAFETY: the CLEAN jar is on the game's classpath"),
                         "Safety check failed")
        self.assertEqual(friendly_reason("script error: KeyError('x')"), "App error")

    def test_durations(self):
        self.assertEqual([fmt_duration(x) for x in (None, 4.4, 75, 3725)],
                         ["—", "4 s", "1 min 15 s", "1 h 02 min"])


if __name__ == "__main__":
    unittest.main()
