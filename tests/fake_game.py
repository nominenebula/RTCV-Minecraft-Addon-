"""
Stands in for Minecraft in the tests. The sandbox's fake version file makes the app's real
launch code start

    python fake_game.py -cp <classpath> <mainClass> --version <name> --gameDir <dir> ...
                        --quickPlaySingleplayer <world>

so the app's own command building and corrupted-jar checks run unchanged.

What it does is picked by the CS_FAKE_GAME environment variable:
  good                reach the world; when the window is closed, save one region file
  startup_crash       die before reaching the world
  never_join          never reach the world
  crash_after_join    die a few seconds after reaching the world
  crash_on_join       die the moment it reaches the world
  hang_on_exit        reach the world, then ignore the close request
  exit_code_on_close  like good, but exit with code 3
  no_chunks           like good, but save no chunks
  slow_exit           like good, but take 1.5 s to save after the close request
  quit_soon           reach the world, then quit by itself after 1.5 s (a player closing it)
  linger_after_save   like good, but after saving, the window closes and the process stays
                      (as Minecraft 1.8 sometimes does)
  safe_mode           the data packs fail to load: logs it and sits on the Safe Mode screen
  misclick_once       an older version whose first Singleplayer click lands on Multiplayer
                      (as a real mouse moving over the window can cause); Esc goes back

Without --quickPlaySingleplayer (an older version) it starts on a "title screen" and only
opens a world when clicked through like the real one: Singleplayer, the world, Play Selected
World, at Minecraft's own positions for a 1280 x 720 window. The test sends the clicks by
writing "x y" lines to <gameDir>/fake_clicks.txt and reads what is on screen from
<gameDir>/fake_screen.txt (loading, title, list, world).
"""
import contextlib
import os
import sys
import time
from pathlib import Path

MAX_LIFE_S = 120            # never outlive a broken test run
CRASH_AFTER_JOIN_MS = 2500  # long enough for the app to notice the join first

behaviour = os.environ.get("CS_FAKE_GAME", "good")
args = sys.argv[1:]


def arg(flag):
    try:
        return args[args.index(flag) + 1]
    except (ValueError, IndexError):
        return None


def say(line):
    print(line, flush=True)


classpath = arg("-cp") or ""
game_dir = Path(arg("--gameDir") or ".")
world = arg("--quickPlaySingleplayer")
version = arg("--version") or "?"

# The real game keeps its jar open; the app's "running jar" check looks for that.
jar = open(classpath.split(os.pathsep)[-1], "rb")

say(f"[main/INFO]: Setting user: {arg('--username')}")
say(f"[main/INFO]: Fake Minecraft {version} starting ({behaviour})")
# Java options such as -Xmx2048M reach Python as -X options; show them like a JVM would.
say(f"[main/INFO]: JVM options: {' '.join(sorted(sys._xoptions))}")
time.sleep(0.3)
if behaviour == "startup_crash":
    say("java.lang.VerifyError: Bad type on operand stack in fbh.a()V")
    sys.exit(1)

import tkinter as tk  # noqa: E402

root = tk.Tk()
root.title(f"Minecraft* {version} - Singleplayer")
root.attributes("-toolwindow", True)     # no taskbar button
root.geometry("160x90+-32000+-32000")    # off-screen, so tests never cover the desktop
root.update()
exit_code = 0


def save_chunks():
    region = game_dir / "saves" / world / "region"
    region.mkdir(parents=True, exist_ok=True)
    (region / "r.0.0.mca").write_bytes(b"\1" * 8192)


def on_close():
    if behaviour == "hang_on_exit":
        return
    root.after(1500 if behaviour == "slow_exit" else 0, finish)


def finish():
    global exit_code
    if behaviour != "no_chunks" and world:
        save_chunks()
    say("[Server thread/INFO]: Stopping server")
    say("[Render thread/INFO]: Stopping!")
    exit_code = 3 if behaviour == "exit_code_on_close" else 0
    root.destroy()


def crash():
    say("java.lang.ArrayIndexOutOfBoundsException: Index 16 out of bounds for length 16")
    os._exit(255)


def join():
    if world and (game_dir / "saves" / world).is_dir():
        (game_dir / "saves" / world / "session.lock").write_bytes(b"\xe2\x98\x83")   # as the real game does
    say(f"[Server thread/INFO]: Starting integrated minecraft server version {version}")
    say("[Server thread/INFO]: Corruptor[local:E:1a2b3c4d] logged in with entity id 1 "
        "at (0.5, 70.0, 0.5)")
    show("world")
    if behaviour == "crash_on_join":
        crash()
    if behaviour == "crash_after_join":
        root.after(CRASH_AFTER_JOIN_MS, crash)
    if behaviour == "quit_soon":
        root.after(1500, finish)


# ---- the title screen of an older version (no --quickPlaySingleplayer) ----
SCALE, SW, SH = 3, 427, 240           # Minecraft's GUI for a 1280 x 720 window
screen = {"now": "loading", "selected": False}
clicks_file = game_dir / "fake_clicks.txt"


def show(name):
    screen["now"] = name
    (game_dir / "fake_screen.txt").write_text(name, encoding="utf-8")


def on_click(x, y):
    gx, gy = x / SCALE, y / SCALE
    if screen["now"] == "title" and abs(gx - SW / 2) <= 100 and SH // 4 + 48 <= gy <= SH // 4 + 68:
        if behaviour == "misclick_once" and not screen.get("misclicked"):
            screen["misclicked"] = True
            show("multiplayer")
        else:
            show("list")
    elif screen["now"] == "list" and abs(gx - SW / 2) <= 110 and 36 <= gy <= 84:
        screen["selected"] = True
    elif screen["now"] == "list" and screen["selected"] and SW / 2 - 154 <= gx <= SW / 2 - 4 \
            and SH - 52 <= gy <= SH - 32:
        worlds = sorted(d.name for d in (game_dir / "saves").iterdir() if d.is_dir())
        if len(worlds) != 1:
            say(f"[fake] the world list holds {len(worlds)} worlds: {worlds}")
            return
        global world
        world = worlds[0]
        join()
    else:
        say(f"[fake] a click at {x}, {y} on the {screen['now']} screen hit nothing")


def read_clicks():
    try:
        lines = clicks_file.read_text(encoding="utf-8").splitlines()
        clicks_file.unlink()
    except OSError:
        lines = []
    for line in lines:
        if line == "key esc":
            if screen["now"] in ("list", "multiplayer"):
                screen["selected"] = False
                show("title")
            continue
        if line.startswith("key "):
            continue
        x, y = (int(v) for v in line.split())
        on_click(x, y)
    if screen["now"] != "world":
        root.after(100, read_clicks)


root.protocol("WM_DELETE_WINDOW", on_close)
root.after(MAX_LIFE_S * 1000, lambda: os._exit(9))
if behaviour == "never_join":
    say("[Render thread/INFO]: Loading terrain...")
elif behaviour == "safe_mode":
    say("[Render thread/WARN]: Failed to load datapacks, can't proceed with server load")
    say("java.lang.IllegalStateException: Unbound values in registry ResourceKey[minecraft:root / "
        "minecraft:worldgen/configured_carver]: [minecraft:cave]")
elif world:
    join()
else:
    show("loading")
    with contextlib.suppress(OSError):
        clicks_file.unlink()
    root.after(600, lambda: show("title"))
    root.after(100, read_clicks)
root.mainloop()
jar.close()
if behaviour == "linger_after_save":
    time.sleep(MAX_LIFE_S)
sys.exit(exit_code)
