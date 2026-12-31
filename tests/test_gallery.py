"""The Runs gallery, the viewer and Send world, drawn off-screen with dialogs replaced."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import json  # noqa: E402
import shutil  # noqa: E402
import time  # noqa: E402
import unittest  # noqa: E402
from unittest import mock  # noqa: E402

import sandbox  # noqa: E402
import cs_library  # noqa: E402
import cs_patch  # noqa: E402
import cs_paths  # noqa: E402
import cs_settings  # noqa: E402
import fake_rtcv  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QEvent, Qt  # noqa: E402
from PySide6.QtGui import QKeyEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

APP = QApplication.instance() or QApplication([])
from studio.dialogs import SendWorldDialog  # noqa: E402
from studio.viewer import ViewerDialog  # noqa: E402
from studio.window import MainWindow  # noqa: E402

GOOD, REVIEW, OLD = ("2026-11-15_03-00-00_crow.ash.fern", "2026-11-15_02-00-00_crow.mesa.wisp",
                     "2026-11-14_01-00-00_hunt.tide.opal")


def picture(path, colour):
    Image.new("RGB", (320, 180), colour).save(path)


def make_run(name, info, colours, jar=False):
    d = cs_paths.ARCHIVE_DIR / name
    (d / "screenshots").mkdir(parents=True)
    (d / "world").mkdir()
    (d / "world" / "level.dat").write_bytes(b"x")
    picture(d / "screenshots" / "proof_debug_screen.png", (20, 20, 20))
    for i, c in enumerate(colours, 1):
        picture(d / "screenshots" / f"shot_{i}.png", c)
    if jar:
        blast = fake_rtcv.blast(cs_paths.TARGET_JAR, cs_paths.FILESTUB_DIR, seed=9)
        shutil.move(str(blast), d / f"1.20-c{info['run_id']}.jar")
    info.setdefault("version", sandbox.VERSION)
    (d / "info.json").write_text(json.dumps(info), encoding="utf-8")
    return d


class Gallery(unittest.TestCase):
    def setUp(self):
        sandbox.reset()
        s = cs_settings.load_settings()
        s.update(sandbox.TEST_SETTINGS)
        s["hotkeys"]["enabled"] = False
        cs_settings.save_settings(s)
        cs_paths.CAL_FILE.write_text('{"blast": [10, 20]}', encoding="utf-8")
        os.environ["CS_ENGINE"] = sandbox.ENGINE_SPEC
        make_run(GOOD, {"run_id": "crow.ash.fern", "corruption": {
            "storage": "patch", "changed_files": 3, "changed": ["aa.class", "ab.class", "ac.class"]}},
            [(200, 40, 40), (40, 200, 40)])
        review = make_run(REVIEW, {"run_id": "crow.mesa.wisp", "status": "crashed_after_join"}, [(40, 40, 200)])
        (review / "console.log").write_text(
            "java.lang.IllegalStateException: Recursive chunk load\n\tat dbx.a(SourceFile:1)\n", encoding="utf-8")
        make_run(OLD, {"run_id": "hunt.tide.opal", "starred": True, "notes": "purple sky"},
                 [(120, 0, 160)], jar=True)
        self.dialogs = []
        self.reply = QMessageBox.Yes
        for name in ("information", "question", "critical", "warning"):
            p = mock.patch.object(QMessageBox, name, side_effect=self.dialog)
            p.start()
            self.addCleanup(p.stop)
        self.win = MainWindow()
        self.win.show()
        self.ctl = self.win.ctl
        self.page = self.win.pages["Runs"]
        self.win.go("Runs")
        self.assertTrue(self.pump(lambda: self.page.list.count() == 3 and len(self.page.thumbs) == 3
                                  and len(self.ctl.facts) == 3, 15))

    def tearDown(self):
        self.win.closed_for_real = True
        self.win.close()
        self.ctl.worker.wait(10)
        os.environ.pop("CS_ENGINE", None)
        sandbox.kill_fake_games()
        self.win.deleteLater()
        self.pump(lambda: False, 0.05)

    def dialog(self, *args, **_kw):
        self.dialogs.append(args[1:3])
        return self.reply

    def pump(self, until, timeout):
        end = time.time() + timeout
        while time.time() < end:
            APP.processEvents()
            if until():
                return True
            time.sleep(0.02)
        return until()

    def shown(self):
        lw = self.page.list
        return [lw.item(i).data(Qt.UserRole) for i in range(lw.count()) if not lw.item(i).isHidden()]

    def select(self, name):
        self.page.show_run(name)
        self.pump(lambda: False, 0.1)

    def test_filters_search_sessions_and_sorting(self):
        page = self.page
        self.assertEqual(self.shown(), [GOOD, REVIEW, OLD])
        for button_id, expected in ((1, [GOOD, OLD]), (2, [REVIEW]), (3, [OLD]), (0, [GOOD, REVIEW, OLD])):
            page.filter_group.button(button_id).click()
            self.assertEqual(self.shown(), expected)
        page.search.setText("purple")
        self.assertTrue(self.pump(lambda: self.shown() == [OLD], 2))
        page.search.clear()
        self.pump(lambda: len(self.shown()) == 3, 2)
        sessions = [page.session.itemText(i) for i in range(page.session.count())]
        self.assertEqual(sessions, ["All sessions", "crow  (2)", "hunt  (1)"])
        page.session.setCurrentIndex(2)
        page.apply_filter()
        self.assertEqual(self.shown(), [OLD])
        page.session.setCurrentIndex(0)
        page.sort.setCurrentText("Oldest first")
        page.resort()
        self.assertEqual(self.shown(), [OLD, REVIEW, GOOD])
        page.sort.setCurrentText("Most files changed")          # the old run's jar: 5 files (worked out)
        page.resort()
        self.assertEqual(self.shown()[:2], [OLD, GOOD])
        self.assertEqual(self.ctl.facts[OLD]["changed_count"], 5)

    def test_title_star_and_notes_are_saved_in_the_run(self):
        self.select(GOOD)
        page = self.page
        self.assertEqual(page.details.currentIndex(), 1)
        page.title.setText("Red planet")
        page.title.editingFinished.emit()
        page.star.click()
        page.notes.setPlainText("floating trees")
        self.assertTrue(self.pump(lambda: cs_library.load_run(cs_paths.ARCHIVE_DIR / GOOD).notes == "floating trees", 3))
        run = cs_library.load_run(cs_paths.ARCHIVE_DIR / GOOD)
        self.assertEqual((run.title, run.starred), ("Red planet", True))
        self.assertEqual(page.star.text(), "★")
        page.filter_group.button(3).click()
        self.assertEqual(sorted(self.shown()), sorted([GOOD, OLD]))

    def test_a_played_world_can_be_put_back(self):
        run = cs_paths.ARCHIVE_DIR / GOOD
        played = sandbox.ROOT / "played"
        (played / "region").mkdir(parents=True)
        (played / "level.dat").write_bytes(b"played")
        cs_library.keep_played_world(run, played)
        self.ctl.reload_runs()
        self.assertTrue(self.pump(lambda: any(r.played for r in self.ctl.runs), 20), "runs weren't reloaded")
        self.select(GOOD)
        page = self.page
        self.assertIn("Put back the original", page.state.text())
        if os.environ.get("CS_SAVE_PICTURES"):
            page.window().grab().save(os.environ["CS_SAVE_PICTURES"])
        page.on_state_link("restore")
        self.assertEqual(self.dialogs[-1][0], "Put back the original world")
        level = run / "world" / "level.dat"           # missing for a moment while the folders swap
        self.assertTrue(self.pump(lambda: level.is_file() and level.read_bytes() == b"x"
                                  and "Put back" not in page.state.text(), 5))
        self.assertFalse((run / "world_original").exists())

    def test_delete_is_off_while_a_run_is_played(self):
        self.select(GOOD)
        self.assertTrue(self.page.del_btn.isEnabled())
        self.ctl.task = "play_run"              # its world is saved back into the run on close
        self.page.update_buttons()
        self.assertFalse(self.page.del_btn.isEnabled())
        self.page.delete()
        self.assertEqual(self.dialogs, [])      # not even asked
        self.ctl.task = None
        self.page.update_buttons()
        self.assertTrue(self.page.del_btn.isEnabled())

    def test_review_runs_show_what_crashed(self):
        self.select(REVIEW)
        self.assertTrue(self.pump(lambda: "Recursive chunk load" in self.page.state.text(), 3))
        self.assertIn("IllegalStateException", self.page.state.text())
        self.select(GOOD)
        self.assertIn("3 game files corrupted", self.page.changed.text())

    def test_viewer_keys_zoom_and_side_by_side(self):
        ref = cs_library.reference_dir("TemplateWorld", sandbox.VERSION)
        ref.mkdir(parents=True)
        picture(ref / "shot_1.png", (90, 90, 90))
        runs = self.page.visible_runs()
        v = ViewerDialog(self.ctl, runs, 0)
        v.show()
        self.assertTrue(self.pump(lambda: v.left.pixmap is not None, 5))
        self.assertEqual(v.run.shots[v.shot_i].name, "shot_1.png")       # opens on a world picture

        def key(k):
            v.keyPressEvent(QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))
            self.pump(lambda: False, 0.15)

        key(Qt.Key_Right)
        self.assertEqual(v.run.shots[v.shot_i].name, "shot_2.png")
        key(Qt.Key_Plus)
        self.assertIsNotNone(v.left.scale)
        key(Qt.Key_0)
        self.assertIsNone(v.left.scale)
        key(Qt.Key_Left)
        self.assertTrue(v.compare.isEnabled())
        key(Qt.Key_C)
        self.assertTrue(self.pump(lambda: v.right.isVisible() and v.right.pixmap is not None, 5))
        key(Qt.Key_Down)
        self.assertEqual(v.run.name, REVIEW)
        self.assertTrue(self.pump(lambda: v.strip.count() == 2, 3))
        v.close()

    def test_send_world_to_a_prism_instance(self):
        appdata = sandbox.ROOT / "appdata"
        inst = appdata / "PrismLauncher" / "instances" / "Fun"
        (inst / ".minecraft").mkdir(parents=True)
        (inst / "mmc-pack.json").write_text(json.dumps({"components": [{"uid": "net.minecraft", "version": "1.21.1"}]}),
                                            encoding="utf-8")
        run = cs_library.load_run(cs_paths.ARCHIVE_DIR / GOOD)
        d = SendWorldDialog(self.ctl, run, appdata=appdata)
        self.assertIn("1.21.1", d.list.item(0).text())
        self.assertIn("upgrades", d.note.text())
        d.do_send()
        saves = inst / ".minecraft" / "saves"
        self.assertTrue(self.pump(lambda: (saves / "crow.ash.fern (glitched)").is_dir(), 5))
        self.assertTrue((cs_paths.ARCHIVE_DIR / GOOD / "world" / "level.dat").exists())

    def test_shrink_through_the_worker(self):
        self.assertTrue(self.pump(lambda: self.page.shrink_btn.isVisibleTo(self.page), 5))
        old = cs_paths.ARCHIVE_DIR / OLD
        jar = next(old.glob("*.jar"))
        digest = cs_patch.content_digest(jar)
        self.page.shrink_btn.click()
        self.assertTrue(self.ctl.busy)
        self.assertTrue(self.pump(lambda: not self.ctl.busy, 60), self.win.pages["Log"].text()[-1500:])
        self.assertFalse(jar.exists())
        cs_patch.rebuild(sandbox.clean_jar(), old / cs_patch.PATCH_NAME, sandbox.ROOT / "check.jar")
        self.assertEqual(cs_patch.content_digest(sandbox.ROOT / "check.jar"), digest)
        self.assertIn("Shrank 1 of 1 run(s)", self.win.pages["Log"].text())
        self.assertTrue(self.pump(lambda: not self.page.shrink_btn.isVisibleTo(self.page), 5))

    def test_leftovers_over_2_gb_still_reach_the_question(self):
        self.reply = QMessageBox.No
        self.ctl.q.put(("_leftovers", ([cs_paths.FILESTUB_DIR / "x.jar"], 3 * 1024 ** 3)))
        self.assertTrue(self.pump(lambda: any("Leftover" in str(d[0]) for d in self.dialogs), 3))
        self.assertIn("3.0 GB", [d for d in self.dialogs if "Leftover" in str(d[0])][0][1])


if __name__ == "__main__":
    unittest.main()
