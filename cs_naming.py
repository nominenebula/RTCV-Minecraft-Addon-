"""
Three-part run names, e.g. "magic.tree.chaos": word 1 is the codeword (fixed for
one Start-to-Stop loop), words 2 and 3 are random per attempt and unique against
whatever is already in the archive. See cs_engine.Engine.pick_codeword()/new_run_id(),
which just delegate to the functions here.
"""
import json
import random
import re

# word 1 is the codeword, words 2 and 3 are random per attempt
NAME_WORDS = (
    "magic", "tree", "chaos", "ember", "frost", "storm", "shadow", "glitch", "void", "echo",
    "ash", "bloom", "cinder", "coral", "crag", "crystal", "dawn", "dune", "dusk", "fable",
    "fang", "fern", "flare", "flint", "fog", "forge", "fossil", "gale", "glacier", "glow",
    "grove", "haze", "hollow", "husk", "ivy", "jade", "kelp", "lantern", "lichen", "loam",
    "marsh", "maze", "mesa", "meteor", "mirage", "moss", "myth", "nectar", "nova", "oasis",
    "obsidian", "onyx", "opal", "orbit", "pebble", "petal", "pine", "prairie", "prism",
    "quartz", "quill", "rift", "ripple", "rune", "sage", "sand", "shale", "shimmer", "shore",
    "silt", "skiff", "slate", "smoke", "spark", "spire", "sprout", "spruce", "steam", "stone",
    "swamp", "tempest", "thorn", "thunder", "tide", "timber", "totem", "tundra", "tusk",
    "umbra", "vale", "vapor", "veil", "vine", "wander", "warp", "wick", "willow", "wisp",
    "wren", "zephyr", "amber", "basalt", "birch", "brook", "canyon", "cascade", "cave",
    "cedar", "cliff", "cloud", "comet", "creek", "crow", "delta", "drift", "ridge",
)


def sanitize_codeword(raw):
    w = re.sub(r"[^a-z0-9]+", "", (raw or "").strip().lower())
    return w or random.choice(NAME_WORDS)


def used_run_ids(archive_dir):
    """Every run_id already sitting in the archive, so new random names never
    collide with a run that's already there."""
    used = set()
    if not archive_dir.is_dir():
        return used
    for d in archive_dir.iterdir():
        if not d.is_dir() or d.name.startswith("_"):
            continue
        try:
            info = json.loads((d / "info.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        rid = info.get("run_id")
        if rid:
            used.add(rid)
    return used


def new_run_id(codeword, used):
    """codeword + two random, distinct words that together aren't already in `used`."""
    w2 = w3 = None
    for _ in range(200):
        w2, w3 = random.choice(NAME_WORDS), random.choice(NAME_WORDS)
        if w2 == w3:
            continue
        rid = f"{codeword}.{w2}.{w3}"
        if rid not in used:
            return rid
    # only reachable if you've already archived most of len(NAME_WORDS)**2 runs
    return f"{codeword}.{w2}.{w3}-{random.randrange(16 ** 4):04x}"
