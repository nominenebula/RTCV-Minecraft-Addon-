"""
The window's brain: the settings, the worker (cs_protocol.WorkerClient), the session
numbers and the run library. Everything that happens in a background thread or in the
worker arrives on one queue, which a timer empties on the GUI thread a few milliseconds
at a time and turns into Qt signals. Nothing here waits for slow work, so the window
can't freeze.

Deliberately never imports cs_engine or cs_win32 (they change how Windows scales the
process, which Qt sets up itself).
"""
import json
import os
import queue
import time
import traceback
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QImage

import cs_common
import cs_hotkeys
import cs_library
import cs_paths
import cs_settings
from cs_protocol import WorkerClient
from studio.session import Session

STOP_GRACE = 15            # seconds a task gets to stop politely before it is ended
CLOSE_GRACE = 5            # the same when the window is closing
PLAY_GRACE = 30            # ...but a run played corrupted gets time to save its world into the run
TICK_MS = 50               # how often the queue is emptied
TICK_BUDGET_S = 0.012      # ...and for how long at most each time
MAX_LOGS_PER_TICK = 400


def log_level(msg):
    low = msg.lower()
    if "error" in low or "safety" in low or "test failed" in low or "check failed" in low:
        return "bad"
    if "failed:" in low or "could not" in low or "couldn't" in low:
        return "warn"
    if "success" in low or "verified" in low or "test ok" in low or "check ok" in low:
        return "ok"
    return ""


