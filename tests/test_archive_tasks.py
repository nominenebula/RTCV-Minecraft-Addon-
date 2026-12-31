"""The engine's archive tasks with real engine code: keeping runs as patches, Play corrupted
from a patch, shrinking old runs, saving a jar, and clean reference pictures."""
import json
import os
import shutil
import threading
import time
import unittest
from unittest import mock

import sandbox
import cs_capture
import cs_common
import cs_engine
import cs_library
import cs_patch
import cs_paths
import fake_rtcv
from PIL import Image


def kept_runs():
    return sorted(d for d in cs_paths.ARCHIVE_DIR.iterdir() if d.is_dir())


def info(run):
    return json.loads((run / "info.json").read_text(encoding="utf-8"))


class ArchiveTasks(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.e = sandbox.make_engine()

    def tearDown(self):
        sandbox.kill_fake_games()

    def good_run(self, seed=1):
        with sandbox.fake_game("good"):
            ok, msg = self.e.attempt(f"m.a.{seed}")
        self.assertTrue(ok, msg)
        return kept_runs()[-1]

    def old_style_run(self, name, version=sandbox.VERSION, seed=5):
        """A run as v1 kept it: the whole corrupted jar, no patch."""
        d = cs_paths.ARCHIVE_DIR / name
        (d / "world").mkdir(parents=True)
        (d / "world" / "level.dat").write_bytes(b"x")
        jar = fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, seed=seed)
        shutil.move(str(jar), d / f"{version}-c{name[20:]}.jar")
        (d / "info.json").write_text(json.dumps({"run_id": name[20:], "version": version}), encoding="utf-8")
        return d

    def test_new_runs_keep_a_patch_not_the_jar(self):
        run = self.good_run()
        self.assertTrue((run / cs_patch.PATCH_NAME).exists())
        self.assertEqual(list(run.glob("*.jar")), [])
        c = info(run)["corruption"]
        self.assertEqual((c["storage"], c["changed_files"]), ("patch", 5))
        self.assertEqual(info(run)["template_world"], "TemplateWorld")
        cs_patch.rebuild(sandbox.clean_jar(), run / cs_patch.PATCH_NAME, sandbox.ROOT / "check.jar")

    def test_play_corrupted_rebuilds_the_exact_jar_and_cleans_up(self):
        run = self.good_run()
        digest = cs_patch.read_manifest(run / cs_patch.PATCH_NAME)["content_digest"]
        seen = {}
        real = cs_engine.Engine.make_version

        def spy(engine, name, jar, base_ver=None):
            real(engine, name, jar, base_ver)
            seen["digest"] = cs_patch.content_digest(cs_paths.VERSIONS / name / f"{name}.jar")

        with mock.patch.object(cs_engine.Engine, "make_version", spy), sandbox.fake_game("quit_soon"):
            self.e.play_run(run, corrupted=True)
        self.assertEqual(seen.get("digest"), digest)
        self.assertEqual(cs_common.find_temp_items(), [])
        self.assertEqual(sandbox.fake_games(), [])

    def region_file(self, run):
        return run / "world" / "region" / "r.0.0.mca"

    def test_play_corrupted_saves_the_world_into_the_run(self):
        run = self.good_run()
        made = self.region_file(run).read_bytes()
        os.utime(self.region_file(run), (1, 1))          # "made long ago"
        with sandbox.fake_game("quit_soon"):             # plays, saves, quits by itself
            self.e.play_run(run, corrupted=True)
        self.assertGreater(self.region_file(run).stat().st_mtime, 1, "the played world wasn't kept")
        self.assertEqual((run / "world_original" / "region" / "r.0.0.mca").read_bytes(), made)
        self.assertEqual(os.path.getmtime(run / "world_original" / "region" / "r.0.0.mca"), 1)
        self.assertFalse((run / "world" / "session.lock").exists())
        self.assertTrue(cs_library.load_run(run).played)
        self.assertIsNotNone(cs_library.load_run(run).last_played)
        # a second play replaces the world again but keeps the very first original
        os.utime(self.region_file(run), (2, 2))
        with sandbox.fake_game("quit_soon"):
            self.e.play_run(run, corrupted=True)
        self.assertGreater(self.region_file(run).stat().st_mtime, 2)
        self.assertEqual(os.path.getmtime(run / "world_original" / "region" / "r.0.0.mca"), 1)
        self.assertEqual(sorted(p.name for p in run.iterdir() if p.name.startswith("world")),
                         ["world", "world_original"])
        self.assertEqual(cs_common.find_temp_items(), [])
        # and the original can be put back
        cs_library.restore_original_world(run)
        self.assertEqual(os.path.getmtime(self.region_file(run)), 1)
        self.assertFalse(cs_library.load_run(run).played)

    def test_play_corrupted_that_crashes_at_startup_leaves_the_run_alone(self):
        run = self.good_run()
        with sandbox.fake_game("startup_crash"):
            self.e.play_run(run, corrupted=True)
        self.assertFalse((run / "world_original").exists())
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_stop_while_playing_corrupted_lets_the_game_save_first(self):
        run = self.good_run()
        os.utime(self.region_file(run), (1, 1))

        def press_stop_once_playing():
            end = time.time() + 30
            while time.time() < end and not sandbox.fake_games():
                time.sleep(0.1)
            time.sleep(1.5)                               # its window is up by then
            self.e.stop.set()

        threading.Thread(target=press_stop_once_playing, daemon=True).start()
        with sandbox.fake_game("slow_exit"):              # takes 1.5 s to save after the close request
            with self.assertRaises(cs_engine.StopRequested):
                self.e.play_run(run, corrupted=True)
        self.assertGreater(self.region_file(run).stat().st_mtime, 1, "the game's save wasn't kept")
        self.assertTrue((run / "world_original").is_dir())
        self.assertEqual(sandbox.fake_games(), [])
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_play_clean_plays_the_corrupted_world_in_the_clean_jar_and_saves_it(self):
        run = self.good_run()
        made = self.region_file(run).read_bytes()
        os.utime(self.region_file(run), (1, 1))
        seen = {}
        real_popen = cs_engine.subprocess.Popen

        def spy(cmd, *a, **kw):                           # what the game is started with, on what
            w = cs_paths.SAVES / f"play_clean_{cs_library.load_run(run).run_id}"
            seen["corrupted land"] = (w / "region" / "r.0.0.mca").read_bytes() == made
            cp = cmd[cmd.index("-cp") + 1].split(os.pathsep)
            seen["clean jar"] = cs_paths.norm_path(sandbox.clean_jar()) in map(cs_paths.norm_path, cp)
            return real_popen(cmd, *a, **kw)

        with mock.patch.object(cs_engine.subprocess, "Popen", spy), sandbox.fake_game("quit_soon"):
            self.e.play_run(run, corrupted=False)
        self.assertEqual(seen, {"corrupted land": True, "clean jar": True})
        self.assertGreater(self.region_file(run).stat().st_mtime, 1, "the played world wasn't kept")
        self.assertTrue((run / "world_original").is_dir())
        self.assertEqual(cs_common.find_temp_items(), [])

    def test_shrink_replaces_jars_after_checking_them(self):
        a = self.old_style_run("2026-11-12_10-00-00_m.b.c", seed=5)
        b = self.old_style_run("2026-11-12_11-00-00_m.d.e", version="1.99", seed=6)   # not installed
        jar_a = next(a.glob("*.jar"))
        digest = cs_patch.content_digest(jar_a)
        self.e.shrink_runs()
        self.assertFalse(jar_a.exists())
        self.assertEqual(info(a)["corruption"]["shrunk_from"], jar_a.name)
        cs_patch.rebuild(sandbox.clean_jar(), a / cs_patch.PATCH_NAME, sandbox.ROOT / "a.jar")
        self.assertEqual(cs_patch.content_digest(sandbox.ROOT / "a.jar"), digest)
        self.assertTrue(list(b.glob("*.jar")), "a run that can't be checked must keep its jar")
        self.assertFalse((b / cs_patch.PATCH_NAME).exists())

    def test_save_jar_from_a_patch(self):
        run = self.good_run()
        dest = sandbox.ROOT / "exported.jar"
        self.e.export_jar(str(run), str(dest))
        self.assertEqual(cs_patch.content_digest(dest),
                         cs_patch.read_manifest(run / cs_patch.PATCH_NAME)["content_digest"])

    def test_clean_reference_pictures(self):
        self.e.s.update(screenshots=2, chunk_wait=2)

        shots = iter(range(100))

        def picture(_hwnd):          # what Windows copies from the game window
            img = Image.new("RGB", (64, 36), (40, 120, 200))
            img.paste((200, 60, next(shots) * 20 % 255), (0, 0, 32, 18))
            return img

        with mock.patch.object(cs_capture, "window_image", picture), sandbox.fake_game("good"):
            self.e.capture_reference()
        ref = cs_library.reference_shots("TemplateWorld", sandbox.VERSION)
        self.assertEqual(sorted(ref), ["shot_1.png", "shot_2.png"])
        meta = json.loads((cs_library.reference_dir("TemplateWorld", sandbox.VERSION) / "reference.json")
                          .read_text(encoding="utf-8"))
        self.assertEqual(meta["screenshots"], 2)
        self.assertEqual(cs_common.find_temp_items(), [])
        self.assertEqual(sandbox.fake_games(), [])


if __name__ == "__main__":
    unittest.main()
