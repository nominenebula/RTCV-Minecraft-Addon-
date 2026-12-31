"""Patches: a corrupted jar kept as only its changed files, rebuilt with every file identical."""
import json
import unittest
import zipfile

import sandbox
import cs_patch
import cs_paths
import fake_rtcv


def entries(jar):
    with zipfile.ZipFile(jar) as z:
        return [(i.filename, z.read(i)) for i in z.infolist()]


class Patches(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        self.clean = sandbox.clean_jar()
        self.blast = fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, classes=7, seed=3)
        self.patch = sandbox.ROOT / cs_patch.PATCH_NAME

    def test_keeps_only_changed_files_and_rebuilds_them_exactly(self):
        m = cs_patch.make_patch(self.clean, self.blast, self.patch)
        self.assertEqual(len(m["stored"]), 7)
        self.assertEqual(sorted(m["stored"]), sorted(cs_patch.changed_files(self.clean, self.blast)))
        self.assertEqual(sorted(m["removed"]), ["META-INF/MOJANGCS.RSA", "META-INF/MOJANGCS.SF"])
        with zipfile.ZipFile(self.patch) as z:
            self.assertEqual(sorted(n for n in z.namelist() if n.startswith("files/")),
                             sorted("files/" + n for n in m["stored"]))
        out = sandbox.ROOT / "rebuilt.jar"
        cs_patch.rebuild(self.clean, self.patch, out)
        self.assertEqual(entries(out), entries(self.blast))

    def test_verify_checks_before_handing_over(self):
        cs_patch.make_patch(self.clean, self.blast, self.patch, verify=True)
        self.assertTrue(self.patch.exists())
        self.assertFalse(list(sandbox.ROOT.glob("*.tmp")) + list(sandbox.ROOT.glob("*.check.jar")))

    def test_wrong_clean_jar_is_refused(self):
        cs_patch.make_patch(self.clean, self.blast, self.patch)
        other = sandbox.ROOT / "other.jar"
        with zipfile.ZipFile(self.clean) as zc, zipfile.ZipFile(other, "w") as zo:
            for i in zc.infolist():
                data = zc.read(i)
                zo.writestr(i, data[::-1] if i.filename.endswith(".class") else data)
        with self.assertRaises(cs_patch.PatchError):
            cs_patch.rebuild(other, self.patch, sandbox.ROOT / "out.jar")
        self.assertFalse((sandbox.ROOT / "out.jar").exists())
        missing = sandbox.ROOT / "missing.jar"
        with zipfile.ZipFile(self.clean) as zc, zipfile.ZipFile(missing, "w") as zo:
            for i in zc.infolist()[:-3]:
                zo.writestr(i, zc.read(i))
        with self.assertRaises(cs_patch.PatchError):
            cs_patch.rebuild(missing, self.patch, sandbox.ROOT / "out.jar")

    def test_damaged_patch_is_refused(self):
        self.patch.write_bytes(b"not a zip")
        with self.assertRaises(cs_patch.PatchError):
            cs_patch.rebuild(self.clean, self.patch, sandbox.ROOT / "out.jar")
        with zipfile.ZipFile(self.patch, "w") as z:
            z.writestr("patch.json", json.dumps({"format": 99}))
        with self.assertRaises(cs_patch.PatchError):
            cs_patch.read_manifest(self.patch)

    def test_patch_is_small(self):
        cs_patch.make_patch(self.clean, self.blast, self.patch)
        self.assertLess(self.patch.stat().st_size, self.blast.stat().st_size / 3)


if __name__ == "__main__":
    unittest.main()
