import os
import subprocess
import sys
import unittest
from pathlib import Path

import sandbox
import cs_paths


class Paths(unittest.TestCase):
    def test_tests_only_touch_the_sandbox(self):
        for p in (cs_paths.WORK_DIR, cs_paths.MC_DIR, cs_paths.SETTINGS_FILE, cs_paths.CAL_FILE,
                  cs_paths.ARCHIVE_DIR):
            self.assertIn(sandbox.ROOT, Path(p).parents)

    def test_normal_use_keeps_the_real_folders(self):
        env = {k: v for k, v in os.environ.items() if k not in ("CS_WORK_DIR", "CS_ARCHIVE_DIR")}
        out = subprocess.run(
            [sys.executable, "-c", "import cs_paths; print(cs_paths.WORK_DIR); print(cs_paths.ARCHIVE_DIR)"],
            cwd=sandbox.PROGRAM_DIR, env=env, capture_output=True, text=True, check=True).stdout.splitlines()
        self.assertEqual(out, [r"C:\mc_corrupt", str(Path.home() / "Documents" / "MC_Corruptor_Archive")])


if __name__ == "__main__":
    unittest.main()