class Controller(QObject):
    log_batch = Signal(list)              # [(text, level), ...]
    status = Signal(str)
    progress = Signal(int, int)           # value, maximum (-1 = unchanged)
    busy_changed = Signal(bool, str)      # busy, task name
    session_changed = Signal()
    live_shot = Signal(object, str)       # QImage, caption
    runs_loaded = Signal(list)            # [cs_library.Run]
    image_loaded = Signal(str, object, int)   # path, QImage or None, token
    setup_changed = Signal()
    setting_changed = Signal(str)
    hotkeys_changed = Signal()
    hotkey_pressed = Signal(str)
    leftovers_found = Signal(list, object)        # items, bytes (can pass 2 GB: not a Qt int)
    runs_deleted = Signal(int, int)
    selection_measured = Signal(int, int, object)  # token, runs, bytes (can pass 2 GB)
    rtc_checked = Signal(bool)
    thumb_ready = Signal(str, object)         # run folder name, QImage
    facts_ready = Signal(str, dict)           # run folder name, worked-out facts
    run_updated = Signal(str)                 # title / star / notes changed
    archive_measured = Signal(object, object, int)   # total bytes, shrinkable bytes, runs
    world_sent = Signal(bool, str)
    mappings_ready = Signal(str, bool, str)   # version, ok, message
    watchdog_tripped = Signal(str)

    def __init__(self, worker_cmd=None):
        super().__init__()
        self.s = cs_settings.load_settings()
        cs_paths.WORK_DIR.mkdir(parents=True, exist_ok=True)
        self.q = queue.Queue()
        self.worker = WorkerClient(lambda k, v: self.q.put((k, v)), worker=worker_cmd,
                                   stderr_path=cs_paths.WORK_DIR / "worker.log")
        self.task = None
        self.closing = False
        self.session = Session()
        self.runs = []
        self.addons_missing = cs_common.missing_addons()
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="studio")
        self.hotkey_status = {"start": None, "stop": None}
        self.hotkey_problems = []
        self._hotkeys = None                  # the listener that owns the Start/Stop keys
        self._running = None                  # the task whose "done" hasn't been handled yet
        self._watchdog_stopped = False
        self.max_tick_s = 0.0
        self._problems = set()
        self._runs_loading = self._runs_again = False
        self._index_gen = 0
        self.facts = {}                       # run folder name -> facts (see index_runs)
        self.covers = {}                      # run folder name -> picture that stands for it
        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(self._save_now)
        self._tick = QTimer(self, interval=TICK_MS)
        self._tick.timeout.connect(self.drain)
        self._tick.start()
        self._watch = QTimer(self, interval=4000)
        self._watch.timeout.connect(self.watch)
        self._watch.start()

    # ---------------------------------------------------------------- settings
    def set_setting(self, key, value):
        if self.s.get(key) == value:
            return
        self.s[key] = value
        cs_settings.normalize(self.s)
        self._save_timer.start()
        self.setting_changed.emit(key)
        if key in ("mc_version", "template_world"):
            self.setup_changed.emit()

    def set_appearance(self, key, value):
        if self.s["appearance"].get(key) == value:
            return
        self.s["appearance"][key] = value
        self._save_timer.start()
        self.setting_changed.emit("appearance")

    def reset_appearance(self):
        import cs_theme
        self.s["appearance"] = dict(cs_theme.DEFAULT_APPEARANCE)
        self._save_timer.start()
        self.setting_changed.emit("appearance")

    def save_now(self):
        self._save_timer.stop()
        self._save_now()

    def _save_now(self):
        try:
            cs_settings.save_settings(self.s)
        except OSError as e:
            self.say(f"(Couldn't save settings: {e})", "warn")

    # ---------------------------------------------------------------- setup
    def calibration_info(self):
        try:
            import json
            return json.loads(cs_paths.CAL_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def calibration(self):
        try:
            import json
            x, y = json.loads(cs_paths.CAL_FILE.read_text(encoding="utf-8"))["blast"]
            return int(x), int(y)
        except Exception:  # noqa: BLE001
            return None

    def setup_steps(self):
        ver, world = self.s["mc_version"], self.s["template_world"]
        return {
            "addons": not self.addons_missing,
            "install": cs_paths.clean_jar(ver).exists() and cs_paths.TARGET_JAR.exists()
            and not self.target_problem(),
            "template": (cs_paths.SAVES / world / "level.dat").is_file() and not self.template_too_new(),
            "rtc": cs_paths.TARGET_JAR.exists(),
            "calibrate": self.calibration() is not None,
        }

    def target_problem(self):
        """Why FileStub's target.jar doesn't fit the chosen version, e.g. "target.jar is
        Minecraft 1.21.1, not 1.20" (None if it fits, or can't be told). Worked out again only
        when a jar or the version changes."""
        ver = self.s["mc_version"]
        try:
            key = (ver, cs_paths.TARGET_JAR.stat().st_mtime_ns, cs_paths.clean_jar(ver).stat().st_mtime_ns)
        except OSError:
            return None
        if getattr(self, "_target_key", None) != key:
            problem = tv = None
            if cs_paths.jar_matches(cs_paths.TARGET_JAR, ver) is False:
                tv = cs_paths.jar_version(cs_paths.TARGET_JAR)
                problem = f"target.jar is Minecraft {tv}, not {ver}" if tv else f"target.jar isn't Minecraft {ver}"
            self._target_key, self._target_problem, self.target_wrong_version = key, problem, tv
        return self._target_problem

    def template_too_new(self):
        """The template world's version if a newer Minecraft than the chosen one made it (the
        older game can't open it), else None."""
        level = cs_paths.SAVES / self.s["template_world"] / "level.dat"
        try:
            key = (self.s["mc_version"], str(level), level.stat().st_mtime_ns)
        except OSError:
            return None
        if getattr(self, "_world_key", None) != key:
            self._world_key, self._world_new = key, cs_library.world_too_new(level, self.s["mc_version"])
        return self._world_new

    STEP_NAMES = {"addons": "install Python's add-ons", "install": "install the game", "template": "choose a template world",
                  "rtc": "set up RTC", "calibrate": "calibrate the Blast button"}

    def missing_steps(self):
        names = dict(self.STEP_NAMES)
        ver = self.s["mc_version"]
        problem = self.target_problem()
        if cs_paths.clean_jar(ver).exists() and problem:
            names["install"] = f"press Reinstall ({problem})"
        too_new = self.template_too_new()
        if too_new:
            names["template"] = (f"choose a template world made with Minecraft {ver} or older "
                                 f"('{self.s['template_world']}' is from {too_new})")
        return [names[k] for k, done in self.setup_steps().items() if not done]

    def installed_versions(self):
        if not cs_paths.VERSIONS.is_dir():
            return []
        temp = {p.name for p in cs_common.find_temp_items() if p.parent == cs_paths.VERSIONS}
        out = [d.name for d in cs_paths.VERSIONS.iterdir()
               if d.is_dir() and d.name not in temp and (d / f"{d.name}.jar").is_file()]
        return sorted(out, reverse=True)

    def worlds(self):
        if not cs_paths.SAVES.is_dir():
            return []
        return sorted(d.name for d in cs_paths.SAVES.iterdir()
                      if (d / "level.dat").is_file()
                      and not d.name.startswith(("corrupt_", "play_corrupt_", "play_clean_")))

    def install_addons(self):
        """pip install the add-ons from requirements.txt in the background, output in the Log."""
        def job():
            import subprocess
            import sys
            self.q.put(("log", "Installing Python's add-ons (a few minutes the first time)..."))
            req = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "requirements.txt")
            proc = subprocess.Popen([sys.executable, "-m", "pip", "install", "-r", req], stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                                    errors="replace", creationflags=cs_common.CREATE_NO_WINDOW)
            for line in proc.stdout:
                line = line.rstrip()
                if line and not line.startswith("Requirement already satisfied"):
                    self.q.put(("log", "   " + line))
            self.q.put(("_addons", proc.wait()))
        self._bg(job)

    def check_rtc(self):
        def job():
            found = [p for p in cs_common.find_processes(studio=False, rtc=True)
                     if p["why"] == "RTC / FileStub"]
            self.q.put(("_rtc", bool(found)))
        self._bg(job)

    # ---------------------------------------------------------------- tasks
    @property
    def busy(self):
        """A task runs, or has ended but its "done" (and its last log lines) isn't handled yet."""
        return self.worker.busy or self._running is not None

    def start_task(self, cmd, **args):
        if self.busy or self.closing:
            return False
        self.save_now()
        try:
            started = self.worker.start(cmd, self.s, **args)
        except OSError as e:
            self.say(f"ERROR: couldn't start the worker process: {e}", "bad")
            return False
        if started:
            self._running = self.worker.task.serial
            self.task = cmd
            if cmd == "run_loop":
                self.session.start(self.s["target_successes"])
                self.session_changed.emit()
            self.busy_changed.emit(True, cmd)
        return started

    def stop_task(self, grace=STOP_GRACE):
        """Returns how long the task is given to stop."""
        if self.task == "play_run":
            grace = max(grace, PLAY_GRACE)    # the game saves and closes, then the world is kept
        if self.worker.busy:
            self.worker.stop(grace=grace)
            self.status.emit(f"Stopping... (if it hasn't stopped in {grace} s, it will be ended)")
        return grace

    def shutdown(self):
        self.closing = True
        self._tick.stop()
        self.stop_hotkeys()
        self.worker.kill()
        self.save_now()
        self.pool.shutdown(wait=False, cancel_futures=True)

    # ---------------------------------------------------------------- library
    def reload_runs(self):
        if self._runs_loading:
            self._runs_again = True
            return
        self._runs_loading = True
        self._bg(lambda: self.q.put(("_runs", cs_library.list_runs())),
                 on_error=lambda: self.q.put(("_runs", None)))

    def load_image(self, path, token=0):
        def job():
            img = QImage(str(path))
            self.q.put(("_image", (str(path), None if img.isNull() else img, token)))
        self._bg(job)

    def delete_runs(self, folders):
        def job():
            ok = bad = 0
            for d in folders:
                if d.parent == cs_paths.ARCHIVE_DIR and cs_common.force_rmtree(d):
                    ok += 1
                else:
                    bad += 1
            self.q.put(("_deleted", (ok, bad)))
        self._bg(job)

    def measure(self, folders, token):
        self._bg(lambda: self.q.put(("_measured", (token, len(folders),
                                                   sum(cs_common.dir_size(d) for d in folders)))))

    def index_runs(self, runs):
        """In the background: thumbnails first (so the gallery fills quickly), then facts
        about each run, kept in library_cache.json so it's quick next time. A newer call
        makes an older one stop."""
        self._index_gen += 1
        gen = self._index_gen
        template = self.s["template_world"]

        def job():
            cache, refs = cs_library.load_cache(), {}
            for r in runs:
                if gen != self._index_gen:
                    return
                c = cache.setdefault(r.name, {})
                names = [p.name for p in r.shots]
                if c.get("cover") not in names or c.get("shots") != names:
                    best = cs_library.best_shot(r)
                    c.update(cover=best.name if best else None, shots=names)
                cover = r.path / "screenshots" / c["cover"] if c.get("cover") else None
                if cover is None:
                    continue
                thumb = cs_library.thumb_path(r, cover)
                self.q.put(("_cover", (r.name, c["cover"])))
                try:
                    if not thumb.exists() or thumb.stat().st_mtime < cover.stat().st_mtime:
                        cs_library.make_thumb(cover, thumb)
                    img = QImage(str(thumb))
                except Exception:  # noqa: BLE001
                    continue
                if not img.isNull():
                    self.q.put(("_thumb", (r.name, img)))
            for r in runs:
                if gen != self._index_gen:
                    break
                try:
                    sig = str((r.path / "info.json").stat().st_mtime_ns) + ("p" if r.has_patch else "j")
                except OSError:
                    continue
                c = cache.get(r.name) or {}
                if c.get("sig") != sig:
                    c = {"sig": sig, "cover": c.get("cover"), "shots": c.get("shots")}
                    try:
                        changed = cs_library.changed_files(r)
                    except Exception:  # noqa: BLE001
                        changed = None
                    c["changed"] = changed[:500] if changed is not None else None
                    c["changed_count"] = len(changed) if changed is not None else None
                    c["crash"] = cs_library.what_happened(r) if r.review else ""
                key = (r.template_world or template, r.version)
                if key not in refs:
                    shots = cs_library.reference_shots(*key)
                    meta = cs_library.reference_dir(*key) / "reference.json"
                    refs[key] = (shots, str(meta.stat().st_mtime_ns) if meta.exists() else "")
                ref, ref_sig = refs[key]
                if ref and c.get("diff_ref") != ref_sig:
                    try:
                        c["diff"] = cs_library.difference_from_clean(r, ref)
                    except Exception:  # noqa: BLE001
                        c["diff"] = None
                    c["diff_ref"] = ref_sig
                cache[r.name] = c
                self.q.put(("_facts", (r.name, c)))
            try:
                cs_library.save_cache(cache)
            except OSError:
                pass
        self._bg(job)

    def measure_archive(self, runs):
        def job():
            total = cs_library.runs_size(runs)
            shrink = [r for r in runs if r.has_jar and cs_paths.clean_jar(r.version).exists()]
            self.q.put(("_archive", (total, sum(r.jar_path.stat().st_size for r in shrink), len(shrink))))
        self._bg(job)

    def update_run(self, run, **changes):
        """Save a title, star or notes into the run's own info.json."""
        try:
            run.info = cs_library.update_info(run.path, **changes)
        except (OSError, ValueError) as e:
            self.say(f"Couldn't save the change to {run.run_id}: {e}", "warn")
            return
        self.run_updated.emit(run.name)

    def restore_world(self, run):
        """Put back the world as the run first made it (after it was played corrupted)."""
        def job():
            try:
                cs_library.restore_original_world(run.path)
                self.q.put(("_restored", (True, run.run_id)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("_restored", (False, f"{run.run_id}: {e}")))
        self._bg(job)

    def send_world(self, run, saves, world_name):
        def job():
            try:
                target = cs_library.send_world(run, saves, world_name)
                self.q.put(("_sent", (True, str(target))))
            except Exception as e:  # noqa: BLE001
                self.q.put(("_sent", (False, str(e))))
        self._bg(job)

    def download_mappings(self, version):
        """Fetch Mojang's list of readable class names for this version (once)."""
        def job():
            import hashlib
            import urllib.request
            spec = cs_library.mappings_download(version)
            if not spec:
                self.q.put(("_mappings", (version, False, f"Minecraft {version} has no name list to download.")))
                return
            url, sha1, _size = spec
            try:
                with urllib.request.urlopen(url, timeout=120) as resp:
                    data = resp.read()
                if sha1 and hashlib.sha1(data).hexdigest() != sha1:
                    raise ValueError("the download was damaged (checksum mismatch)")
                mapping = cs_library.parse_mappings(data.decode("utf-8", "replace").splitlines())
                out = cs_library.mappings_file(version)
                out.parent.mkdir(parents=True, exist_ok=True)
                tmp = out.with_name(out.name + ".tmp")
                tmp.write_text(json.dumps(mapping), encoding="utf-8")
                os.replace(tmp, out)
                self.q.put(("_mappings", (version, True, f"{len(mapping)} readable names for {version}.")))
            except Exception as e:  # noqa: BLE001
                self.q.put(("_mappings", (version, False, f"Couldn't get the names: {e}")))
        self._bg(job)

    def scan_leftovers(self):
        def job():
            items = cs_common.find_temp_items()
            if items:
                self.q.put(("_leftovers", (items, sum(cs_common.dir_size(p) for p in items))))
        self._bg(job)

    def clean_leftovers(self, items):
        if self.worker.busy:           # never touch files a running task may be using
            self.say("Leftover files weren't deleted because a task is running; you'll be asked "
                     "again next time the app starts.", "warn")
            return
        self._bg(lambda: self.q.put(("_cleaned", cs_common.delete_paths(items))))

    # ---------------------------------------------------------------- watchdog
    def watch(self):
        """Every few seconds while a task runs: stop it if the game runs away with memory,
        the disk fills up, or the game's log grows out of control."""
        s = self.s
        if not self.worker.busy or not s.get("watchdog", True):
            return
        limits = (s["watch_game_ram_gb"], s["watch_free_disk_gb"], s["watch_log_mb"])

        def job():
            problem = cs_common.watchdog_problem(*limits)
            if problem:
                self.q.put(("_watchdog", problem))
        self._bg(job)

    # ---------------------------------------------------------------- hotkeys
    def start_hotkeys(self):
        self.stop_hotkeys()                 # one listener at a time: it owns the keys
        hk = self.s["hotkeys"]
        self.hotkey_status = {"start": None, "stop": None}
        self.hotkey_problems = []
        if hk.get("enabled", True):
            bindings, self.hotkey_problems = cs_hotkeys.binding_problems(hk.get("start", ""), hk.get("stop", ""))
            if bindings:
                self._hotkeys = cs_hotkeys.HotkeyListener(bindings, self.q)
        self.hotkeys_changed.emit()

    def stop_hotkeys(self):
        if getattr(self, "_hotkeys", None):
            self._hotkeys.stop()
            self._hotkeys = None

    def apply_hotkeys(self, enabled, start, stop):
        self.s["hotkeys"] = {"enabled": bool(enabled), "start": start.strip(), "stop": stop.strip()}
        self.save_now()
        self.stop_hotkeys()
        self.start_hotkeys()

    # ---------------------------------------------------------------- messages
    def say(self, text, level=None):
        self.log_batch.emit([(text, log_level(text) if level is None else level)])

    def _bg(self, fn, on_error=None):
        def guarded():
            try:
                fn()
            except Exception:  # noqa: BLE001
                self.q.put(("log", "(Background problem: " + traceback.format_exc(limit=3) + ")"))
                if on_error:
                    on_error()
        try:
            self.pool.submit(guarded)
        except RuntimeError:
            pass                        # shutting down

    def drain(self):
        """Empty the queue for at most TICK_BUDGET_S. Status and progress only show
        their latest value; log lines go out in one batch per tick."""
        t0 = time.perf_counter()
        logs, status, prog = [], None, [None, None]
        try:
            while len(logs) < MAX_LOGS_PER_TICK and time.perf_counter() - t0 < TICK_BUDGET_S:
                try:
                    kind, val = self.q.get_nowait()
                except queue.Empty:
                    break
                if kind == "log":
                    logs.append(str(val))
                elif kind == "status":
                    status = str(val)
                elif kind == "progress":
                    cur, mx = (list(val) + [None, None])[:2]
                    prog = [cur if cur is not None else prog[0], mx if mx is not None else prog[1]]
                else:
                    if logs:                      # keep the log in order
                        self.log_batch.emit([(t, log_level(t)) for t in logs])
                        logs = []
                    try:
                        self.handle(kind, val)
                    except Exception:  # noqa: BLE001
                        self.problem(kind)
            if logs:
                self.log_batch.emit([(t, log_level(t)) for t in logs])
            if status is not None and not self.closing:
                self.status.emit(status)
            if prog != [None, None]:
                self.progress.emit(-1 if prog[0] is None else int(prog[0]),
                                   -1 if prog[1] is None else int(prog[1]))
        except Exception:  # noqa: BLE001
            self.problem("tick")
        finally:
            self.max_tick_s = max(self.max_tick_s, time.perf_counter() - t0)

    def problem(self, kind):
        """One message the window can't handle is reported once and skipped."""
        if kind not in self._problems:
            self._problems.add(kind)
            self.say(f"(Window problem handling a '{kind}' message, skipped:\n"
                     f"{traceback.format_exc(limit=3)})", "bad")

    def handle(self, kind, val):
        if kind == "stage":
            self.session.stage_reached(val)
            self.session_changed.emit()
        elif kind == "attempt_start":
            self.session.attempt_started(val["n"], val["run_id"])
            self.session_changed.emit()
        elif kind == "attempt_done":
            self.session.attempt_done(val)
            self.session_changed.emit()
        elif kind == "shot":
            n = self.session.current[0] if self.session.current else None
            caption = (f"Attempt {n} · " if n else "") + cs_library.shot_label(val)
            path = val

            def job():
                img = QImage(str(path))
                if not img.isNull():
                    self.q.put(("_live", (img, caption)))
            self._bg(job)
        elif kind == "_live":
            self.live_shot.emit(*val)
        elif kind == "run_saved":
            self.reload_runs()
        elif kind == "new_world":
            if not (cs_paths.SAVES / self.s["template_world"] / "level.dat").is_file() or self.template_too_new():
                self.set_setting("template_world", val)
                self.say(f"Template world set to '{val}'.", "ok")
        elif kind == "done":
            val = val or {}
            if val.get("task") not in (None, self._running):
                return                                  # an older task's late word: not this one
            self._running = None
            self.task = None
            watchdog, self._watchdog_stopped = self._watchdog_stopped, False
            self.session.finished()
            self.busy_changed.emit(False, "")
            self.session_changed.emit()
            if val.get("killed"):
                if not watchdog:                 # the watchdog already said why
                    self.say("The task didn't stop in time, so it was ended together with its game. "
                             "Checking for files it left behind...", "warn")
                self.scan_leftovers()
            elif val.get("exit") not in (0, None):
                self.say(f"(The worker ended with code {val.get('exit')}; details are in "
                         f"{cs_paths.WORK_DIR / 'worker.log'})", "warn")
            if not self.closing:
                self.status.emit("Idle")
            self.setup_changed.emit()
            self.reload_runs()
        elif kind == "_runs":
            self._runs_loading = False
            if val is not None:
                self.runs = val
                self.runs_loaded.emit(val)
                self.index_runs(val)
                self.measure_archive(val)
            if self._runs_again:
                self._runs_again = False
                self.reload_runs()
        elif kind == "_image":
            self.image_loaded.emit(*val)
        elif kind == "_deleted":
            ok, bad = val
            self.say(f"Deleted {ok} run(s)" + (f"; {bad} could not be deleted (in use?)" if bad else "."),
                     "warn" if bad else "")
            self.runs_deleted.emit(ok, bad)
            self.reload_runs()
        elif kind == "_measured":
            self.selection_measured.emit(*val)
        elif kind == "_leftovers":
            self.leftovers_found.emit(*val)
        elif kind == "_cleaned":
            self.say(f"Deleted leftover files ({cs_common.fmt_size(val)} freed).", "ok")
        elif kind == "_addons":
            self.addons_missing = cs_common.missing_addons()
            if self.addons_missing:
                self.say("Some add-ons still aren't installed: " + ", ".join(self.addons_missing)
                         + ". The lines above say why.", "bad")
            else:
                self.say("Python's add-ons are installed.", "ok")
            self.setup_changed.emit()
        elif kind == "_rtc":
            self.rtc_checked.emit(bool(val))
        elif kind == "_cover":
            self.covers[val[0]] = val[1]
        elif kind == "_watchdog":
            if self.worker.busy:
                self.say(f"Watchdog: {val}. The task and its game were stopped.", "bad")
                self._watchdog_stopped = True
                self.worker.kill()
                self.watchdog_tripped.emit(val)
        elif kind == "_thumb":
            self.thumb_ready.emit(*val)
        elif kind == "_facts":
            self.facts[val[0]] = val[1]
            self.facts_ready.emit(*val)
        elif kind == "_archive":
            self.archive_measured.emit(*val)
        elif kind == "_sent":
            ok, text = val
            self.say(f"Sent the world to {text}." if ok else f"Couldn't send the world: {text}",
                     "ok" if ok else "warn")
            self.world_sent.emit(ok, text)
        elif kind == "_restored":
            ok, text = val
            self.say(f"Put back the original world of {text}." if ok
                     else f"Couldn't put back the original world of {text}", "ok" if ok else "warn")
            self.reload_runs()
        elif kind == "_mappings":
            version, ok, text = val
            self.say(text, "ok" if ok else "warn")
            self.mappings_ready.emit(version, ok, text)
        elif kind == "hotkey_status":
            tag, ok = val
            self.hotkey_status[tag] = ok
            self.hotkeys_changed.emit()
        elif kind == "hotkey":
            self.hotkey_pressed.emit(val)
        # "stats" and anything unknown: nothing to do (the session counts attempt_done)
