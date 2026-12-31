import json
import unittest
from datetime import datetime
from pathlib import Path

import sandbox
import cs_library
import cs_paths


class ScreenshotOrder(unittest.TestCase):
    def test_proof_then_normal_then_turned_around(self):
        names = ["shot_180_2", "shot_10", "proof_debug_screen", "shot_2", "shot_180_10", "shot_1",
                 "shot_180_1", "odd"]
        got = [p.stem for p in sorted((Path(n + ".png") for n in names), key=cs_library.shot_sort_key)]
        self.assertEqual(got, ["proof_debug_screen", "shot_1", "shot_2", "shot_10", "shot_180_1",
                               "shot_180_2", "shot_180_10", "odd"])


class Library(unittest.TestCase):
    def setUp(self):
        sandbox.reset()

    def make_run(self, name, info, shots=(), jar=False):
        d = cs_paths.ARCHIVE_DIR / name
        (d / "screenshots").mkdir(parents=True)
        (d / "info.json").write_text(info if isinstance(info, str) else json.dumps(info), encoding="utf-8")
        for s in shots:
            (d / "screenshots" / s).write_bytes(b"png")
        if jar:
            (d / "1.20-ca.b.c.jar").write_bytes(b"jar")
        return d

    def test_lists_kept_runs_newest_first(self):
        self.make_run("2026-11-12_10-00-00_a.b.c", {"run_id": "a.b.c", "status": "success"})
        self.make_run("2026-11-15_01-56-36_crow.prism.bloom",
                      {"run_id": "crow.prism.bloom", "status": "crashed_after_join", "version": "1.20",
                       "timestamp": "2026-11-15_01-56-36"},
                      shots=["shot_2.png", "proof_debug_screen.png", "shot_10.png"], jar=True)
        self.make_run("_tmp_x.y.z", {"run_id": "x.y.z"})
        self.make_run("broken", "{not json")
        runs = cs_library.list_runs()
        self.assertEqual([r.run_id for r in runs], ["crow.prism.bloom", "a.b.c"])
        new = runs[0]
        self.assertTrue(new.crashed)
        self.assertEqual(new.when, datetime(2026, 11, 15, 1, 56, 36))
        self.assertEqual([p.name for p in new.shots], ["proof_debug_screen.png", "shot_2.png", "shot_10.png"])
        self.assertTrue(new.has_jar)
        self.assertFalse(runs[1].has_jar)
        self.assertFalse(runs[1].crashed)

    def test_verification_badges(self):
        full = {"jar_differs_from_clean": True, "corrupted_jar_on_classpath": True,
                "clean_jar_on_classpath": False, "running_game_has_corrupted_jar_open": True}
        self.make_run("2026-11-15_01-00-00_v.v.v", {"run_id": "v.v.v", "verification": full})
        self.make_run("2026-11-15_02-00-00_h.h.h", {"run_id": "h.h.h", "verification": {
            **full, "running_game_has_corrupted_jar_open": None}})
        self.make_run("2026-11-15_03-00-00_o.o.o", {"run_id": "o.o.o"})
        r = {x.run_id: x for x in cs_library.list_runs()}
        self.assertTrue(r["v.v.v"].verified and r["v.v.v"].double_checked)
        self.assertTrue(r["h.h.h"].verified)
        self.assertFalse(r["h.h.h"].double_checked)
        self.assertFalse(r["o.o.o"].verified)

    def test_no_archive_means_no_runs(self):
        self.assertEqual(cs_library.list_runs(sandbox.ROOT / "nowhere"), [])

    def test_title_star_notes_and_cover(self):
        d = self.make_run("2026-11-15_01-00-00_crow.a.b", {"run_id": "crow.a.b", "notes": "hi"},
                          shots=["proof_debug_screen.png", "shot_1.png"])
        run = cs_library.load_run(d)
        self.assertEqual((run.title, run.starred, run.codeword, run.cover.name), ("crow.a.b", False, "crow", "shot_1.png"))
        info = cs_library.update_info(d, title="Purple sky", starred=True)
        self.assertEqual(info["notes"], "hi")
        run = cs_library.load_run(d)
        self.assertEqual((run.title, run.starred), ("Purple sky", True))
        self.assertFalse((d / "info.json.tmp").exists())


