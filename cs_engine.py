"""
The Engine: everything that drives one RTCV blast -> launch -> verify -> screenshot ->
archive attempt, and the retry loop around it. Runs entirely in App's worker thread.
"""
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import zipfile
from datetime import datetime
from pathlib import Path

import minecraft_launcher_lib
import pyautogui
from minecraft_launcher_lib.command import get_minecraft_command

import cs_capture
import cs_common
import cs_library
import cs_naming
import cs_patch
import cs_paths
import cs_pictures
import cs_rtc
import cs_settings
import cs_title
import cs_win32
from cs_win32 import close_game_windows, find_game_hwnd

pyautogui.FAILSAFE = True   # slam the mouse into a screen corner to abort RTCV clicking
pyautogui.PAUSE = 0.15

NO_MOUSE_WAIT = 10        # seconds to wait for a jar after pressing Blast without the mouse
TERRAIN_TIMEOUT = 30      # seconds to wait for terrain to show after joining
MIN_LOAD_TIMEOUT = 45     # the load timeout never adapts below this
LOG_LIMIT = 50 << 20      # a kept console log larger than this keeps only its start and end
BLAST_TIMEOUT = 60        # seconds to wait for FileStub to produce the new jar
LOAD_TIMEOUT = 120        # seconds to wait for the player to join the world
EXIT_TIMEOUT = 30         # seconds to let the game save and close
EXIT_GRACE_AFTER_STOP = 10  # if Stop is pressed while the game is closing, wait this much at most
PLAY_SAVE_TIMEOUT = 20    # Stop while playing a run corrupted: time the game gets to save and close
MAX_RTCV_FAILS_IN_A_ROW = 3
MAX_SAFETY_FAILS_IN_A_ROW = 2
JOIN_MARK = "logged in with entity id"
SERVER_START = "Starting integrated minecraft server"   # the world is opening (older versions: stop clicking)
SERVER_STOP = "Stopping server"                          # the world is being saved and closed
# The corruption broke the game's built-in data (registries): the game won't open the world and
# offers "Safe Mode" instead, which can't help (the broken data is inside the jar itself).
DATA_FAIL = "Failed to load datapacks"
DATA_FAIL_REASON = "the corruption broke the game's built-in data (it offered Safe Mode)"
SAVED_QUIET = 3           # older versions: after the world is saved, seconds of quiet log = done
STRIP_FROM_TEMPLATE = ["region", "entities", "poi", "DIM-1", "DIM1",
                       "playerdata", "stats", "advancements", "session.lock"]
NO_WINDOW = cs_common.CREATE_NO_WINDOW   # the worker has no console; don't give the game one

# force_rmtree already covers this (retry + fix read-only files); one implementation,
# shared with EMERGENCY_STOP/Uninstall/Clean_Up_Old_Version.
remove_tree = cs_common.force_rmtree


class StopRequested(Exception):
    pass


def make_unsigned_copy(src, dst):
    """Remove the Mojang signature files so a modified jar still loads (tutorial step 8)."""
    removed = []
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w") as zout:
        for item in zin.infolist():
            up = item.filename.upper()
            if up.startswith("META-INF/") and up.endswith((".SF", ".RSA", ".DSA", ".EC")):
                removed.append(item.filename)
                continue
            zout.writestr(item, zin.read(item.filename))
    return removed


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def free_name(folder, name):
    """folder/name, or folder/'name (2)' etc. if that is taken."""
    dest, n = Path(folder) / name, 2
    while dest.exists():
        dest, n = Path(folder) / f"{name} ({n})", n + 1
    return dest


def strip_generated(world):
    """Remove the land a game has already made (and the player's progress), keeping the
    seed, settings and where the player stands, so the next game makes the land afresh."""
    for item in STRIP_FROM_TEMPLATE:
        p = Path(world) / item
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        elif p.exists():
            p.unlink()


