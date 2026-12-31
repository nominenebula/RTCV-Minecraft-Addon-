"""Versions before 1.20 (no Quick Play): their own game folder holding only the world being
opened, clicking through the title screen, the version checks that work without
version.json, and a game that saves but doesn't end. Real engine code, fake game."""
import gzip
import json
import struct
import unittest
from unittest import mock

import sandbox
import cs_capture
import cs_engine
import cs_common
import cs_library
import cs_paths
import cs_title
from minecraft_launcher_lib.command import get_minecraft_command
from PIL import Image

OLD = sandbox.OLD_VERSION


def nbt_level_dat(version_name=None):
    """A tiny level.dat; with a Version compound if version_name is given."""
    def tag(kind, name, payload):
        n = name.encode()
        return bytes([kind]) + struct.pack(">H", len(n)) + n + payload
    data = tag(8, "LevelName", struct.pack(">H", 4) + b"Test")
    if version_name:
        v = version_name.encode()
        data += tag(10, "Version", tag(3, "Id", struct.pack(">i", 3465))
                    + tag(8, "Name", struct.pack(">H", len(v)) + v) + b"\0")
    return gzip.compress(tag(10, "", tag(10, "Data", data + b"\0") + b"\0"))


SCREENS = {"loading": (255, 255, 255), "title": (110, 160, 230), "list": (34, 24, 17),
           "multiplayer": (34, 24, 17), "world": (60, 140, 60)}       # Multiplayer has the dirt band too


def screen_picture(_hwnd):
    """What the fake older game shows (it writes its screen's name to a file)."""
    try:
        now = (cs_paths.OLDER_DIR / OLD / "fake_screen.txt").read_text(encoding="utf-8")
    except OSError:
        now = "loading"
    img = Image.new("RGB", (1280, 720), SCREENS[now])
    if now in ("title", "world"):                      # something to see, not one flat colour
        for i in range(0, 1280, 160):
            img.paste((200, 200, 200) if now == "title" else (90, 60, 30), (i, 300, i + 80, 420))
    return img


def click_to_fake(_hwnd, x, y):
    with open(cs_paths.OLDER_DIR / OLD / "fake_clicks.txt", "a", encoding="utf-8") as f:
        f.write(f"{x} {y}\n")


def key_to_fake(_hwnd, key):
    with open(cs_paths.OLDER_DIR / OLD / "fake_clicks.txt", "a", encoding="utf-8") as f:
        f.write(f"key {key}\n")


class Layout(unittest.TestCase):
    def test_gui_scale_like_minecraft(self):
        self.assertEqual(cs_title.gui_scale(1280, 720), 3)
        self.assertEqual(cs_title.gui_scale(1920, 1080), 4)
        self.assertEqual(cs_title.gui_scale(854, 480), 2)
        self.assertEqual(cs_title.gui_scale(1280, 720, setting=2), 2)
        self.assertEqual(cs_title.gui_scale(1280, 720, unicode_font=True), 2)
        self.assertEqual(cs_title.gui_scale(640, 400), 1)

    def test_click_positions_for_1280x720(self):
        at = cs_title.layout(1280, 720, 3)          # 427 x 240 GUI units
        self.assertEqual(at["singleplayer"], (640, 354))
        self.assertEqual(at["first_world"], (640, 180))
        self.assertEqual(at["play"], (403, 594))

    def test_world_list_is_recognised_by_its_dirt_band(self):
        self.assertTrue(cs_title.on_world_list(Image.new("RGB", (1280, 720), (34, 24, 17)), 3))
        title = Image.new("RGB", (1280, 720), (110, 160, 230))
        self.assertFalse(cs_title.on_world_list(title, 3))


