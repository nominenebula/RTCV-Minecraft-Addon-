import json
import re
import unittest

import sandbox
import cs_naming
import cs_paths


class Naming(unittest.TestCase):
    def test_codeword_is_cleaned(self):
        self.assertEqual(cs_naming.sanitize_codeword("  Ma-gic 9!! "), "magic9")

    def test_blank_codeword_picks_a_word(self):
        self.assertIn(cs_naming.sanitize_codeword("  "), cs_naming.NAME_WORDS)

    def test_new_ids_are_three_parts_distinct_and_unused(self):
        used = set()
        for _ in range(300):
            rid = cs_naming.new_run_id("magic", used)
            m = re.fullmatch(r"magic\.([a-z]+)\.([a-z]+)", rid)
            self.assertTrue(m, rid)
            self.assertNotEqual(m[1], m[2])
            self.assertNotIn(rid, used)
            used.add(rid)

    def test_suffix_when_names_run_out(self):
        words = cs_naming.NAME_WORDS
        used = {f"x.{a}.{b}" for a in words for b in words}
        self.assertRegex(cs_naming.new_run_id("x", used), r"^x\.[a-z]+\.[a-z]+-[0-9a-f]{4}$")

    def test_used_ids_come_from_kept_runs_only(self):
        sandbox.reset()
        a = cs_paths.ARCHIVE_DIR
        for folder, text in (("2026-11-15_01-56-36_m.a.b", json.dumps({"run_id": "m.a.b"})),
                             ("_tmp_m.c.d", json.dumps({"run_id": "m.c.d"})),
                             ("broken", "{not json")):
            (a / folder).mkdir()
            (a / folder / "info.json").write_text(text, encoding="utf-8")
        (a / "failures.log").write_text("x", encoding="utf-8")
        self.assertEqual(cs_naming.used_run_ids(a), {"m.a.b"})


if __name__ == "__main__":
    unittest.main()
