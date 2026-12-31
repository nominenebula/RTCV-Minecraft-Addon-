"""
The archive of kept runs: what's there, what each run contains, and the facts the gallery
works out about them (thumbnails, crash lines, readable names of the changed files, how
different a run looks from the clean game). No window code, so both windows can use it
and everything here is safe to call from a background thread.
"""
import gzip
import json
import os
import re
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cs_common
import cs_patch
import cs_paths
import cs_pictures

STAMP = "%Y-%m-%d_%H-%M-%S"
ORIGINAL_WORLD = "world_original"   # the world as the run made it, kept once it has been played


# ============================ screenshots ============================
def shot_sort_key(p):
    """Proof shot first, then the normal set in order, then the turned-around (camera
    180) set in order -- plain name sorting would put shot_10 before shot_2."""
    name = Path(p).stem
    if name.startswith("proof"):
        return (0, 0)
    m = re.match(r"shot_180_(\d+)$", name)
    if m:
        return (2, int(m.group(1)))
    m = re.match(r"shot_(\d+)$", name)
    if m:
        return (1, int(m.group(1)))
    return (3, name)


def shot_label(p):
    name = Path(p).name
    if name.startswith("proof"):
        return "proof (F3 debug screen)"
    if name.startswith("shot_180"):
        return "turned around 180°"
    return "screenshot"


# ============================ runs ============================
@dataclass
class Run:
    path: Path
    info: dict
    shots: list = field(default_factory=list)
    has_jar: bool = False

    @property
    def name(self):
        return self.path.name

    @property
    def run_id(self):
        return self.info.get("run_id") or self.info.get("id") or self.name

    @property
    def title(self):
        return self.info.get("title") or self.run_id

    @property
    def starred(self):
        return bool(self.info.get("starred"))

    @property
    def codeword(self):
        return self.info.get("codeword") or self.run_id.split(".")[0]

    @property
    def status(self):
        return self.info.get("status", "success")

    @property
    def crashed(self):
        return self.status == "crashed_after_join"

    @property
    def review(self):
        """Kept to look at, but not a good run (crashed after joining, or no usable pictures)."""
        return self.status != "success"

    @property
    def version(self):
        return self.info.get("version", "?")

    @property
    def template_world(self):
        return self.info.get("template_world")

    @property
    def notes(self):
        return self.info.get("notes") or ""

    @property
    def patch_path(self):
        return self.path / cs_patch.PATCH_NAME

    @property
    def has_patch(self):
        return self.patch_path.exists()

    @property
    def playable_corrupted(self):
        return self.has_jar or self.has_patch

    @property
    def jar_path(self):
        return next(iter(self.path.glob("*.jar")), None)

    @property
    def played(self):
        """The world has been played (corrupted) since the run made it; the original is kept."""
        return (self.path / ORIGINAL_WORLD).is_dir()

    @property
    def last_played(self):
        try:
            return datetime.strptime(str(self.info.get("last_played")), STAMP)
        except (TypeError, ValueError):
            return None

    @property
    def changed(self):
        """Names of the files the blast changed, if the run recorded them."""
        c = self.info.get("corruption") or {}
        return c.get("changed")

    @property
    def cover(self):
        """The picture that stands for the run: the first one of the world itself."""
        return next((p for p in self.shots if not p.name.startswith("proof")),
                    self.shots[0] if self.shots else None)

    @property
    def when(self):
        for text in (self.info.get("timestamp"), self.name[:19]):
            try:
                return datetime.strptime(str(text), STAMP)
            except (TypeError, ValueError):
                continue
        return None

    @property
    def verified(self):
        v = self.info.get("verification") or {}
        return bool(v.get("corrupted_jar_on_classpath") and v.get("jar_differs_from_clean")
                    and not v.get("clean_jar_on_classpath", True))

    @property
    def double_checked(self):
        return self.verified and bool((self.info.get("verification") or {})
                                      .get("running_game_has_corrupted_jar_open"))


