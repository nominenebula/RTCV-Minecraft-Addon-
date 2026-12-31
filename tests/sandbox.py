"""
Test sandbox for Corruption Studio.

Importing this module (always first, before any cs_* module) points the app's two folders
at tests/_sandbox/ instead of C:\\mc_corrupt and Documents\\MC_Corruptor_Archive, and
refuses to go on if they still point anywhere real. Tests call reset() for a fresh fake
install; the sandbox is deleted when the test run ends (set CS_KEEP_SANDBOX=1 to keep it).

Run every test, from the Corruption_Studio folder:
    py -m unittest discover -s tests -v
Run one file:
    py -m unittest discover -s tests -p test_attempt.py -v
"""
import atexit
import contextlib
import json
import os
import queue
import random
import sys
import zipfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
PROGRAM_DIR = TESTS_DIR.parent
ROOT = TESTS_DIR / "_sandbox"
FAKE_GAME = TESTS_DIR / "fake_game.py"
VERSION = "1.20"
CLASS_NAMES = [f"{a}{b}.class" for a in "abcdefgh" for b in "abcde"]
# Workers started by the tests use this engine (see cs_worker.load_engine_class).
ENGINE_SPEC = f"{TESTS_DIR / 'sandbox.py'}:SandboxEngine"
# Fast, hands-off settings: no screenshots, so nothing presses keys or takes focus.
TEST_SETTINGS = {"mc_version": VERSION, "chunk_wait": 1, "screenshots": 0,
                 "proof_screenshot": False, "hide_hud": False, "camera_180": False}
# Only the test process that created the sandbox deletes it (workers import this too).
OWNER_PID = os.environ.setdefault("CS_SANDBOX_OWNER", str(os.getpid()))

if "cs_paths" in sys.modules:
    raise RuntimeError("import sandbox before any cs_* module, or the tests would use the real folders")
os.environ["CS_WORK_DIR"] = str(ROOT / "mc_corrupt")
os.environ["CS_ARCHIVE_DIR"] = str(ROOT / "archive")
sys.path.insert(0, str(PROGRAM_DIR))

import cs_paths  # noqa: E402

for _p in (cs_paths.WORK_DIR, cs_paths.ARCHIVE_DIR):
    if ROOT not in Path(_p).resolve().parents:
        raise RuntimeError(f"sandbox guard: {_p} is not inside {ROOT}")

import psutil  # noqa: E402

import cs_common  # noqa: E402
import cs_engine  # noqa: E402
import fake_rtcv  # noqa: E402


# ---------------------------------------------------------------- fake install
OLD_VERSION = "1.12.2"     # a version without Quick Play (opened from its title screen)


def version_json(version_id, quick_play=True):
    """A minimal version file. The real one starts the JVM; this one's "JVM arguments"
    begin with fake_game.py, so the "java" (Python, see SandboxEngine.options) runs it.
    Without quick_play it is like a version before 1.20."""
    game = ["--username", "${auth_player_name}", "--version", "${version_name}",
            "--gameDir", "${game_directory}", "--accessToken", "${auth_access_token}"]
    if quick_play:
        game.append({"rules": [{"action": "allow", "features": {"is_quick_play_singleplayer": True}}],
                     "value": ["--quickPlaySingleplayer", "${quickPlaySingleplayer}"]})
    return {
        "id": version_id, "type": "release", "mainClass": "net.minecraft.client.main.Main",
        "assets": "5", "assetIndex": {"id": "5"}, "libraries": [],
        "arguments": {"jvm": [str(FAKE_GAME), "-cp", "${classpath}"], "game": game},
    }


def add_old_version(version=OLD_VERSION):
    """Install a fake version without Quick Play. Its jar has the same files as the 1.20
    one, so target.jar (made from that) counts as this version too."""
    v = cs_paths.VERSIONS / version
    v.mkdir(parents=True, exist_ok=True)
    (v / f"{version}.json").write_text(json.dumps(version_json(version, quick_play=False)), encoding="utf-8")
    make_clean_jar(v / f"{version}.jar")
    return version


