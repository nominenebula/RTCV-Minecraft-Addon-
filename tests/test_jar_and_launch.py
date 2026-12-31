"""The jar handling and the corrupted-jar launch checks, run on the real launcher library."""
import json
import os
import unittest
import zipfile

import sandbox
import cs_engine
import cs_paths
import fake_rtcv
from minecraft_launcher_lib.command import get_minecraft_command

NAME = "1.20-cmagic.tree.chaos"


class JarTools(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.e = sandbox.make_engine()

    def test_unsigned_copy_drops_only_signature_files(self):
        out = sandbox.ROOT / "unsigned.jar"
        removed = cs_engine.make_unsigned_copy(sandbox.clean_jar(), out)
        self.assertEqual(sorted(removed), ["META-INF/MOJANGCS.RSA", "META-INF/MOJANGCS.SF"])
        with zipfile.ZipFile(sandbox.clean_jar()) as a, zipfile.ZipFile(out) as b:
            self.assertEqual(set(b.namelist()), set(a.namelist()) - set(removed))
            for n in b.namelist():
                self.assertEqual(a.read(n), b.read(n), n)

    def test_sha256(self):
        p = sandbox.ROOT / "abc.bin"
        p.write_bytes(b"abc")
        self.assertEqual(cs_engine.sha256(p),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_make_version_points_the_launcher_at_the_copy(self):
        jar = fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, seed=1)
        self.e.make_version(NAME, jar)
        meta = json.loads((cs_paths.VERSIONS / NAME / f"{NAME}.json").read_text(encoding="utf-8"))
        self.assertEqual((meta["id"], meta["jar"]), (NAME, NAME))
        self.assertNotIn("inheritsFrom", meta)
        self.assertEqual(cs_engine.sha256(cs_paths.VERSIONS / NAME / f"{NAME}.jar"), cs_engine.sha256(jar))

    def test_make_world_strips_the_template_copy_only(self):
        self.e.make_world("corrupt_x")
        w = cs_paths.SAVES / "corrupt_x"
        self.assertTrue((w / "level.dat").exists())
        for item in cs_engine.STRIP_FROM_TEMPLATE:
            self.assertFalse((w / item).exists(), item)
        self.assertTrue((cs_paths.SAVES / "TemplateWorld" / "region" / "r.0.0.mca").exists())


class LogReading(unittest.TestCase):
    MARK = cs_engine.JOIN_MARK

    def setUp(self):
        sandbox.reset()
        self.path = sandbox.ROOT / "console.log"
        self.tail = cs_engine.LogTail(self.path)

    def test_missing_file_is_not_an_error(self):
        self.assertFalse(self.tail.seen(self.MARK))

    def test_marker_split_across_two_writes(self):
        self.path.write_text("noise\n[Server thread/INFO]: Corruptor logged in wi", encoding="utf-8")
        self.assertFalse(self.tail.seen(self.MARK))
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("th entity id 1 at (0, 70, 0)\n")
        self.assertTrue(self.tail.seen(self.MARK))

    def test_only_new_text_is_read(self):
        self.path.write_bytes(b"x" * 3_000_000)
        self.assertFalse(self.tail.seen(self.MARK))
        self.assertEqual(self.tail.pos, 3_000_000)
        with open(self.path, "ab") as f:
            f.write(self.MARK.encode())
        self.assertTrue(self.tail.seen(self.MARK))


class LaunchChecks(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.e = sandbox.make_engine()
        self.e.make_version(NAME, fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, seed=1))

    def cmd(self, version=NAME):
        return get_minecraft_command(version, str(cs_paths.MC_DIR), self.e.options("corrupt_x"))

    def refused(self, cmd, why):
        with self.assertRaises(RuntimeError) as ctx:
            self.e.verify_command(cmd, NAME)
        self.assertTrue(str(ctx.exception).startswith("SAFETY: " + why), str(ctx.exception))

    def test_real_command_passes(self):
        good = self.e.verify_command(self.cmd(), NAME)
        self.assertEqual(good, cs_paths.norm_path(cs_paths.VERSIONS / NAME / f"{NAME}.jar"))

    def test_game_memory_is_capped(self):
        self.assertIn("-Xmx2048M", self.cmd())
        self.e.s["game_ram_mb"] = 3072
        cmd = self.cmd()
        self.assertIn("-Xmx3072M", cmd)
        self.e.verify_command(cmd, NAME)

    def test_clean_version_command_is_refused(self):
        self.refused(self.cmd(sandbox.VERSION), "the corrupted jar is not on the game's classpath")

    def test_clean_jar_alongside_is_refused(self):
        cmd = self.cmd()
        cmd[cmd.index("-cp") + 1] += os.pathsep + str(self.e.clean_jar())
        self.refused(cmd, "the CLEAN jar is on the game's classpath")

    def test_other_version_jar_is_refused(self):
        cmd = self.cmd()
        other = cs_paths.VERSIONS / "1.20-cother" / "1.20-cother.jar"
        cmd[cmd.index("-cp") + 1] = str(other) + os.pathsep + cmd[cmd.index("-cp") + 1]
        self.refused(cmd, "an unexpected version jar is on the classpath")

    def test_wrong_version_name_is_refused(self):
        cmd = self.cmd()
        cmd[cmd.index("--version") + 1] = sandbox.VERSION
        self.refused(cmd, "the game was told to run version")

    def test_missing_classpath_is_refused(self):
        cmd = self.cmd()
        i = cmd.index("-cp")
        del cmd[i:i + 2]
        self.refused(cmd, "the launch command has no classpath")


if __name__ == "__main__":
    unittest.main()