def load_run(folder):
    folder = Path(folder)
    try:
        info = json.loads((folder / "info.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(info, dict):
        return None
    shot_dir = folder / "screenshots"
    shots = sorted(shot_dir.glob("*.png"), key=shot_sort_key) if shot_dir.is_dir() else []
    return Run(folder, info, shots, any(folder.glob("*.jar")))


def list_runs(archive=None):
    """Every kept run, newest first."""
    archive = Path(archive or cs_paths.ARCHIVE_DIR)
    if not archive.is_dir():
        return []
    runs = []
    for d in archive.iterdir():
        if d.is_dir() and not d.name.startswith("_"):
            run = load_run(d)
            if run:
                runs.append(run)
    runs.sort(key=lambda r: r.name, reverse=True)
    return runs


def write_info(folder, info):
    """Replace a run's info.json in one step (a crash can't leave half a file)."""
    path = Path(folder) / "info.json"
    tmp = path.with_name("info.json.tmp")
    tmp.write_text(json.dumps(info, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def update_info(folder, **changes):
    path = Path(folder) / "info.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    info.update(changes)
    write_info(folder, info)
    return info


def runs_size(runs):
    return sum(f.stat().st_size for r in runs for f in r.path.rglob("*") if f.is_file())


# ============================ played worlds ============================
def keep_played_world(run_path, played):
    """Make a world that was just played the run's world, so the next Play carries on from it.
    The world as the run first made it is kept once (world_original), so it can be put back.
    Returns True if this was the first time (the original was set aside just now)."""
    run_path = Path(run_path)
    world, original = run_path / "world", run_path / ORIGINAL_WORLD
    incoming, outgoing = run_path / "world.saving", run_path / "world.old"
    for d in (incoming, outgoing):                 # left over from a save that was cut short
        if not cs_common.force_rmtree(d):
            raise OSError(f"couldn't remove the leftover {d}")
    shutil.copytree(played, incoming, ignore=shutil.ignore_patterns("session.lock"))
    first = not original.is_dir()
    if world.is_dir():
        os.replace(world, original if first else outgoing)
    os.replace(incoming, world)
    cs_common.force_rmtree(outgoing)
    update_info(run_path, last_played=datetime.now().strftime(STAMP))
    return first


def restore_original_world(run_path):
    """Put back the world as the run first made it (what was done in it since is lost)."""
    run_path = Path(run_path)
    world, original, outgoing = run_path / "world", run_path / ORIGINAL_WORLD, run_path / "world.old"
    if not original.is_dir():
        raise FileNotFoundError("this run's world hasn't been played, so there's nothing to put back")
    if not cs_common.force_rmtree(outgoing):
        raise OSError(f"couldn't remove the leftover {outgoing}")
    if world.is_dir():
        os.replace(world, outgoing)
    os.replace(original, world)
    cs_common.force_rmtree(outgoing)
    update_info(run_path, last_played=None)


def changed_since(world, since):
    """Did the game write anything into this world after `since` (a time.time() value taken
    after the world was copied; copies keep their files' old times)? session.lock doesn't
    count: the game writes it the moment it opens a world."""
    for root, _dirs, files in os.walk(world):
        for f in files:
            if f == "session.lock":
                continue
            try:
                if os.path.getmtime(os.path.join(root, f)) >= since:
                    return True
            except OSError:
                continue
    return False


# ============================ worked-out facts ============================
def load_cache():
    try:
        data = json.loads(cs_paths.LIBRARY_CACHE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(cache):
    cs_paths.WORK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = cs_paths.LIBRARY_CACHE.with_name(cs_paths.LIBRARY_CACHE.name + ".tmp")
    tmp.write_text(json.dumps(cache), encoding="utf-8")
    os.replace(tmp, cs_paths.LIBRARY_CACHE)


def changed_files(run):
    """What the blast changed: as recorded, else read from the patch, else worked out
    by comparing the kept jar with the clean one (a fraction of a second)."""
    if run.changed is not None:
        return run.changed
    if run.has_patch:
        return cs_patch.read_manifest(run.patch_path)["stored"]
    jar, clean = run.jar_path, cs_paths.clean_jar(run.version)
    if jar and clean.exists():
        return cs_patch.changed_files(clean, jar)
    return None


EXCEPTION = re.compile(r"((?:java|javax|net|com|org|io|it)\.[\w.$]*(?:Exception|Error))(?::[ \t]*([^\r\n]*))?")
# start-up noise every offline game prints; never the reason a run crashed
HARMLESS = re.compile(r"InvalidCredentials|MinecraftClientHttp|profile key pair|authlib|UserApiService|"
                      r"AuthenticationException")
JOIN = "logged in with entity id"


def _first_exception(text):
    for m in EXCEPTION.finditer(text):
        if not HARMLESS.search(m.group(0)):
            return m
    return None


def crash_line(log_path, limit=20 << 20):
    """Why a run crashed, from its console log, e.g. 'Ticking entity: NullPointerException:
    Cannot read field "h" (at abc.d)'. Uses Minecraft's crash report when there is one,
    otherwise the first real exception after the player joined. "" if nothing was printed."""
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read(limit)
    except OSError:
        return ""
    desc = ""
    report = text.find("---- Minecraft Crash Report ----")
    if report >= 0:
        text = text[report:]
        d = re.search(r"^Description: *(.+)$", text, re.M)
        desc = d.group(1).strip() if d else ""
    elif JOIN in text:
        text = text[text.index(JOIN):]
    m = _first_exception(text)
    if not m:
        return desc
    line = m.group(1).rsplit(".", 1)[-1] + (f": {m.group(2).strip()}" if m.group(2) else "")
    at = re.search(r"\bat ([\w.$/<>]+)\(", text[m.end():m.end() + 2000])
    return ((desc + ": ") if desc else "") + line[:300] + (f" (at {at.group(1)})" if at else "")


EXIT_CODES = {1: "Java stopped with an error", 3221225477: "Java itself crashed (memory access violation)",
              3221226356: "Java itself crashed (memory corruption)", 3221225725: "Java itself crashed (stack overflow)",
              3489660927: "Java itself crashed"}
_failures = {"mtime": None, "reasons": {}}


def failure_reason(run):
    """The reason the engine gave when the run failed: kept in info.json since Stage 3,
    otherwise looked up in the archive's failures.log."""
    if run.info.get("failure"):
        return run.info["failure"]
    log = run.path.parent / "failures.log"
    try:
        mtime = log.stat().st_mtime_ns
    except OSError:
        return ""
    if _failures["mtime"] != mtime:
        reasons = {}
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split(" ", 3)
            if len(parts) == 4:
                reasons[parts[2]] = parts[3]
        _failures.update(mtime=mtime, reasons=reasons)
    return _failures["reasons"].get(run.run_id, "")


def what_happened(run):
    """One line on why a crashed-after-joining run ended: the crash itself when the game
    printed one, otherwise what can be told from how it ended."""
    reason = failure_reason(run)
    if run.status == "no_pictures":
        kinds = reason[reason.find("(") + 1:reason.rfind(")")] if "(" in reason else ""
        return "Every picture came out unusable" + (f" ({kinds})" if kinds else "") + "."
    line = crash_line(run.path / "console.log")
    if line:
        return line
    m = re.match(r"exited with code (\d+)", reason)
    if m:
        code = int(m.group(1))
        return EXIT_CODES.get(code, f"Java stopped with code {code}") + "; nothing was printed."
    if reason.startswith("hung on exit"):
        return "The game froze while closing, so the world wasn't saved at the end."
    try:
        tail = (run.path / "console.log").read_text(encoding="utf-8", errors="replace")[-20000:]
    except OSError:
        tail = ""
    if "All dimensions are saved" in tail or "Stopping server" in tail:
        return "The game closed itself after reaching the world, without printing an error."
    return "The game stopped without printing an error (most likely Java itself crashed)."


def make_thumb(src, dest, size=(480, 270)):
    from PIL import Image
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail(size)
        tmp = dest.with_name(dest.name + ".tmp")
        im.save(tmp, "JPEG", quality=85)
    os.replace(tmp, dest)
    return dest


def thumb_path(run, cover=None):
    cover = cover or run.cover
    return cs_paths.THUMB_DIR / f"{run.name}__{cover.stem if cover else 'none'}.jpg"


def best_shot(run):
    """The most detailed picture of the world, to stand for the run. Black frames and the
    pause menu (the game pauses when it loses focus) have the least detail, so they lose."""
    from PIL import Image, ImageStat
    best, score = run.cover, -1.0
    for p in run.shots:
        if p.name.startswith("proof"):
            continue
        try:
            with Image.open(p) as im:
                small = im.convert("RGB").resize((96, 54))
            s = ImageStat.Stat(small.convert("L")).stddev[0]
            if cs_pictures.problem(small):
                s -= 1000          # a usable picture always wins
        except OSError:
            continue
        if s > score:
            best, score = p, s
    return best


def picture_difference(a, b):
    """How different two pictures look, from 0 (same) to 1, at a glance (64 x 36)."""
    from PIL import Image, ImageChops, ImageStat
    with Image.open(a) as x, Image.open(b) as y:
        x = x.convert("RGB").resize((64, 36))
        y = y.convert("RGB").resize((64, 36))
        return sum(ImageStat.Stat(ImageChops.difference(x, y)).mean) / (3 * 255)


# ============================ clean reference pictures ============================
def reference_dir(template_world, version):
    safe = re.sub(r'[<>:"/\\|?*]', "_", template_world or "world")
    return cs_paths.REFERENCE_DIR / f"{safe}__{version}"


def reference_shots(template_world, version):
    """{file name: path} of the clean pictures for this world and version, if taken."""
    d = reference_dir(template_world, version)
    return {p.name: p for p in d.glob("*.png")} if d.is_dir() else {}


def difference_from_clean(run, reference):
    pairs = [(p, reference[p.name]) for p in run.shots
             if not p.name.startswith("proof") and p.name in reference]
    if not pairs:
        return None
    return sum(picture_difference(a, b) for a, b in pairs) / len(pairs)


# ============================ readable class names ============================
def mappings_file(version):
    return cs_paths.MAPPINGS_DIR / f"{version}.json"


def mappings_download(version):
    """(url, sha1, size) of Mojang's name list for this version, from its version file."""
    try:
        meta = json.loads((cs_paths.VERSIONS / version / f"{version}.json").read_text(encoding="utf-8"))
        d = meta["downloads"]["client_mappings"]
        return d["url"], d.get("sha1"), d.get("size")
    except (OSError, ValueError, KeyError, TypeError):
        return None


def parse_mappings(lines):
    """Mojang's name list -> {scrambled class name: readable class name}."""
    out = {}
    for line in lines:
        if line[:1] in ("#", " ", "\t", "") or " -> " not in line:
            continue
        readable, scrambled = line.rstrip().rstrip(":").split(" -> ", 1)
        out[scrambled] = readable
    return out


def load_mappings(version):
    try:
        return json.loads(mappings_file(version).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def readable(entry, mapping):
    """'fbh.class' -> 'net.minecraft.client.renderer.LevelRenderer' (when known)."""
    stem = entry[:-6] if entry.endswith(".class") else entry
    if mapping and stem in mapping:
        return mapping[stem]
    return stem.replace("/", ".")


AREAS = [
    ("net.minecraft.client.renderer", "Rendering"), ("net.minecraft.client.gui", "Menus and HUD"),
    ("net.minecraft.client.model", "Mob models"), ("net.minecraft.client.particle", "Particles"),
    ("net.minecraft.client.sounds", "Sound"), ("net.minecraft.client.multiplayer", "Client world"),
    ("net.minecraft.client.player", "Player"), ("net.minecraft.client", "Client"),
    ("net.minecraft.world.level.levelgen", "Terrain generation"), ("net.minecraft.world.level.chunk", "Chunks"),
    ("net.minecraft.world.level.biome", "Biomes"), ("net.minecraft.world.level.block", "Blocks"),
    ("net.minecraft.world.level.lighting", "Lighting"), ("net.minecraft.world.level.material", "Fluids"),
    ("net.minecraft.world.level", "The world"), ("net.minecraft.world.entity.ai", "Mob AI"),
    ("net.minecraft.world.entity", "Entities and mobs"), ("net.minecraft.world.item", "Items"),
    ("net.minecraft.world.inventory", "Inventories"), ("net.minecraft.world.phys", "Physics and collision"),
    ("net.minecraft.world", "Gameplay"), ("net.minecraft.network", "Networking"),
    ("net.minecraft.server", "Game server"), ("net.minecraft.util", "Utilities"),
    ("net.minecraft.nbt", "Saved data"), ("net.minecraft.core", "Core"), ("net.minecraft.data", "Data"),
    ("net.minecraft.commands", "Commands"), ("net.minecraft.sounds", "Sound"),
    ("com.mojang.blaze3d", "Graphics engine"), ("com.mojang", "Mojang libraries"),
]


def area(readable_name):
    for prefix, label in AREAS:
        if readable_name == prefix or readable_name.startswith(prefix + "."):
            return label
    return None


def summarize_areas(entries, mapping):
    """[(area, count)] most first, for the names that could be placed."""
    counts = {}
    for e in entries:
        a = area(readable(e, mapping))
        if a:
            counts[a] = counts.get(a, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


# ============================ sending a world to a game ============================
@dataclass
class Destination:
    label: str
    saves: Path
    version: str = None


def destinations(appdata=None):
    """Where a world can be sent: the official launcher's .minecraft and each Prism instance."""
    appdata = Path(appdata or os.environ.get("APPDATA", ""))
    out = []
    if (appdata / ".minecraft").is_dir():
        out.append(Destination("Minecraft Launcher", appdata / ".minecraft" / "saves"))
    instances = appdata / "PrismLauncher" / "instances"
    if instances.is_dir():
        for inst in sorted(instances.iterdir(), key=lambda p: p.name.lower()):
            game = next((inst / d for d in (".minecraft", "minecraft") if (inst / d).is_dir()), None)
            if not inst.is_dir() or game is None:
                continue
            name, version = inst.name, None
            try:
                for line in (inst / "instance.cfg").read_text(encoding="utf-8", errors="replace").splitlines():
                    if line.startswith("name="):
                        name = line[5:].strip() or name
            except OSError:
                pass
            try:
                pack = json.loads((inst / "mmc-pack.json").read_text(encoding="utf-8"))
                version = next((c.get("version") for c in pack.get("components", [])
                                if c.get("uid") == "net.minecraft"), None)
            except (OSError, ValueError, AttributeError):
                pass
            out.append(Destination(f"Prism: {name}", game / "saves", version))
    return out


def world_version(level_dat):
    """The Minecraft version that last saved a world (level.dat's Version.Name), or None
    (worlds from before 1.9 don't record it)."""
    try:
        raw = gzip.decompress(Path(level_dat).read_bytes())
    except (OSError, EOFError, gzip.BadGzipFile):
        return None
    i = raw.find(b"\x0a\x00\x07Version")
    j = raw.find(b"\x08\x00\x04Name", i, i + 400) if i >= 0 else -1
    if j < 0:
        return None
    start = j + 7
    n = int.from_bytes(raw[start:start + 2], "big")
    return raw[start + 2:start + 2 + n].decode("utf-8", "replace") or None


def world_too_new(level_dat, version):
    """The world's version if it was saved by a newer Minecraft than `version` (an older
    game can't open it), else None."""
    made = world_version(level_dat)
    a, b = cs_paths.version_key(made), cs_paths.version_key(version)
    return made if a and b and a > b else None


def rename_level(level_dat, new_name):
    """Change the name the world list shows (LevelName in level.dat). Every run starts
    from the same template world, so otherwise they would all be called the same."""
    raw = gzip.decompress(Path(level_dat).read_bytes())
    key = b"\x08\x00\x09LevelName"
    i = raw.find(key)
    if i < 0 or raw.find(key, i + 1) >= 0:
        return False
    start = i + len(key)
    old_len = int.from_bytes(raw[start:start + 2], "big")
    value = new_name.encode("utf-8")[:32000]
    raw = raw[:start] + len(value).to_bytes(2, "big") + value + raw[start + 2 + old_len:]
    Path(level_dat).write_bytes(gzip.compress(raw))
    return True


def send_world(run, saves, world_name):
    """Copy a run's world into a game's saves folder under a new, unused name."""
    saves = Path(saves)
    saves.mkdir(parents=True, exist_ok=True)
    base = re.sub(r'[<>:"/\\|?*]', "", world_name).strip().rstrip(".") or run.run_id
    target, n = saves / base, 2
    while target.exists():
        target, n = saves / f"{base} ({n})", n + 1
    shutil.copytree(run.path / "world", target)
    try:
        rename_level(target / "level.dat", target.name)
    except (OSError, EOFError, gzip.BadGzipFile):
        pass                    # the copy is still fine; it just keeps the template's name
    return target
