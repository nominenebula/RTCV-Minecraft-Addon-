import json
import unittest

import sandbox
import cs_paths
import cs_settings


class Settings(unittest.TestCase):
    def setUp(self):
        sandbox.reset()

    def test_defaults_when_there_is_no_file(self):
        s = cs_settings.load_settings()
        self.assertEqual(s, cs_settings.DEFAULTS)
        self.assertIsNot(s["appearance"], cs_settings.DEFAULTS["appearance"])

    def test_saved_values_merge_over_defaults(self):
        cs_paths.SETTINGS_FILE.write_text(json.dumps({
            "mc_version": "1.20", "appearance": {"theme": "Sunset"},
            "hotkeys": {"stop": "Ctrl+Alt+Shift+Q"}}), encoding="utf-8")
        s = cs_settings.load_settings()
        d = cs_settings.DEFAULTS
        self.assertEqual(s["mc_version"], "1.20")
        self.assertEqual(s["appearance"]["theme"], "Sunset")
        self.assertEqual(s["appearance"]["font_size"], d["appearance"]["font_size"])
        self.assertEqual(s["hotkeys"]["stop"], "Ctrl+Alt+Shift+Q")
        self.assertEqual(s["hotkeys"]["start"], d["hotkeys"]["start"])

    def test_broken_file_gives_defaults(self):
        cs_paths.SETTINGS_FILE.write_text("{not json", encoding="utf-8")
        self.assertEqual(cs_settings.load_settings(), cs_settings.DEFAULTS)

    def test_bad_values_are_corrected(self):
        cs_paths.SETTINGS_FILE.write_text(json.dumps({
            "chunk_wait": "abc", "screenshots": -5, "game_ram_mb": 100, "target_successes": 2.7,
            "max_attempts": True, "keep_jar": "yes", "mc_version": "  ", "codeword": 7}),
            encoding="utf-8")
        s = cs_settings.load_settings()
        d = cs_settings.DEFAULTS
        self.assertEqual(s["chunk_wait"], d["chunk_wait"])
        self.assertEqual(s["screenshots"], 0)
        self.assertEqual(s["game_ram_mb"], 1024)
        self.assertEqual(s["target_successes"], 2)
        self.assertEqual(s["max_attempts"], d["max_attempts"])
        self.assertIs(s["keep_jar"], d["keep_jar"])
        self.assertEqual(s["mc_version"], d["mc_version"])
        self.assertEqual(s["codeword"], "")

    def test_save_is_atomic(self):
        cs_settings.save_settings(cs_settings.load_settings())
        self.assertFalse(cs_paths.SETTINGS_FILE.with_name(cs_paths.SETTINGS_FILE.name + ".tmp").exists())
        json.loads(cs_paths.SETTINGS_FILE.read_text(encoding="utf-8"))

    def test_save_then_load(self):
        s = cs_settings.load_settings()
        s["chunk_wait"] = 42
        s["appearance"]["theme"] = "Forest"
        cs_settings.save_settings(s)
        self.assertEqual(cs_settings.load_settings(), s)


if __name__ == "__main__":
    unittest.main()
