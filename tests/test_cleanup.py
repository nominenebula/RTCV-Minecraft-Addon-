"""Safe deleting and leftover detection (shared by the app, Emergency Stop and Uninstall)."""
import unittest
from pathlib import Path

import sandbox
import cs_common
import cs_paths


class SafeDelete(unittest.TestCase):
    def test_refuses_protected_and_outside_folders(self):
        allowed = [cs_paths.WORK_DIR, cs_paths.ARCHIVE_DIR]
        home = Path.home()
        for p in (home, home / "Desktop", home / "Documents", home / "Downloads", Path("C:/"),
                  sandbox.ROOT, sandbox.PROGRAM_DIR):
            with self.assertRaises(ValueError, msg=str(p)):
                cs_common.assert_deletable(p, allowed)
        cs_common.assert_deletable(cs_paths.MC_DIR / "anything", allowed)

    def test_delete_paths_skips_anything_outside(self):
        sandbox.reset()
        outside = sandbox.ROOT / "outside.txt"
        outside.write_text("keep", encoding="utf-8")
        inside = cs_paths.WORK_DIR / "junk.txt"
        inside.write_bytes(b"x" * 10)
        freed = cs_common.delete_paths([outside, inside])
        self.assertTrue(outside.exists())
        self.assertFalse(inside.exists())
        self.assertEqual(freed, 10)


class Leftovers(unittest.TestCase):
    def test_finds_exactly_the_leftovers(self):
        sandbox.reset()
        V, S, A, F, M = (cs_paths.VERSIONS, cs_paths.SAVES, cs_paths.ARCHIVE_DIR,
                         cs_paths.FILESTUB_DIR, cs_paths.MC_DIR)
        leftovers = [F / "0a1b2c_corrupted.jar", V / "1.20-cmagic.tree.chaos",
                     V / "1.20.1-camber.ash.stone", V / "1.20-ctest00", V / "1.20-c1a2b3c4",
                     V / "1.20-cmagic.tree.chaos-0f3a", S / "corrupt_magic.tree.chaos",
                     S / "play_corrupt_magic.tree.chaos", S / "play_clean_magic.tree.chaos",
                     A / "_tmp_magic.tree.chaos", M / "crash-reports" / "crash-2026.txt",
                     M / "hs_err_pid42.log"]
        keep = [V / "1.20.1", S / "My World", S / "corrupt", A / "2026-11-15_01-56-36_crow.prism.bloom",
                A / "failures.log"]
        for p in leftovers + keep:
            if p.suffix in (".jar", ".txt", ".log"):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"x")
            else:
                p.mkdir(parents=True)
        self.assertEqual(set(cs_common.find_temp_items()), set(leftovers))


if __name__ == "__main__":
    unittest.main()