class Facts(unittest.TestCase):
    def setUp(self):
        sandbox.reset()

    def test_crash_line(self):
        log = sandbox.ROOT / "console.log"
        log.write_text("[main/INFO]: Setting user\n[Render thread/ERROR]: oh no\n"
                       "java.lang.ArrayIndexOutOfBoundsException: Index 16 out of bounds for length 16\n"
                       "\tat fbh.a(SourceFile:123)\n\tat fbh.b(SourceFile:9)\n", encoding="utf-8")
        self.assertEqual(cs_library.crash_line(log),
                         "ArrayIndexOutOfBoundsException: Index 16 out of bounds for length 16 (at fbh.a)")
        log.write_text(   # what real crashed runs look like: login noise first, crash report last
            "com.mojang.authlib.exceptions.InvalidCredentialsException: Status: 401\n"
            "\tat com.mojang.authlib.yggdrasil.X.a(SourceFile:1)\n"
            "java.io.IOException: Could not retrieve profile key pair\n"
            "[Server thread/INFO]: Corruptor[local:E:1] logged in with entity id 49 at (0, 88, 9)\n"
            "Caused by: java.lang.NullPointerException: Cannot read field \"h\" because \"$$4\" is null\n"
            "---- Minecraft Crash Report ----\n// Uh... Did I do that?\n\nTime: 15/11/2026\n"
            "Description: Ticking entity\n\n"
            "java.lang.NullPointerException: Cannot read field \"h\" because \"$$4\" is null\n"
            "\tat bfz.a(SourceFile:12)\n", encoding="utf-8")
        self.assertEqual(cs_library.crash_line(log),
                         'Ticking entity: NullPointerException: Cannot read field "h" because "$$4" is null (at bfz.a)')
        log.write_text("com.mojang.authlib.exceptions.InvalidCredentialsException: Status: 401\n"
                       "[Server thread/INFO]: x logged in with entity id 1 at (0, 0, 0)\nthen it froze\n",
                       encoding="utf-8")
        self.assertEqual(cs_library.crash_line(log), "")
        log.write_text("nothing went wrong\n", encoding="utf-8")
        self.assertEqual(cs_library.crash_line(log), "")
        self.assertEqual(cs_library.crash_line(sandbox.ROOT / "missing.log"), "")

    def test_readable_names_and_areas(self):
        mapping = cs_library.parse_mappings([
            "# compiled from: client.txt",
            "net.minecraft.client.renderer.LevelRenderer -> fbh:",
            "    int ticks -> a",
            "net.minecraft.world.level.levelgen.NoiseChunk -> dbx:",
            "net.minecraft.world.level.levelgen.NoiseChunk$Sampler -> dbx$a:",
            "com.mojang.blaze3d.vertex.BufferBuilder -> eie:"])
        self.assertEqual(cs_library.readable("dbx$a.class", mapping), "net.minecraft.world.level.levelgen.NoiseChunk$Sampler")
        self.assertEqual(cs_library.readable("zzz.class", mapping), "zzz")
        self.assertEqual(cs_library.summarize_areas(["fbh.class", "dbx.class", "dbx$a.class", "eie.class", "zzz.class"], mapping),
                         [("Terrain generation", 2), ("Graphics engine", 1), ("Rendering", 1)])

    def test_destinations(self):
        appdata = sandbox.ROOT / "appdata"
        (appdata / ".minecraft").mkdir(parents=True)
        inst = appdata / "PrismLauncher" / "instances" / "Fun pack"
        (inst / "minecraft").mkdir(parents=True)
        (inst / "instance.cfg").write_text("InstanceType=OneSix\nname=Fun Pack\n", encoding="utf-8")
        (inst / "mmc-pack.json").write_text(json.dumps({"components": [
            {"uid": "org.lwjgl3", "version": "3.3.1"}, {"uid": "net.minecraft", "version": "1.21.1"}]}), encoding="utf-8")
        (appdata / "PrismLauncher" / "instances" / "not an instance").mkdir()
        d = cs_library.destinations(appdata)
        self.assertEqual([(x.label, x.version) for x in d], [("Minecraft Launcher", None), ("Prism: Fun Pack", "1.21.1")])
        self.assertEqual(d[1].saves, inst / "minecraft" / "saves")

    def test_send_world_copies_under_a_new_name(self):
        import gzip
        d = cs_paths.ARCHIVE_DIR / "2026-11-15_01-00-00_crow.a.b"
        (d / "world" / "region").mkdir(parents=True)
        nbt = (b"\x0a\x00\x00" + b"\x0a\x00\x04Data" + b"\x08\x00\x09LevelName\x00\x0dTemplateWorld"
               + b"\x03\x00\x07version\x00\x00\x4a\xbd" + b"\x00" + b"\x00")
        (d / "world" / "level.dat").write_bytes(gzip.compress(nbt))
        (d / "info.json").write_text(json.dumps({"run_id": "crow.a.b"}), encoding="utf-8")
        run = cs_library.load_run(d)
        saves = sandbox.ROOT / "saves"
        first = cs_library.send_world(run, saves, "Glitch: crow?")
        second = cs_library.send_world(run, saves, "Glitch: crow?")
        self.assertEqual((first.name, second.name), ("Glitch crow", "Glitch crow (2)"))
        raw = gzip.decompress((first / "level.dat").read_bytes())
        self.assertIn(b"\x08\x00\x09LevelName\x00\x0bGlitch crow\x03\x00\x07version", raw)
        self.assertTrue((first / "region").is_dir())
        self.assertTrue((d / "world" / "level.dat").exists())

    def test_thumbnails_and_difference_from_clean(self):
        from PIL import Image
        d = cs_paths.ARCHIVE_DIR / "2026-11-15_01-00-00_crow.a.b"
        (d / "screenshots").mkdir(parents=True)
        Image.new("RGB", (854, 480), (200, 40, 40)).save(d / "screenshots" / "shot_1.png")
        Image.new("RGB", (854, 480), (10, 10, 10)).save(d / "screenshots" / "proof_debug_screen.png")
        (d / "info.json").write_text(json.dumps({"run_id": "crow.a.b", "version": "1.20"}), encoding="utf-8")
        run = cs_library.load_run(d)
        thumb = cs_library.make_thumb(run.cover, cs_library.thumb_path(run))
        with Image.open(thumb) as im:
            self.assertEqual(im.size, (480, 270))
        self.assertIsNone(cs_library.difference_from_clean(run, {}))
        ref = cs_library.reference_dir("TemplateWorld", "1.20")
        ref.mkdir(parents=True)
        Image.new("RGB", (854, 480), (200, 40, 40)).save(ref / "shot_1.png")
        self.assertAlmostEqual(cs_library.difference_from_clean(run, cs_library.reference_shots("TemplateWorld", "1.20")), 0.0)
        Image.new("RGB", (854, 480), (0, 40, 40)).save(ref / "shot_1.png")
        self.assertAlmostEqual(cs_library.difference_from_clean(run, cs_library.reference_shots("TemplateWorld", "1.20")),
                               200 / 765, places=3)


if __name__ == "__main__":
    unittest.main()