def keep_log(src, dest):
    """Copy a console log; one larger than LOG_LIMIT (a corrupted game can print the same
    error millions of times) keeps only its first and last part (10 MB each)."""
    if src.stat().st_size <= LOG_LIMIT:
        shutil.copy2(src, dest)
        return
    keep = min(10 << 20, LOG_LIMIT // 4)
    with open(src, "rb") as f, open(dest, "wb") as out:
        out.write(f.read(keep))
        out.write(b"\n\n[... Corruption Studio left out the middle of this very long log ...]\n\n")
        f.seek(-keep, os.SEEK_END)
        out.write(f.read())


class LogTail:
    """Follows a growing log file, reading only what was added since the last look
    (a corrupted game can write a very large log). Watches for several lines at once;
    found[marker] is when each was first seen, grew_at when the log last grew."""
    CHUNK = 1 << 20
    WATCH = (JOIN_MARK, SERVER_START, SERVER_STOP, DATA_FAIL)

    def __init__(self, path, watch=WATCH):
        self.path = path
        self.pos = 0
        self.carry = ""
        self.watch = list(watch)
        self.found = {}
        self.grew_at = time.time()

    def poll(self):
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                while True:
                    data = f.read(self.CHUNK)
                    if not data:
                        break
                    self.pos += len(data)
                    self.grew_at = time.time()
                    text = self.carry + data.decode("utf-8", "replace")
                    for m in self.watch:
                        if m not in self.found and m in text:
                            self.found[m] = time.time()
                    longest = max(len(m) for m in self.watch)
                    self.carry = text[-(longest - 1):] if longest > 1 else ""
        except OSError:
            pass

    def seen(self, marker):
        if marker not in self.watch:
            self.watch.append(marker)          # from now on (text read before isn't searched again)
        if marker not in self.found:
            self.poll()
        return marker in self.found


# ============================ ENGINE (runs in the worker process) ============================
class Engine:
    def __init__(self, q):
        self.q = q
        self.stop = threading.Event()
        self.s = cs_settings.load_settings()
        self._hcache = {}
        self.started = time.time() - 2      # files newer than this were made by this task
        self.last_saved = None              # folder name of the run archived last
        self.capture = cs_capture.Capture(log=self.log, sleep=self.sleep)
        self.mouse_only = False             # set once pressing Blast without the mouse fails
        self.picture_problems = {}          # screenshot name -> why it's unusable
        self.placed = {}                    # world -> where it is while an older version plays it

    # ---- plumbing ----
    def log(self, msg):
        self.q.put(("log", msg))

    def status(self, msg):
        self.q.put(("status", msg))

    def stage(self, key):
        """Where an attempt is: blast, launch, load, capture or save (for the Run page)."""
        self.q.put(("stage", key))

    def sleep(self, secs):
        end = time.time() + secs
        while time.time() < end:
            if self.stop.is_set():
                raise StopRequested()
            time.sleep(min(0.25, max(0.0, end - time.time())))

    # ---- the screen must be on: the game is watched through its picture ----
    @staticmethod
    def screen_hidden():
        return cs_win32.screen_hidden()

    def wait_for_screen(self):
        """Under the screen saver or lock screen the game can't be seen (pictures fail; an
        older version doesn't even draw its title screen), so attempts wait instead of failing."""
        if not self.screen_hidden():
            return
        self.log("Windows' screen saver or lock screen is on, so the game can't be seen. Waiting "
                 "until it's gone...")
        while self.screen_hidden():
            self.status("Waiting for the screen saver or lock screen to go away...")
            self.sleep(2)
        self.log("The screen is back: carrying on.")

    @property
    def ver(self):
        return self.s["mc_version"]

    def clean_jar(self):
        return cs_paths.clean_jar(self.ver)

    # ---- versions with and without Quick Play ----
    @staticmethod
    def quick_play(ver):
        """Can this version be told which world to open (Quick Play, 1.20 and newer)?"""
        try:
            text = (cs_paths.VERSIONS / ver / f"{ver}.json").read_text(encoding="utf-8")
        except OSError:
            return True            # not installed: nothing will launch anyway
        return "quickPlaySingleplayer" in text

    def lwjgl2(self, ver=None):
        """Minecraft up to 1.12 is built on LWJGL 2, whose windows take typed text differently."""
        ver = ver or self.ver
        try:
            return "org.lwjgl.lwjgl:lwjgl:2" in (cs_paths.VERSIONS / ver / f"{ver}.json").read_text(encoding="utf-8")
        except OSError:
            return False

    def game_dir(self, ver=None):
        """The game's own folder: the private game folder, or for a version without Quick
        Play a folder of its own, whose world list only ever holds the world being opened
        (so clicking the first world can't open anything else; see cs_title.py). It also
        keeps the old game's options.txt apart from the new one's."""
        ver = ver or self.ver
        return cs_paths.MC_DIR if self.quick_play(ver) else cs_paths.OLDER_DIR / ver

    def options(self, world=None, ver=None):
        """Launch options. `ver` is the Minecraft version underneath (the corrupted version
        is named after the run, so its natives are found in the base version's folder)."""
        ver = ver or self.ver
        o = {"username": "Corruptor", "uuid": "00000000-0000-0000-0000-000000000000",
             "token": "", "gameDirectory": str(self.game_dir(ver)),
             "nativesDirectory": str(cs_paths.VERSIONS / ver / "natives"),
             "jvmArguments": [f"-Xmx{int(self.s.get('game_ram_mb', 2048))}M"],
             "customResolution": True, "resolutionWidth": str(self.s.get("game_width", 1280)),
             "resolutionHeight": str(self.s.get("game_height", 720))}
        if world and self.quick_play(ver):
            o["quickPlaySingleplayer"] = world
        return o

    def place_world(self, world, ver=None):
        """For a version without Quick Play: move the world into that version's own game
        folder, alone. Anything else there (left by a game that was ended by force) goes
        back to the saves folder first. Returns where the world is now."""
        ver = ver or self.ver
        src = cs_paths.SAVES / world
        if self.quick_play(ver):
            return src
        saves = self.game_dir(ver) / "saves"
        saves.mkdir(parents=True, exist_ok=True)
        for other in list(saves.iterdir()):
            if other.name == world:          # an old copy of this same world: replaced below
                remove_tree(other)
                continue
            shutil.move(str(other), str(free_name(cs_paths.SAVES, other.name)))
            self.log(f"   (moved '{other.name}' from the {ver} game folder back to the saves folder)")
        os.replace(src, saves / world)
        self.placed[world] = saves / world
        return saves / world

    def world_dir(self, world):
        """Where a world being played is right now (see place_world)."""
        return self.placed.get(world, cs_paths.SAVES / world)

    def remove_world(self, world):
        remove_tree(self.world_dir(world))
        self.placed.pop(world, None)

    def join_route(self, ver=None):
        """None for a version with Quick Play; otherwise what clicks through its title screen."""
        ver = ver or self.ver
        if self.quick_play(ver):
            return None
        return cs_title.TitleRoute(self.game_dir(ver) / "options.txt", log=self.log)

    def step_route(self, route, proc, tail):
        if route and not route.done:
            hwnd = find_game_hwnd(proc.pid)
            if hwnd:
                route.step(hwnd, starting=tail.seen(SERVER_START) or tail.seen(JOIN_MARK))

    def close_game(self, proc, tail, older, timeout=EXIT_TIMEOUT):
        """Ask the game to close (like clicking its X) and wait for it. Returns "closed",
        "saved" (an older version saved its world and went quiet but its process didn't
        end, so it was ended; the world is complete) or "hung".
        A game that is already saving gets to finish even if Stop is pressed now, so a good
        run isn't lost at the last second -- but not for long."""
        asked = time.time()
        close_game_windows(proc.pid)
        deadline = asked + timeout
        while proc.poll() is None and time.time() < deadline:
            if self.stop.is_set():
                deadline = min(deadline, time.time() + EXIT_GRACE_AFTER_STOP)
            if older and tail is not None:
                tail.poll()
                stopped = tail.found.get(SERVER_STOP)
                if stopped and stopped >= asked - 1 and time.time() - tail.grew_at > SAVED_QUIET:
                    self.kill(proc)
                    return "saved"
            time.sleep(0.25)
        return "closed" if proc.poll() is not None else "hung"

    def ref_hashes(self):
        """sha256 of the clean jar and of the unsigned target jar (cached until they change)."""
        out = {}
        for key, p in (("clean", self.clean_jar()), ("target", cs_paths.TARGET_JAR)):
            st = p.stat()
            ck = (str(p), st.st_mtime_ns, st.st_size)
            if self._hcache.get(key, (None,))[0] != ck:
                self._hcache[key] = (ck, sha256(p))
            out[key] = self._hcache[key][1]
        return out

    # ---- naming: codeword.word.word, e.g. "magic.tree.chaos" (logic lives in cs_naming.py) ----
    @staticmethod
    def sanitize_codeword(raw):
        return cs_naming.sanitize_codeword(raw)

    def pick_codeword(self):
        """The first word: fixed for one Start-to-Stop loop, so every run it makes
        groups together and is easy to recognise. A user-set codeword is reused
        as-is; leaving it blank auto-picks a fresh one every time Start is pressed."""
        return self.sanitize_codeword(self.s.get("codeword", ""))

    @staticmethod
    def used_run_ids():
        """Every run_id already sitting in the archive, so new random names never
        collide with a run that's already there."""
        return cs_naming.used_run_ids(cs_paths.ARCHIVE_DIR)

    @staticmethod
    def new_run_id(codeword, used):
        """codeword + two random, distinct words that together aren't already in `used`."""
        return cs_naming.new_run_id(codeword, used)

    # ---- one-time setup ----
    def install(self):
        cs_paths.MC_DIR.mkdir(parents=True, exist_ok=True)
        cs_paths.FILESTUB_DIR.mkdir(parents=True, exist_ok=True)
        cs_paths.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        self.log(f"Downloading Minecraft {self.ver} (a few hundred MB, one time). "
                 "This can take 5-15 minutes...")

        def set_progress(v):
            if self.stop.is_set():
                raise StopRequested()
            self.q.put(("progress", (v, None)))

        callback = {"setStatus": lambda t: self.status(t),
                    "setProgress": set_progress,
                    "setMax": lambda v: self.q.put(("progress", (None, v)))}
        minecraft_launcher_lib.install.install_minecraft_version(
            self.ver, str(cs_paths.MC_DIR), callback=callback)
        removed = make_unsigned_copy(self.clean_jar(), cs_paths.TARGET_JAR)
        self.log(f"Made the target jar (removed signature files: {removed or 'none found'}).")
        self.log(f"Now in RTC, drag {cs_paths.TARGET_JAR} into FileStub's Quick Load zone.")

    def make_template(self):
        self.log(f"Minecraft is opening. Create a singleplayer world named exactly "
                 f"'{self.s['template_world']}' (set your seed on the World tab), enter it, "
                 "then quit to the title and close the game.")
        self.status("Waiting for you to make the template world...")
        before = self.world_names()
        game_dir = self.game_dir()
        proc, out = self.launch(self.ver, None, cs_paths.WORK_DIR / "template_console.log", corrupted=False)
        out.close()
        try:
            while proc.poll() is None:
                self.sleep(1)
        finally:
            if proc.poll() is None:
                proc.kill()
            if game_dir != cs_paths.MC_DIR:      # an older version: its new world joins the others
                for d in list((game_dir / "saves").glob("*")) if (game_dir / "saves").is_dir() else []:
                    if (d / "level.dat").is_file():
                        cs_paths.SAVES.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(d), str(free_name(cs_paths.SAVES, d.name)))
        new = self.world_names() - before
        if (cs_paths.SAVES / self.s["template_world"]).is_dir():
            self.log("Template world found. You're set.")
        elif new:
            newest = max(new, key=lambda n: (cs_paths.SAVES / n).stat().st_mtime)
            self.q.put(("new_world", newest))
            self.log(f"Found your new world '{newest}'. Choose it as the template world in "
                     "Setup (the new window does this for you).")
        else:
            self.log(f"Couldn't find the world '{self.s['template_world']}' or any new world. "
                     "Make sure you choose Save and Quit to Title before closing the game.")

    @staticmethod
    def world_names():
        """Worlds in the game's saves folder (folders holding a level.dat)."""
        if not cs_paths.SAVES.is_dir():
            return set()
        return {d.name for d in cs_paths.SAVES.iterdir() if (d / "level.dat").is_file()}

    # ---- the game's own options ----
    def prepare_game(self, ver=None):
        """Set the game options the app depends on in the game's folder (options.txt),
        keeping all your other options. Most important: the game must not pause when its
        window isn't in front, or every picture shows the pause menu. (Options an older
        version doesn't know are ignored by it.)"""
        s = self.s
        game_dir = self.game_dir(ver)
        managed = {"pauseOnLostFocus": "false", "renderDistance": str(int(s.get("render_distance", 16))),
                   "fullscreen": "false", "onboardAccessibility": "false", "tutorialStep": "none",
                   "skipMultiplayerWarning": "true", "narrator": "0"}
        if s.get("mute_game"):
            managed["soundCategory_master"] = "0.0"
        path = game_dir / "options.txt"
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            lines = []
        if not s.get("mute_game") and "soundCategory_master:0.0" in lines:
            managed["soundCategory_master"] = "1.0"          # undo the app's own muting only
        seen = set()
        for i, line in enumerate(lines):
            key = line.split(":", 1)[0]
            if key in managed:
                lines[i] = f"{key}:{managed[key]}"
                seen.add(key)
        lines += [f"{k}:{v}" for k, v in managed.items() if k not in seen]
        game_dir.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name("options.txt.tmp")
        tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(tmp, path)

    # ---- how long loading normally takes ----
    TIMINGS = "timings.json"

    def load_timeout(self):
        """Three times your usual load time for this Minecraft version (from recent good
        loads), between 45 s and 120 s. Versions load at very different speeds (1.8 in a few
        seconds, 1.20 in twenty), so each keeps its own list; the old shared list is used
        until a version has three of its own."""
        try:
            data = json.loads((cs_paths.WORK_DIR / self.TIMINGS).read_text(encoding="utf-8"))
            times = data.get(f"load {self.ver}") or data.get("load") or []
        except (OSError, ValueError, AttributeError):
            return LOAD_TIMEOUT
        if not isinstance(times, list) or len(times) < 3:
            return LOAD_TIMEOUT
        typical = sorted(times)[len(times) // 2]
        return max(MIN_LOAD_TIMEOUT, min(LOAD_TIMEOUT, 3 * typical))

    def remember_load_time(self, seconds):
        path = cs_paths.WORK_DIR / self.TIMINGS
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            assert isinstance(data, dict)
        except (OSError, ValueError, AssertionError):
            data = {}
        key = f"load {self.ver}"
        data[key] = (list(data.get(key, [])) + [round(seconds, 1)])[-20:]
        try:
            path.write_text(json.dumps(data), encoding="utf-8")
        except OSError:
            pass

    # ---- RTCV driving ----
    def calibrate(self):
        for i in range(5, 0, -1):
            self.status(f"Hover over RTC's Blast Tools > Corrupt button... capturing in {i}")
            self.sleep(1)
        x, y = pyautogui.position()
        info = cs_rtc.describe(x, y)
        if info and info["known"] and not info["rtc"]:
            self.log(f"Not saved: that spot is on '{info['title']}' ({info['exe']}), not on RTC. Put the "
                     "mouse on RTC's Blast Tools > Corrupt button and calibrate again.")
            return
        cal = {"blast": [x, y]}
        if info and info["known"]:
            cal["window"] = {k: info[k] for k in ("exe", "title", "offset")}
        cs_paths.WORK_DIR.mkdir(parents=True, exist_ok=True)
        cs_paths.CAL_FILE.write_text(json.dumps(cal), encoding="utf-8")
        where = f"on RTC's window '{info['title']}'" if cal.get("window") else f"at ({x}, {y}) on screen"
        self.log(f"Saved the Blast button position {where}. RTC can be moved now: the press follows it.")

    def blast(self):
        """Press RTC's Blast button and return the new jar FileStub writes. RTC is brought
        forward and the spot checked first; nothing is pressed if it isn't on RTC."""
        if not cs_paths.CAL_FILE.exists():
            raise RuntimeError("RTCV: not calibrated yet")
        cal = json.loads(cs_paths.CAL_FILE.read_text(encoding="utf-8"))
        x, y, hwnd = cs_rtc.locate(cal)
        if hwnd:
            cs_rtc.bring_forward(hwnd)
        problem = cs_rtc.check_spot(x, y)
        if problem:
            raise RuntimeError(f"RTCV: didn't press Blast because {problem}. Make sure RTC is open "
                               "with nothing over its Blast button.")
        before = set(cs_paths.FILESTUB_DIR.rglob("*.jar"))
        if self.s.get("blast_without_mouse", True) and not self.mouse_only:
            pressed, what = cs_rtc.press_without_mouse(x, y)
            if pressed:
                jar = self.wait_for_jar(before, NO_MOUSE_WAIT)
                if jar:
                    return jar
                what = "RTC didn't react to it"
            self.mouse_only = True
            self.log(f"   (couldn't press Blast without the mouse: {what}; clicking it instead from now on)")
        pyautogui.click(x, y)
        jar = self.wait_for_jar(before, BLAST_TIMEOUT)
        if jar is None:
            raise RuntimeError(f"RTCV: no new .jar appeared in {cs_paths.FILESTUB_DIR} "
                               "(wrong button, or FileStub has no target loaded)")
        return jar

    def wait_for_jar(self, before, timeout):
        """The new jar FileStub writes, once it is complete; None if none appears in time."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            new = [p for p in cs_paths.FILESTUB_DIR.rglob("*.jar") if p not in before and p != cs_paths.TARGET_JAR]
            if new:
                jar = max(new, key=lambda p: p.stat().st_mtime)
                last, done_by = -1, time.time() + 30
                while time.time() < done_by:
                    try:
                        size = jar.stat().st_size
                        if size > 0 and size == last:
                            with zipfile.ZipFile(jar):
                                return jar
                    except (OSError, zipfile.BadZipFile):
                        size = -1
                    last = size
                    self.sleep(0.4)
                raise RuntimeError("RTCV: new jar never finished writing")
            self.sleep(0.25)
        return None

    def test_blast(self):
        self.status("Test blast in 3 seconds...")
        self.sleep(3)
        jar = self.blast()
        try:
            ref = self.ref_hashes()
            if sha256(jar) in (ref["clean"], ref["target"]):
                self.log(f"TEST FAILED: FileStub wrote '{jar.name}' but it is IDENTICAL to the "
                         "clean jar. Nothing was corrupted. Check your engine settings.")
                return
            if cs_paths.jar_matches(jar, self.ver) is False:
                self.log(f"TEST FAILED: FileStub blasted a jar that isn't Minecraft {self.ver}. Press "
                         "Reinstall in Setup, then load target.jar into FileStub again.")
                return
            changed = len(cs_patch.changed_files(self.clean_jar(), jar))
            self.log(f"TEST OK: FileStub wrote '{jar.name}' ({changed} game files corrupted).")
            # launch-safety check: build the real launch command and inspect it (no game starts)
            name = f"{self.ver}-ctest00"
            try:
                self.make_version(name, jar)
                cmd = get_minecraft_command(name, str(cs_paths.MC_DIR), self.options(self.s["template_world"]))
                self.verify_command(cmd, name)
                self.log(f"LAUNCH CHECK OK: the game would run {name}.jar (the corrupted jar) "
                         "and the clean jar is NOT on its classpath.")
            except Exception as e:  # noqa: BLE001
                self.log(f"LAUNCH CHECK FAILED: {e}")
            finally:
                remove_tree(cs_paths.VERSIONS / name)
        finally:
            cs_common.force_remove_file(jar)

    # ---- per-attempt setup ----
    def purge_filestub_outputs(self):
        """Delete corrupted jars FileStub wrote for earlier attempts of this task. Each
        attempt deletes its own, but FileStub sometimes still holds the file open at that
        moment. Older ones are left for the window's leftover check, which asks first."""
        for p in cs_paths.FILESTUB_DIR.rglob("*.jar"):
            try:
                mine = p != cs_paths.TARGET_JAR and p.stat().st_mtime >= self.started
            except OSError:
                continue
            if mine:
                cs_common.force_remove_file(p)

    def make_version(self, name, jar, base_ver=None):
        """base_ver defaults to the current setting, but play_run() passes the
        version a saved run actually recorded, in case that's since changed."""
        base_ver = base_ver or self.ver
        base = cs_paths.VERSIONS / base_ver
        vdir = cs_paths.VERSIONS / name
        vdir.mkdir(parents=True, exist_ok=True)
        meta = json.loads((base / f"{base_ver}.json").read_text(encoding="utf-8"))
        meta["id"] = name
        meta["jar"] = name          # the launcher library trusts this key: point it at OUR jar
        meta.pop("inheritsFrom", None)
        (vdir / f"{name}.json").write_text(json.dumps(meta), encoding="utf-8")
        shutil.copy2(jar, vdir / f"{name}.jar")

    def make_world(self, world):
        dst = cs_paths.SAVES / world
        shutil.copytree(cs_paths.SAVES / self.s["template_world"], dst)
        strip_generated(dst)

    def verify_command(self, cmd, name):
        """Refuse to launch unless the CORRUPTED jar is on the classpath and the clean one isn't."""
        idx = next((i for i, a in enumerate(cmd) if a in ("-cp", "-classpath")), None)
        if idx is None or idx + 1 >= len(cmd):
            raise RuntimeError("SAFETY: the launch command has no classpath to check")
        entries = [cs_paths.norm_path(p) for p in cmd[idx + 1].split(os.pathsep) if p]
        good = cs_paths.norm_path(cs_paths.VERSIONS / name / f"{name}.jar")
        clean = cs_paths.norm_path(self.clean_jar())
        vroot = cs_paths.norm_path(cs_paths.VERSIONS)
        if good not in entries:
            raise RuntimeError("SAFETY: the corrupted jar is not on the game's classpath")
        if clean in entries:
            raise RuntimeError("SAFETY: the CLEAN jar is on the game's classpath")
        others = [e for e in entries if e.startswith(vroot + os.sep) and e != good]
        if others:
            raise RuntimeError(f"SAFETY: an unexpected version jar is on the classpath: {others[0]}")
        if "--version" in cmd:
            v = cmd[cmd.index("--version") + 1]
            if v != name:
                raise RuntimeError(f"SAFETY: the game was told to run version '{v}', not '{name}'")
        return good

    def confirm_running_jar(self, pid, name):
        """Ask Windows which files the running game has open.
        True = the corrupted jar is open. False = the CLEAN jar is open (bad).
        None = couldn't tell (not an error)."""
        try:
            import psutil
            files = {cs_paths.norm_path(f.path) for f in psutil.Process(pid).open_files()}
        except Exception:  # noqa: BLE001
            return None
        if cs_paths.norm_path(self.clean_jar()) in files:
            return False
        return True if cs_paths.norm_path(cs_paths.VERSIONS / name / f"{name}.jar") in files else None

    def launch(self, version, world, logfile, ver=None, corrupted=True):
        """Start the game: `version` is what runs (a corrupted version's name, or the plain
        version), `ver` the Minecraft version underneath (default: the setting), `world` the
        world to open (None: the title screen). The game's output goes to `logfile`.
        corrupted: refuse to start unless the corrupted jar, and not the clean one, is what
        the game will run. Returns (process, open log file)."""
        ver = ver or self.ver
        self.prepare_game(ver)
        cmd = get_minecraft_command(version, str(cs_paths.MC_DIR), self.options(world, ver))
        if corrupted:
            self.verify_command(cmd, version)             # hard stop if it isn't the corrupted jar
        log = open(logfile, "w", encoding="utf-8", errors="replace")
        # stdin=DEVNULL matters: inheriting the worker's stdin pipe, which the worker is
        # blocked reading for "stop", hangs the game at start-up (Windows serialises I/O
        # on a pipe that has a read waiting).
        try:
            proc = subprocess.Popen(cmd, cwd=str(self.game_dir(ver)), stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        except Exception:
            log.close()
            raise
        return proc, log

    @staticmethod
    def kill(proc):
        if proc and proc.poll() is None:
            proc.kill()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                pass

    # ---- archiving (shared by a clean success and a keep-worthy post-join crash) ----
    def _archive_run(self, *, run_id, name, world, new_jar, h_new, ref, handle, shots_dir, tmp_log,
                     log, status, reason=""):
        s = self.s
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        dest = cs_paths.ARCHIVE_DIR / f"{stamp}_{run_id}"
        shutil.copytree(self.world_dir(world), dest / "world")
        shutil.copytree(shots_dir, dest / "screenshots")
        corruption = self.keep_corruption(new_jar, dest, name) if s["keep_jar"] else None
        if log:
            try:
                log.flush()
            except (ValueError, OSError):  # noqa: BLE001
                pass
        if tmp_log.exists():
            keep_log(tmp_log, dest / "console.log")
        (dest / "info.json").write_text(json.dumps({
            "run_id": run_id,
            "made_with": f"Corruption Studio {cs_common.APP_VERSION}",
            "codeword": run_id.split(".")[0],
            "notes": s.get("run_notes", ""),
            "version": self.ver,
            "status": status,
            "filestub_jar_name": new_jar.name,
            "camera_180": bool(s.get("camera_180")),
            "screenshots": len(list((dest / "screenshots").glob("*.png"))),
            "timestamp": stamp,
            "template_world": s["template_world"],
            "capture": {k: s.get(k) for k in ("chunk_wait", "screenshots", "camera_180", "hide_hud")},
            "corruption": corruption,
            "failure": reason or None,
            "pictures": dict(self.picture_problems) or None,
            "verification": {
                "jar_differs_from_clean": True,
                "jar_copy_matches_filestub_output": True,
                "corrupted_jar_on_classpath": True,
                "clean_jar_on_classpath": False,
                "running_game_has_corrupted_jar_open": True if handle else None,
                "corrupted_jar_sha256": h_new,
                "clean_jar_sha256": ref["clean"],
            },
        }, indent=2), encoding="utf-8")
        self.q.put(("run_saved", dest.name))
        self.last_saved = dest.name
        return dest

    def keep_corruption(self, new_jar, dest, name, base_ver=None):
        """Keep what the blast changed as a small patch (under about 1 MB instead of a
        40 MB jar). If that fails for any reason, keep the whole jar as before."""
        clean = cs_paths.clean_jar(base_ver or self.ver)
        try:
            m = cs_patch.make_patch(clean, new_jar, dest / cs_patch.PATCH_NAME)
            return {"storage": "patch", "file": cs_patch.PATCH_NAME,
                    "changed_files": len(m["stored"]), "changed": m["stored"][:500]}
        except Exception as e:  # noqa: BLE001
            (dest / cs_patch.PATCH_NAME).unlink(missing_ok=True)
            self.log(f"   (couldn't make a small patch, keeping the whole jar instead: {e})")
            shutil.copy2(new_jar, dest / f"{name}.jar")
            try:
                changed = cs_patch.changed_files(clean, new_jar)
            except Exception:  # noqa: BLE001
                changed = []
            return {"storage": "jar", "file": f"{name}.jar", "changed_files": len(changed),
                    "changed": changed[:500]}

    def corrupted_jar_for(self, run_dir, info, out):
        """Put a kept run's corrupted jar at `out`: copied if the whole jar was kept,
        rebuilt from its patch otherwise. Returns False if the run kept neither."""
        jars = list(run_dir.glob("*.jar"))
        if jars:
            shutil.copy2(jars[0], out)
            return True
        patch = run_dir / cs_patch.PATCH_NAME
        if not patch.exists():
            return False
        ver = info.get("version", self.ver)
        self.status("Rebuilding the corrupted jar from its patch (a few seconds)...")
        cs_patch.rebuild(cs_paths.clean_jar(ver), patch, out)
        return True

    # ---- the archive: shrinking, exporting ----
    def shrink_runs(self):
        """Replace each kept run's whole corrupted jar (about 40 MB) with a patch of just the
        files the blast changed. A jar is deleted only after its patch has rebuilt it with
        every file's content checked; anything that doesn't check out is left as it was."""
        runs = sorted(d for d in cs_paths.ARCHIVE_DIR.iterdir()
                      if d.is_dir() and not d.name.startswith("_") and list(d.glob("*.jar")))
        total, done, freed, kept = len(runs), 0, 0, []
        if not total:
            self.log("Nothing to shrink: no kept run has a whole jar.")
            return
        self.log(f"Shrinking {total} run(s). Each jar is checked before it is deleted.")
        self.q.put(("progress", (0, total)))
        for i, d in enumerate(runs, 1):
            if self.stop.is_set():
                raise StopRequested()
            self.status(f"Shrinking run {i} of {total}: {d.name}")
            try:
                info = json.loads((d / "info.json").read_text(encoding="utf-8"))
                ver = info.get("version") or self.ver
                clean = cs_paths.clean_jar(ver)
                if not clean.exists():
                    raise RuntimeError(f"Minecraft {ver} isn't installed, so its patch can't be checked")
                jar = list(d.glob("*.jar"))[0]
                size = jar.stat().st_size
                m = cs_patch.make_patch(clean, jar, d / cs_patch.PATCH_NAME, verify=True)
                info["corruption"] = {"storage": "patch", "file": cs_patch.PATCH_NAME,
                                      "changed_files": len(m["stored"]), "changed": m["stored"][:500],
                                      "shrunk_from": jar.name}
                cs_library.write_info(d, info)
                if not cs_common.force_remove_file(jar):
                    raise RuntimeError("the jar is in use, so it was kept (the patch is there too)")
                freed += size
                done += 1
            except Exception as e:  # noqa: BLE001
                kept.append(d.name)
                self.log(f"   {d.name}: left as it was ({e})")
            self.q.put(("progress", (i, None)))
        self.log(f"Shrank {done} of {total} run(s) and freed {cs_common.fmt_size(freed)}."
                 + (f" {len(kept)} left as they were (see above)." if kept else ""))

    def export_jar(self, run_dir, dest):
        """Save a kept run's corrupted jar somewhere else, e.g. to use in Prism."""
        run_dir, dest = Path(run_dir), Path(dest)
        info = json.loads((run_dir / "info.json").read_text(encoding="utf-8"))
        if not self.corrupted_jar_for(run_dir, info, dest):
            self.log(f"{run_dir.name} has no corrupted jar or patch to save.")
            return
        self.log(f"Saved the corrupted jar of {info.get('run_id', run_dir.name)} as {dest}. In Prism: "
                 "Edit instance > Version > Replace Minecraft.jar, using the same Minecraft version "
                 f"({info.get('version', '?')}).")

    # ---- clean reference pictures ----
    def capture_reference(self):
        """Pictures of the template world in the normal game, taken exactly the way an
        attempt takes them, so a run can be shown side by side with what it should look like."""
        s = self.s
        if not self.clean_jar().exists():
            raise RuntimeError(f"Minecraft {self.ver} isn't installed yet (Setup, step 1)")
        world = "play_clean_reference"
        tmp = cs_paths.WORK_DIR / "reference_tmp"
        remove_tree(tmp)
        shots = tmp / "screenshots"
        shots.mkdir(parents=True)
        log_path = tmp / "console.log"
        n_shots = int(s["screenshots"]) or 3
        proc = log = None
        cs_win32.keep_awake(True)
        try:
            self.wait_for_screen()
            remove_tree(cs_paths.SAVES / world)
            self.make_world(world)
            self.place_world(world)
            route = self.join_route()
            self.stage("launch")
            self.status("Launching the normal game for clean reference pictures...")
            proc, log = self.launch(self.ver, world, log_path, corrupted=False)
            self.stage("load")
            tail, t0 = LogTail(log_path), time.time()
            while not tail.seen(JOIN_MARK):
                if proc.poll() is not None and not tail.seen(JOIN_MARK):
                    raise RuntimeError("the normal game closed before it reached the world")
                if tail.seen(DATA_FAIL):
                    raise RuntimeError("the normal game couldn't load its data packs")
                if time.time() - t0 > self.load_timeout():
                    raise RuntimeError("the normal game never reached the world")
                self.step_route(route, proc, tail)
                self.status(f"Loading the template world... ({int(time.time() - t0)}s)")
                self.sleep(0.5)
            self.stage("capture")
            wait = float(s["chunk_wait"])
            crashed, hud = self._wait_and_shoot(proc, wait, n_shots, shots, "shot", False)
            if s.get("camera_180") and not crashed:
                try:
                    self.turn_around(proc.pid)
                    self._wait_and_shoot(proc, wait, n_shots, shots, "shot_180", hud)
                except Exception as e:  # noqa: BLE001
                    self.log(f"   (camera 180 turn failed: {e})")
            self.stage("save")
            self.close_game(proc, tail, older=route is not None)
            pics = sorted(shots.glob("*.png"))
            if not pics:
                raise RuntimeError("no pictures were taken")
            dest = cs_library.reference_dir(s["template_world"], self.ver)
            remove_tree(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(shots, dest)
            (dest / "reference.json").write_text(json.dumps({
                "template_world": s["template_world"], "version": self.ver, "chunk_wait": wait,
                "screenshots": n_shots, "camera_180": bool(s.get("camera_180")),
                "taken": datetime.now().strftime("%Y-%m-%d_%H-%M-%S")}, indent=2), encoding="utf-8")
            self.log(f"Saved {len(pics)} clean reference picture(s) of '{s['template_world']}'. "
                     "The viewer can now show runs side by side with them.")
        finally:
            cs_win32.keep_awake(False)
            self.kill(proc)
            if log:
                log.close()
            time.sleep(0.5)
            self.remove_world(world)
            remove_tree(tmp)

    def _crashed_after_join(self, reason, status="crashed_after_join", **archive_kwargs):
        """The game crashed (or hung) after the player joined -- world gen had already
        started. Per the crash-policy setting, that's worth keeping for review even
        though it's never counted as a good run."""
        if self.s.get("keep_crashed_after_join", True):
            try:
                dest = self._archive_run(status=status, reason=reason, **archive_kwargs)
                self.log(f"   kept for review (crashed after joining): {dest.name}")
            except Exception as e:  # noqa: BLE001
                self.log(f"   (couldn't archive the crashed run: {e})")
        return False, reason

    def take_proof(self, pid, shots_dir):
        """One picture with the F3 debug screen open (it shows this run's unique version name)."""
        hwnd = find_game_hwnd(pid)
        if not hwnd:
            return
        path = shots_dir / "proof_debug_screen.png"
        self.capture.proof(hwnd, path)
        self.q.put(("shot", str(path)))

    def turn_around(self, pid):
        """Faces the opposite direction with a chat command (needs cheats in the template
        world -- see the "camera 180" setting)."""
        hwnd = find_game_hwnd(pid)
        if not hwnd:
            raise RuntimeError("couldn't find the game window")
        # @p, not @s: 1.8-1.11 have no @s. Versions up to 1.12 need the text as key presses.
        self.capture.chat_command(hwnd, "/tp @p ~ ~ ~ ~180 ~", keyed=self.lwjgl2())
        self.sleep(0.5)

    def wait_for_terrain(self, proc):
        """After joining, the game still shows "Loading terrain" for a while. Wait until a
        picture of the world itself appears (at most TERRAIN_TIMEOUT), so the time in the
        world counts from when there is something to see."""
        t0 = time.time()
        while time.time() - t0 < TERRAIN_TIMEOUT:
            if proc.poll() is not None:
                return
            hwnd = find_game_hwnd(proc.pid)
            if hwnd:
                try:
                    img = self.capture.grab(hwnd)
                except Exception:  # noqa: BLE001
                    return
                if img is not None and cs_pictures.problem(img) is None:
                    return
            self.status(f"Waiting for the terrain to appear... ({int(time.time() - t0)}s)")
            self.sleep(0.5)

    def _wait_and_shoot(self, proc, wait, n_shots, shots_dir, prefix, hud_hidden):
        """Runs for `wait` seconds, taking up to n_shots pictures spaced evenly across it
        (used for both the normal view and, with camera_180, the turned-around view). A
        black, loading-screen or unchanged picture is taken once more a second later; what
        is still wrong is noted in self.picture_problems. Returns (crashed, hud_hidden)."""
        s = self.s
        marks = [wait * (i + 1) / n_shots for i in range(n_shots)] if n_shots else []
        state = {"taken": 0, "previous": None, "hud": hud_hidden}

        def shoot():
            hwnd = find_game_hwnd(proc.pid)
            if hwnd:
                try:
                    if s["hide_hud"] and not state["hud"]:
                        self.capture.hide_hud(hwnd)
                        state["hud"] = True
                    path = shots_dir / f"{prefix}_{state['taken'] + 1}.png"
                    state["previous"], problem = self.capture.take(hwnd, path, state["previous"])
                    if problem:
                        self.picture_problems[path.name] = problem
                    self.q.put(("shot", str(path)))
                except Exception as e:  # noqa: BLE001
                    self.log(f"   (screenshot failed: {e})")
            state["taken"] += 1

        start = time.time()
        while time.time() - start < wait:
            if proc.poll() is not None:
                return True, state["hud"]
            elapsed = time.time() - start
            self.status(f"In world - {max(0, int(wait - elapsed))}s of chunk wait left")
            if state["taken"] < n_shots and elapsed >= marks[state["taken"]] - 0.3:
                shoot()
            self.sleep(0.25)
        # retakes can push the last pictures past the end: take them now rather than never
        while state["taken"] < n_shots and proc.poll() is None:
            shoot()
        return proc.poll() is not None, state["hud"]

    # ---- one attempt ----
    def attempt(self, run_id):
        """run_id looks like 'magic.tree.chaos' (see pick_codeword()/new_run_id()).
        Returns (success, message). Messages starting with 'RTCV:' = clicking problem,
        'SAFETY:' = the corrupted-jar guarantee failed."""
        s = self.s
        name = f"{self.ver}-c{run_id}"
        world = f"corrupt_{run_id}"
        tmp = cs_paths.ARCHIVE_DIR / f"_tmp_{run_id}"
        shots_dir = tmp / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        tmp_log = tmp / "console.log"
        proc = log = new_jar = None
        self.picture_problems = {}
        try:
            if self.stop.is_set():
                raise StopRequested()
            self.purge_filestub_outputs()
            self.stage("blast")
            self.status("Blasting with RTCV...")
            new_jar = self.blast()

            # ---- guarantee 0: the jar is the Minecraft version the app launches ----
            if cs_paths.jar_matches(new_jar, self.ver) is False:
                made_from = cs_paths.jar_version(new_jar)
                raise RuntimeError(f"SAFETY: RTC blasted {'a Minecraft ' + made_from if made_from else 'a'} "
                                   f"jar that isn't Minecraft {self.ver}, the version the app is set to. "
                                   "FileStub's target.jar doesn't match: press Reinstall in Setup, then load "
                                   "target.jar into FileStub again.")

            # ---- guarantee 1: the jar really is corrupted ----
            self.status("Checking the jar was really corrupted...")
            ref = self.ref_hashes()
            h_new = sha256(new_jar)
            if h_new in (ref["clean"], ref["target"]):
                raise RuntimeError("RTCV: the blast left the jar identical to the clean one "
                                   "(nothing was corrupted)")

            self.status("Preparing version and world...")
            self.make_version(name, new_jar)
            vjar = cs_paths.VERSIONS / name / f"{name}.jar"
            if sha256(vjar) != h_new:
                raise RuntimeError("SAFETY: the jar copied into the game folder does not match "
                                   "the corrupted jar FileStub made")
            self.make_world(world)
            self.place_world(world)                       # older versions: alone in their own folder
            route = self.join_route()                     # older versions: click through the title

            # ---- guarantee 2: the game is told to run THAT jar (checked inside launch) ----
            self.stage("launch")
            self.status("Launching Minecraft...")
            proc, log = self.launch(name, world, tmp_log)
            self.stage("load")

            # Read the log BEFORE asking whether the game is still alive, and once more
            # after it has died: a game that dies just after joining is a crash after
            # joining (kept for review), not a startup crash.
            tail = LogTail(tmp_log)
            t0, timeout = time.time(), self.load_timeout()
            while not tail.seen(JOIN_MARK):
                if proc.poll() is not None:
                    if tail.seen(JOIN_MARK):
                        break
                    why = cs_library.crash_line(tmp_log)
                    return False, "crashed during startup" + (f" ({why})" if why else "")
                if tail.seen(DATA_FAIL):
                    return False, DATA_FAIL_REASON           # the game is closed straight away (finally)
                if time.time() - t0 > timeout:
                    return False, f"never joined the world (timeout after {int(timeout)} s)"
                self.step_route(route, proc, tail)
                self.status(f"Loading world... ({int(time.time() - t0)}s)")
                self.sleep(0.5)

            # ---- guarantee 3: the running process has the corrupted jar open, not the clean one ----
            handle = self.confirm_running_jar(proc.pid, name)
            if handle is False:
                return False, "SAFETY: the running game opened the CLEAN jar"
            self.log(f"   verified: running {name}.jar (corrupted, sha256 {h_new[:10]}..., "
                     f"differs from clean {ref['clean'][:10]}...); clean jar not on classpath"
                     + ("; open file handle confirmed" if handle else ""))

            self.remember_load_time(time.time() - t0)
            self.stage("capture")
            wait = float(s["chunk_wait"])
            n_shots = max(0, int(s["screenshots"]))
            if n_shots or s["proof_screenshot"]:
                self.wait_for_terrain(proc)
            if s["proof_screenshot"]:
                try:
                    self.take_proof(proc.pid, shots_dir)
                except Exception as e:  # noqa: BLE001
                    self.log(f"   (proof screenshot failed: {e})")

            crashed, hud_hidden = self._wait_and_shoot(proc, wait, n_shots, shots_dir, "shot", False)
            if crashed:
                return self._crashed_after_join(
                    "crashed while generating chunks", run_id=run_id, name=name, world=world,
                    new_jar=new_jar, h_new=h_new, ref=ref, handle=handle, shots_dir=shots_dir,
                    tmp_log=tmp_log, log=log)

            if s.get("camera_180") and n_shots > 0:
                try:
                    self.turn_around(proc.pid)
                except Exception as e:  # noqa: BLE001
                    self.log(f"   (camera 180 turn failed: {e})")
                else:
                    crashed, hud_hidden = self._wait_and_shoot(
                        proc, wait, n_shots, shots_dir, "shot_180", hud_hidden)
                    if crashed:
                        return self._crashed_after_join(
                            "crashed while generating chunks", run_id=run_id, name=name, world=world,
                            new_jar=new_jar, h_new=h_new, ref=ref, handle=handle, shots_dir=shots_dir,
                            tmp_log=tmp_log, log=log)

            self.stage("save")
            self.status("Closing the game and saving the world...")
            closed = self.close_game(proc, tail, older=route is not None)
            if closed == "hung":
                self.kill(proc)   # release any file locks before we try to archive the world
                return self._crashed_after_join(
                    "hung on exit (world not saved)", run_id=run_id, name=name, world=world,
                    new_jar=new_jar, h_new=h_new, ref=ref, handle=handle, shots_dir=shots_dir,
                    tmp_log=tmp_log, log=log)
            if closed == "saved":
                self.log("   (the game saved the world but didn't end by itself, so it was ended)")
            elif proc.returncode != 0:
                return self._crashed_after_join(
                    f"exited with code {proc.returncode}", run_id=run_id, name=name, world=world,
                    new_jar=new_jar, h_new=h_new, ref=ref, handle=handle, shots_dir=shots_dir,
                    tmp_log=tmp_log, log=log)

            region = self.world_dir(world) / "region"
            if not region.is_dir() or not any(p.stat().st_size > 0 for p in region.glob("*.mca")):
                return False, "no chunks were saved"

            # ---- every picture useless? then it isn't a good run ----
            shots = list(shots_dir.glob("shot*.png"))
            if shots and all(p.name in self.picture_problems for p in shots):
                kinds = sorted(set(self.picture_problems[p.name] for p in shots))
                return self._crashed_after_join(
                    "no usable pictures (" + ", ".join(kinds) + ")", status="no_pictures", run_id=run_id,
                    name=name, world=world, new_jar=new_jar, h_new=h_new, ref=ref, handle=handle,
                    shots_dir=shots_dir, tmp_log=tmp_log, log=log)

            # ---- success: archive it ----
            dest = self._archive_run(run_id=run_id, name=name, world=world, new_jar=new_jar,
                                     h_new=h_new, ref=ref, handle=handle, shots_dir=shots_dir,
                                     tmp_log=tmp_log, log=log, status="success")
            return True, f"saved as {dest.name}"

        except (StopRequested, pyautogui.FailSafeException):
            raise
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            return False, msg if msg.startswith(("RTCV:", "SAFETY:")) else f"script error: {e!r}"
        finally:
            self.kill(proc)
            if log:
                log.close()
            time.sleep(0.3)
            remove_tree(cs_paths.VERSIONS / name)
            self.remove_world(world)
            remove_tree(tmp)
            if new_jar:
                cs_common.force_remove_file(new_jar)

    # ---- the loop ----
    def run_loop(self):
        s = self.s
        cs_paths.ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
        if cs_paths.jar_matches(cs_paths.TARGET_JAR, self.ver) is False:
            target = cs_paths.jar_version(cs_paths.TARGET_JAR)
            self.log(f"ERROR: FileStub's target.jar {'is Minecraft ' + target if target else 'is another version'}"
                     f", but the app is set to {self.ver}, so every attempt would crash at startup. Press "
                     "Reinstall in Setup (it rebuilds target.jar), then load target.jar into FileStub "
                     "again. Nothing was blasted.")
            return
        too_new = cs_library.world_too_new(cs_paths.SAVES / s["template_world"] / "level.dat", self.ver)
        if too_new:
            self.log(f"ERROR: the template world '{s['template_world']}' was made with Minecraft {too_new}, "
                     f"which is newer than {self.ver}: the older game can't open it. In Setup, make a new "
                     f"world with {self.ver} (Make a new world...) and choose it. Nothing was blasted.")
            return
        if not self.quick_play(self.ver):
            self.log(f"Minecraft {self.ver} can't be told which world to open, so the app opens it from the "
                     "title screen (Singleplayer > the world > Play). Leave the game window alone while "
                     "it loads.")
        codeword = self.pick_codeword()
        used_ids = self.used_run_ids()
        self.log(f"Codeword for this run: '{codeword}' -- every attempt below will be named "
                 f"'{codeword}.word.word' so you can tell them apart later.")
        self.status("Starting in 5 seconds. Don't touch the mouse...")
        self.sleep(5)
        wins = tries = fails = rtcv_fails = safety_fails = 0
        cs_win32.keep_awake(True)              # no screen saver or display sleep during the run
        try:
            while (not s["target_successes"] or wins < s["target_successes"]) and \
                  (not s["max_attempts"] or tries < s["max_attempts"]):
                if self.stop.is_set():
                    raise StopRequested()
                self.wait_for_screen()
                tries += 1
                run_id = self.new_run_id(codeword, used_ids)
                used_ids.add(run_id)
                self.log(f"Attempt {tries} ({run_id})...")
                self.q.put(("attempt_start", {"n": tries, "run_id": run_id}))
                self.last_saved = None
                t_start = time.time()
                ok, msg = self.attempt(run_id)
                if ok:
                    wins += 1
                else:
                    fails += 1
                # for the Run page: what happened, how long it took, and the kept folder
                # (a crash after joining can be kept for review although it failed)
                self.q.put(("attempt_done", {"n": tries, "run_id": run_id, "ok": ok,
                                             "reason": "" if ok else msg,
                                             "seconds": round(time.time() - t_start, 1),
                                             "kept": self.last_saved}))
                self.q.put(("stats", (tries, wins, fails)))   # before any early stop below
                if ok:
                    rtcv_fails = safety_fails = 0
                    self.log(f"   SUCCESS - {msg}")
                else:
                    self.log(f"   failed: {msg} -> trying again")
                    with open(cs_paths.ARCHIVE_DIR / "failures.log", "a", encoding="utf-8") as f:
                        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {run_id} {msg}\n")
                    if msg.startswith("RTCV:"):
                        rtcv_fails += 1
                        if rtcv_fails >= MAX_RTCV_FAILS_IN_A_ROW:
                            self.log("The RTCV step failed 3 times in a row. Stopping. Re-calibrate "
                                     "and use 'Test one blast', and check your engine settings.")
                            break
                    elif msg.startswith("SAFETY:"):
                        safety_fails += 1
                        self.log("   ERROR: a corrupted-jar safety check failed. This run was NOT "
                                 "counted.")
                        if safety_fails >= MAX_SAFETY_FAILS_IN_A_ROW:
                            self.log("ERROR: safety checks failed twice in a row. Stopping so you "
                                     "don't collect runs from the wrong jar. Details above.")
                            break
                    else:
                        rtcv_fails = safety_fails = 0
        finally:
            cs_win32.keep_awake(False)
            self.log(f"Finished: {wins} good runs out of {tries} attempts.")

    # ---- manual playback of a saved run, from the Runs page ----
    def play_run(self, run_dir, corrupted):
        """Open a saved run's world. Blocks until the game is closed (or Stop is pressed).

        corrupted: the exact jar that made the run. clean: the same world, corrupted land and
        all, in the normal game of the same version. Either way the game plays a copy, and
        what you do is saved back into the run when the game closes, so the next Play
        carries on; the world as the run first made it is kept once, so it can be put back."""
        try:
            info = json.loads((run_dir / "info.json").read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            self.log(f"Couldn't read info.json for {run_dir.name}: {e}")
            return
        ver = info.get("version", self.ver)
        run_id = info.get("run_id") or info.get("id") or run_dir.name
        world_src = run_dir / "world"
        if not world_src.is_dir():
            self.log(f"{run_dir.name}: no saved world folder to play.")
            return

        name = None
        if corrupted:
            jars = list(run_dir.glob("*.jar"))
            if not jars and not (run_dir / cs_patch.PATCH_NAME).exists():
                self.log(f"{run_dir.name}: neither a corrupted jar nor a patch was kept with this run "
                         "('Keep the corruption' was off) -- can't replay it corrupted.")
                return
            name = jars[0].stem if jars else f"{ver}-c{run_id}"
            if not (cs_paths.VERSIONS / ver / f"{ver}.json").exists():
                self.log(f"Minecraft {ver} (the version this run was made on) isn't installed "
                         "here any more -- can't rebuild its corrupted version to play it.")
                return
        else:
            name = ver
            if not (cs_paths.VERSIONS / ver / f"{ver}.jar").exists():
                self.log(f"Minecraft {ver} isn't installed here -- can't play clean. "
                         "Install it from step 1, or change the version in Settings.")
                return

        world = f"play_{'corrupt' if corrupted else 'clean'}_{run_id}"
        played = cs_paths.SAVES / world
        proc = None
        keep_copy = False           # True if the played world couldn't be saved into the run
        try:
            self.status(f"Setting up {run_dir.name} ({'corrupted' if corrupted else 'clean'})...")
            if corrupted:
                cs_paths.REBUILD_DIR.mkdir(parents=True, exist_ok=True)
                jar = cs_paths.REBUILD_DIR / f"{name}.jar"
                try:
                    self.corrupted_jar_for(run_dir, info, jar)
                    self.make_version(name, jar, base_ver=ver)
                finally:
                    cs_common.force_remove_file(jar)
            remove_tree(self.world_dir(world))   # left over from a play that was ended by force
            remove_tree(played)
            shutil.copytree(world_src, played)
            played = self.place_world(world, ver)       # older versions: alone in their own folder
            route = self.join_route(ver)
            started = time.time()
            console = cs_paths.WORK_DIR / "play_console.log"
            # corrupted: the same guarantee attempts get (refuse the clean jar)
            proc, out = self.launch(name, world, console, ver=ver, corrupted=corrupted)
            out.close()                          # the game has its own handle on the file
            tail = LogTail(console)
            game = (f"the corrupted game that made it ({name})" if corrupted
                    else f"the normal, uncorrupted Minecraft {ver} ({name}.jar)")
            self.log(f"Playing {run_dir.name} in {game}. What you do is saved into the run when you "
                     "close the game (or press Stop).")
            stopped = None
            try:
                while proc.poll() is None:
                    if route and not route.done:
                        self.step_route(route, proc, tail)
                        if time.time() - started > self.load_timeout() + 30:
                            route.done = True
                            self.log("   Couldn't open the world by itself: click Singleplayer, then the "
                                     "world, then Play Selected World.")
                    elif route and self.saved_and_gone(proc, tail):
                        self.kill(proc)          # an older game that saved and closed but didn't end
                        break
                    self.sleep(0.5)
            except StopRequested as e:
                stopped = e
                self.status("Closing the game so it saves the world...")   # before the world is kept
                if self.close_game(proc, tail, older=route is not None, timeout=PLAY_SAVE_TIMEOUT) == "hung":
                    self.log("   The game didn't close in time; keeping what it had saved so far.")
                self.kill(proc)
            keep_copy = not self.keep_played_world(run_dir, played, started)
            if stopped:
                raise stopped
            self.log(f"Finished playing {run_dir.name}.")
        except (StopRequested, pyautogui.FailSafeException):
            raise
        except Exception as e:  # noqa: BLE001
            self.log(f"Couldn't play {run_dir.name}: {e}")
        finally:
            self.kill(proc)
            if corrupted:
                remove_tree(cs_paths.VERSIONS / name)
            if not keep_copy:
                self.remove_world(world)

    def saved_and_gone(self, proc, tail):
        """While playing an older version: its window is gone and the world was saved, but
        the process is still there (some older versions don't end by themselves)."""
        tail.poll()
        return (SERVER_STOP in tail.found and time.time() - tail.grew_at > SAVED_QUIET
                and proc.poll() is None and not find_game_hwnd(proc.pid))

    def keep_played_world(self, run_dir, played, since):
        """After playing a run: save the world into the run if the game changed it.
        Returns False only if there was something to save and it couldn't be saved."""
        if not cs_library.changed_since(played, since):
            self.log("   Nothing in the world changed, so the run was left as it was.")
            return True
        self.status(f"Saving the played world into {run_dir.name}...")
        try:
            first = cs_library.keep_played_world(run_dir, played)
        except Exception as e:  # noqa: BLE001
            self.log(f"   Couldn't save the played world into {run_dir.name}: {e}. Your played copy "
                     f"is still at {played} -- copy it somewhere safe before cleaning up leftovers.")
            return False
        self.log(f"   Saved what you did into {run_dir.name}; the next Play carries on from here."
                 + (" The world as the run first made it is kept too (Runs page: put back the "
                    "original)." if first else ""))
        return True