def make_clean_jar(path, seed=1234):
    rng = random.Random(seed)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\n")
        z.writestr("META-INF/MOJANGCS.SF", "Signature-Version: 1.0\r\n")
        z.writestr("META-INF/MOJANGCS.RSA", bytes(rng.randrange(256) for _ in range(64)))
        for name in CLASS_NAMES:
            body = bytes(rng.randrange(256) for _ in range(rng.randrange(200, 2000)))
            z.writestr(name, b"\xca\xfe\xba\xbe" + body)
        z.writestr("assets/minecraft/lang/en_us.json", '{"menu.singleplayer": "Singleplayer"}')


def clean_jar():
    return cs_paths.VERSIONS / VERSION / f"{VERSION}.jar"


def wipe():
    assert ROOT.name == "_sandbox" and ROOT.parent == TESTS_DIR
    kill_fake_games()
    if not cs_common.force_rmtree(ROOT):
        raise RuntimeError(f"could not empty {ROOT} (a file is still in use?)")


def reset():
    """Empty sandbox holding a fake game install, target.jar and a template world."""
    wipe()
    v = cs_paths.VERSIONS / VERSION
    v.mkdir(parents=True)
    (v / f"{VERSION}.json").write_text(json.dumps(version_json(VERSION)), encoding="utf-8")
    make_clean_jar(clean_jar())
    cs_paths.FILESTUB_DIR.mkdir(parents=True)
    cs_engine.make_unsigned_copy(clean_jar(), cs_paths.TARGET_JAR)
    t = cs_paths.SAVES / "TemplateWorld"
    for sub in ("region", "playerdata", "DIM-1"):
        (t / sub).mkdir(parents=True)
    (t / "level.dat").write_bytes(b"fake level.dat")
    (t / "region" / "r.0.0.mca").write_bytes(b"\0" * 8192)
    (t / "playerdata" / "player.dat").write_bytes(b"player")
    (t / "session.lock").write_bytes(b"lock")
    cs_paths.ARCHIVE_DIR.mkdir(parents=True)


# ---------------------------------------------------------------- engine + fake game
class SandboxEngine(cs_engine.Engine):
    """The real engine, except the RTC click (fake_rtcv) and the program that plays "java"."""
    blast_options = {}

    def options(self, world=None, ver=None):
        o = super().options(world, ver)
        o["executablePath"] = sys.executable
        return o

    def blast(self):
        return fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, **self.blast_options)

    @staticmethod
    def screen_hidden():            # the fake game needs no screen; tests mustn't wait for one
        return False


def make_engine(**settings):
    e = SandboxEngine(queue.Queue())
    e.s.update(TEST_SETTINGS)
    e.s.update(settings)
    return e


@contextlib.contextmanager
def fake_game(behaviour):
    old = os.environ.get("CS_FAKE_GAME")
    os.environ["CS_FAKE_GAME"] = behaviour
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("CS_FAKE_GAME", None)
        else:
            os.environ["CS_FAKE_GAME"] = old


def fake_games():
    """Fake game processes still running."""
    me = str(FAKE_GAME).lower()
    found = []
    for p in psutil.process_iter(["cmdline"]):
        try:
            if me in " ".join(p.info["cmdline"] or []).lower():
                found.append(p)
        except (psutil.Error, TypeError):
            continue
    return found


def kill_fake_games():
    for p in fake_games():
        with contextlib.suppress(psutil.Error):
            p.kill()


def drain(q):
    out = []
    while not q.empty():
        out.append(q.get_nowait())
    return out


@atexit.register
def _cleanup():
    if str(os.getpid()) == OWNER_PID and not os.environ.get("CS_KEEP_SANDBOX"):
        with contextlib.suppress(Exception):
            wipe()
