"""
What happened since Start was pressed, for the Run page: how attempts ended, why they
failed, how long they take, and a hint when a pattern shows. Plain Python (no Qt).
"""
import time
from collections import Counter, deque

STAGES = [("blast", "Blast"), ("launch", "Launch"), ("load", "Load world"),
          ("capture", "Capture"), ("save", "Save")]
STAGE_NAMES = dict(STAGES)

# failure message (as the engine words it) -> what the Run page calls it
REASONS = [
    ("crashed during startup", "Crashed while starting"),
    ("never joined", "Never reached the world"),
    ("the corruption broke the game's built-in data", "Broke the game's data (Safe Mode)"),
    ("crashed while generating chunks", "Crashed in the world"),
    ("hung on exit", "Froze while closing"),
    ("exited with code", "Closed with an error"),
    ("no chunks were saved", "Saved no terrain"),
    ("no usable pictures", "No usable pictures"),
    ("RTCV:", "RTC blast problem"),
    ("SAFETY:", "Safety check failed"),
]


def friendly_reason(msg):
    for start, label in REASONS:
        if (msg or "").startswith(start):
            return label
    return "App error"


def fmt_duration(seconds):
    if seconds is None:
        return "—"
    s = int(round(seconds))
    if s < 60:
        return f"{s} s"
    if s < 3600:
        return f"{s // 60} min {s % 60:02d} s"
    return f"{s // 3600} h {(s % 3600) // 60:02d} min"


class Session:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.reset()

    def reset(self, target=0):
        self.target = int(target or 0)
        self.attempts = self.good = self.review = self.thrown = 0
        self.reasons = Counter()
        self.durations = []
        self.recent = deque(maxlen=40)
        self.current = None          # (attempt number, run id) while one is running
        self.stage = None
        self.stage_since = None
        self.started = None

    def start(self, target):
        self.reset(target)
        self.started = self.clock()

    def attempt_started(self, n, run_id):
        self.current = (n, run_id)
        self.stage = self.stage_since = None

    def stage_reached(self, key):
        self.stage = key
        self.stage_since = self.clock()

    def attempt_done(self, d):
        """d: the engine's attempt_done message."""
        self.attempts += 1
        if d.get("ok"):
            self.good += 1
            outcome, label = "good", "Good run"
        else:
            label = friendly_reason(d.get("reason", ""))
            self.reasons[label] += 1
            if d.get("kept"):
                self.review += 1
                outcome = "review"
            else:
                self.thrown += 1
                outcome = "thrown"
        if d.get("seconds") is not None:
            self.durations.append(float(d["seconds"]))
        self.recent.appendleft({"n": d.get("n", self.attempts), "run_id": d.get("run_id", ""),
                                "outcome": outcome, "label": label, "detail": d.get("reason", ""),
                                "seconds": d.get("seconds"), "kept": d.get("kept")})
        self.current = None
        self.stage = self.stage_since = None

    def finished(self):
        self.current = None
        self.stage = self.stage_since = None

    @property
    def stage_elapsed(self):
        return None if self.stage_since is None else self.clock() - self.stage_since

    @property
    def success_rate(self):
        return self.good / self.attempts if self.attempts else None

    @property
    def avg_seconds(self):
        return sum(self.durations) / len(self.durations) if self.durations else None

    @property
    def eta_seconds(self):
        """Time left to reach the target, at the pace of good runs so far."""
        if not self.target or self.good >= self.target or not self.good or not self.durations:
            return None
        return (self.target - self.good) * sum(self.durations) / self.good

    def hint(self):
        early = (self.reasons["Crashed while starting"] + self.reasons["Broke the game's data (Safe Mode)"]
                 + self.reasons["Never reached the world"])
        if self.attempts >= 5 and early / self.attempts >= 0.7:
            return ("Most attempts crash before the world loads, so RTC's corruption is probably "
                    "too strong. Try a lower intensity in RTC.")
        if self.reasons["RTC blast problem"] >= 2:
            return ("RTC blasts are failing. Check that FileStub still has target.jar loaded, and "
                    "calibrate again in Setup if RTC's window has moved.")
        if self.attempts >= 8 and self.good == self.attempts:
            return ("Every attempt survives. If the worlds look normal, try a higher intensity "
                    "in RTC.")
        return ""