class OlderVersions(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        sandbox.add_old_version()
        self.e = sandbox.make_engine(mc_version=OLD)
        for target, name, fake in ((cs_capture, "window_image", screen_picture),
                                   (cs_title, "send_click", click_to_fake), (cs_capture, "post_key", key_to_fake)):
            p = mock.patch.object(target, name, fake)
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        sandbox.kill_fake_games()

    def kept(self):
        return sorted(d for d in cs_paths.ARCHIVE_DIR.iterdir() if d.is_dir())

    def logs(self):
        return [v for k, v in sandbox.drain(self.e.q) if k == "log"]

    def test_options_and_game_folder(self):
        old = self.e.options("w", OLD)
        self.assertNotIn("quickPlaySingleplayer", old)
        self.assertEqual(old["gameDirectory"], str(cs_paths.OLDER_DIR / OLD))
        self.assertEqual(old["nativesDirectory"], str(cs_paths.VERSIONS / OLD / "natives"))
        new = self.e.options("w", sandbox.VERSION)
        self.assertEqual((new["quickPlaySingleplayer"], new["gameDirectory"]), ("w", str(cs_paths.MC_DIR)))
        self.assertFalse(self.e.quick_play(OLD))
        self.assertTrue(self.e.quick_play(sandbox.VERSION))

    def test_old_style_version_file_builds_a_safe_command(self):
        name = "1.7.10"
        d = cs_paths.VERSIONS / name
        d.mkdir(parents=True)
        (d / f"{name}.json").write_text(json.dumps({
            "id": name, "type": "release", "mainClass": "net.minecraft.client.main.Main", "assets": "1.7.10",
            "assetIndex": {"id": "1.7.10"}, "libraries": [],
            "minecraftArguments": "--username ${auth_player_name} --version ${version_name} --gameDir "
                                  "${game_directory} --accessToken ${auth_access_token}"}), encoding="utf-8")
        self.e.s["mc_version"] = name
        corrupted = f"{name}-cm.a.b"
        self.e.make_version(corrupted, sandbox.clean_jar())
        cmd = get_minecraft_command(corrupted, str(cs_paths.MC_DIR), self.e.options("w", name))
        joined = " ".join(cmd)
        self.assertIn(f"-Djava.library.path={cs_paths.VERSIONS / name / 'natives'}", joined)
        self.assertEqual(cmd[cmd.index("--gameDir") + 1], str(cs_paths.OLDER_DIR / name))
        self.assertNotIn("--quickPlaySingleplayer", cmd)
        self.assertNotIn("--demo", cmd)
        self.assertEqual(cmd[cmd.index("--width") + 1], "1280")
        self.e.verify_command(cmd, corrupted)

    def test_attempt_clicks_through_the_title_screen(self):
        # a world left by a game that was ended by force, and one of the player's own
        saves = cs_paths.OLDER_DIR / OLD / "saves"
        (saves / "corrupt_x.y.z").mkdir(parents=True)
        (saves / "Mine" / "region").mkdir(parents=True)
        with sandbox.fake_game("good"):
            ok, msg = self.e.attempt("m.o.1")
        logs = self.logs()
        self.assertTrue(ok, f"{msg}\n" + "\n".join(logs))
        run = self.kept()[-1]
        self.assertTrue((run / "world" / "region" / "r.0.0.mca").is_file())
        self.assertEqual(json.loads((run / "info.json").read_text(encoding="utf-8"))["version"], OLD)
        self.assertIn("   on the world list: opening the world", logs)
        misses = [line for line in (run / "console.log").read_text(encoding="utf-8").splitlines()
                  if line.startswith("[fake]") and "on the loading screen" not in line]
        self.assertEqual(misses, [])          # on the title and the list, every click hit its button
        self.assertEqual(sorted(p.name for p in saves.iterdir()), [])
        self.assertTrue((cs_paths.SAVES / "Mine").is_dir())     # the player's world, given back
        self.assertEqual([p.name for p in cs_common.find_temp_items()], ["corrupt_x.y.z"])

    def test_a_click_that_lands_on_multiplayer_is_recovered(self):
        with sandbox.fake_game("misclick_once"):
            ok, msg = self.e.attempt("m.o.5")
        logs = self.logs()
        self.assertTrue(ok, f"{msg}\n" + "\n".join(logs))
        self.assertIn("   the world didn't open: back to the title screen (Esc) to try again", logs)

    def test_a_game_that_saves_but_does_not_end_counts_as_closed(self):
        with sandbox.fake_game("linger_after_save"):
            ok, msg = self.e.attempt("m.o.2")
        logs = self.logs()
        self.assertTrue(ok, f"{msg}\n" + "\n".join(logs))
        self.assertTrue(any("didn't end by itself" in line for line in logs))
        self.assertEqual(sandbox.fake_games(), [])
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_play_an_old_run_clicks_in_and_saves_it(self):
        with sandbox.fake_game("good"):
            ok, msg = self.e.attempt("m.o.3")
        self.assertTrue(ok, msg)
        run = self.kept()[-1]
        with sandbox.fake_game("quit_soon"):
            self.e.play_run(run, corrupted=True)
        self.assertTrue((run / "world_original").is_dir(), "\n".join(self.logs()))
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_jar_version_without_version_json(self):
        self.assertTrue(cs_paths.jar_matches(cs_paths.TARGET_JAR, OLD))
        other = sandbox.ROOT / "other.jar"
        sandbox.make_clean_jar(other, seed=99)
        self.assertFalse(cs_paths.jar_matches(other, OLD))
        self.assertIsNone(cs_paths.jar_matches(other, "1.99"))      # not installed: can't tell

    def test_a_blast_of_another_version_is_refused(self):
        self.e.blast = lambda: self._other_jar()
        ok, msg = self.e.attempt("m.o.4")
        self.assertFalse(ok)
        self.assertTrue(msg.startswith("SAFETY:") and "isn't Minecraft 1.12.2" in msg, msg)

    def _other_jar(self):
        jar = cs_paths.FILESTUB_DIR / "target.jar_corrupted_other.jar"
        sandbox.make_clean_jar(jar, seed=99)
        return jar

    def test_each_version_learns_its_own_load_time(self):
        for t in (30, 31, 32):
            self.e.remember_load_time(t)                     # 1.12.2 loads slowly here
        self.assertEqual(self.e.load_timeout(), 93)
        self.e.s["mc_version"] = sandbox.VERSION
        self.assertEqual(self.e.load_timeout(), cs_engine.LOAD_TIMEOUT)   # 1.20 hasn't any yet

    def test_attempts_wait_while_the_screen_saver_is_on(self):
        answers = iter([True, True, False])
        with mock.patch.object(self.e, "screen_hidden", lambda: next(answers, False)), \
                mock.patch.object(self.e, "sleep"):
            self.e.wait_for_screen()
        logs = self.logs()
        self.assertTrue(logs[0].startswith("Windows' screen saver or lock screen is on"))
        self.assertEqual(logs[-1], "The screen is back: carrying on.")

    def test_a_template_made_by_a_newer_version_is_refused(self):
        (cs_paths.SAVES / "TemplateWorld" / "level.dat").write_bytes(nbt_level_dat("1.20.1"))
        self.assertEqual(cs_library.world_version(cs_paths.SAVES / "TemplateWorld" / "level.dat"), "1.20.1")
        with mock.patch.object(self.e, "blast") as blast:
            self.e.run_loop()
        blast.assert_not_called()
        self.assertTrue(any("newer than 1.12.2" in line for line in self.logs()))
        self.assertIsNone(cs_library.world_too_new(cs_paths.SAVES / "TemplateWorld" / "level.dat", "1.21"))


if __name__ == "__main__":
    unittest.main()
