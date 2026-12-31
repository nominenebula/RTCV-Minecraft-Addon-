"""Setup page: the one-time steps, each with a live check."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel, QMessageBox,
                               QProgressBar, QScrollArea, QVBoxLayout, QWidget)

import cs_paths
from studio.widgets import Card, Chip, button, muted, open_path, page_header, page_layout, repolish

COMMON_VERSIONS = ["1.21.1", "1.20.1", "1.20", "1.19.4", "1.16.5", "1.12.2", "1.8.9"]


class Step(Card):
    def __init__(self, number, title, text):
        super().__init__(f"{number}.  {title}")
        self.chip = Chip("info", "")
        self.header.addWidget(self.chip)
        if text:
            self.body.addWidget(muted(text))

    def done(self, ok, ok_text="Done", todo_text="Not yet"):
        self.chip.set("ok" if ok else "todo", ("✓  " + ok_text) if ok else todo_text)


class SetupPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.setObjectName("Page")
        self.ctl = ctl
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("Page")
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay = page_layout(body)
        lay.addLayout(page_header("Setup", "Do these once, in order. Each step turns green when it's done."))

        # 0 add-ons (only shown when something is missing)
        self.s_addons = Step(0, "Install Python's add-ons",
                             "The app needs a few free add-ons for Python (the window, the game launcher, "
                             "mouse control, pictures). About 100 MB, one time.")
        row = QHBoxLayout()
        self.addons_btn = button("Install them", "Primary")
        self.addons_btn.clicked.connect(self.install_addons)
        row.addWidget(self.addons_btn)
        self.addons_lbl = muted("", wrap=False)
        row.addWidget(self.addons_lbl)
        row.addStretch(1)
        self.s_addons.body.addLayout(row)
        lay.addWidget(self.s_addons)

        # 1 install
        self.s_install = Step(1, "Install the game",
                              "Downloads Minecraft into the app's own folder (C:\\mc_corrupt). Your normal "
                              "Minecraft is never touched. Takes 5 to 15 minutes the first time.")
        row = QHBoxLayout()
        row.addWidget(QLabel("Version"))
        self.version = QComboBox()
        self.version.setEditable(True)
        self.version.setMinimumWidth(160)
        self.version.setToolTip("Any release from 1.8 on. Before 1.20 the game can't be told which world to "
                                "open, so the app opens it from the title screen for you.\nType another "
                                "version number to install it.")
        self.version.activated.connect(lambda _i: self.set_version())
        self.version.lineEdit().editingFinished.connect(self.set_version)
        row.addWidget(self.version)
        self.install_btn = button("Install", "Primary")
        self.install_btn.clicked.connect(lambda: self.ctl.start_task("install"))
        row.addWidget(self.install_btn)
        row.addStretch(1)
        self.s_install.body.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setVisible(False)
        self.s_install.body.addWidget(self.progress)
        lay.addWidget(self.s_install)

        # 2 template world
        self.s_world = Step(2, "Choose the template world",
                            "Every attempt starts from a fresh copy of this world, so it decides the seed "
                            "and the terrain layout.")
        row = QHBoxLayout()
        row.addWidget(QLabel("World"))
        self.world = QComboBox()
        self.world.setMinimumWidth(220)
        self.world.activated.connect(lambda _i: self.ctl.set_setting("template_world", self.world.currentText()))
        row.addWidget(self.world)
        self.new_world_btn = button("Make a new world...")
        self.new_world_btn.setToolTip("Opens the game. Create a singleplayer world (any name, any seed), "
                                      "enter it, then Save and Quit to Title and close the game.")
        self.new_world_btn.clicked.connect(self.make_world)
        row.addWidget(self.new_world_btn)
        row.addStretch(1)
        self.s_world.body.addLayout(row)
        self.s_world.body.addWidget(muted(
            "Tip: turn Allow Cheats on when you create it if you want the camera 180° option in Settings."))
        lay.addWidget(self.s_world)

        # 3 RTC
        self.s_rtc = Step(3, "Set up RTC and FileStub (by hand)", "")
        steps_lbl = QLabel(
            "In RTC: open FileStub and drag <b>target.jar</b> into its Quick Load drop zone. Then choose "
            "Custom Layouts › Load Java Corruptor and pick your engine settings. Don't press any corrupt "
            "button yourself. Each time RTC is reopened, do this again.")
        steps_lbl.setWordWrap(True)
        self.s_rtc.body.addWidget(steps_lbl)
        row = QHBoxLayout()
        copy = button("Copy target.jar path")
        copy.clicked.connect(self.copy_target)
        row.addWidget(copy)
        folder = button("Open its folder")
        folder.clicked.connect(lambda: open_path(cs_paths.FILESTUB_DIR, self.ctl.say))
        row.addWidget(folder)
        self.rtc_lbl = muted("", wrap=False)
        row.addSpacing(10)
        row.addWidget(self.rtc_lbl)
        row.addStretch(1)
        self.s_rtc.body.addLayout(row)
        lay.addWidget(self.s_rtc)

        # 4 calibrate
        self.s_cal = Step(4, "Calibrate the Blast button",
                          "Tells the app where RTC's Blast Tools › Corrupt button is. Put RTC and this "
                          "window side by side first. The press follows RTC if you move it later, and is "
                          "never made if something covers the button.")
        row = QHBoxLayout()
        self.cal_btn = button("Calibrate")
        self.cal_btn.clicked.connect(self.calibrate)
        row.addWidget(self.cal_btn)
        self.cal_lbl = muted("", wrap=False)
        row.addWidget(self.cal_lbl)
        row.addStretch(1)
        self.s_cal.body.addLayout(row)
        lay.addWidget(self.s_cal)

        # 5 test
        self.s_test = Step(5, "Test it",
                           "Clicks Blast once and checks that RTC made a new, different jar and that the "
                           "game would launch with it. The game doesn't start. Results show in the Log.")
        self.s_test.chip.set("info", "Optional")
        row = QHBoxLayout()
        self.test_btn = button("Test one blast + launch check")
        self.test_btn.clicked.connect(lambda: self.ctl.start_task("test_blast"))
        row.addWidget(self.test_btn)
        row.addStretch(1)
        self.s_test.body.addLayout(row)
        lay.addWidget(self.s_test)
        lay.addStretch(1)

        self.timer = QTimer(self, interval=4000)
        self.timer.timeout.connect(self.refresh)
        ctl.setup_changed.connect(self.refresh)
        ctl.busy_changed.connect(self.on_busy)
        ctl.progress.connect(self.on_progress)
        ctl.rtc_checked.connect(lambda on: self.rtc_lbl.setText(
            "RTC is running." if on else "RTC doesn't seem to be running."))
        self.refresh()
        self.on_busy(False, "")

    def showEvent(self, e):
        self.refresh()
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def refresh(self):
        c = self.ctl
        steps = c.setup_steps()
        self.s_addons.setVisible(bool(c.addons_missing))
        if c.addons_missing:
            self.s_addons.done(False, todo_text="Missing")
            self.addons_lbl.setText("Missing: " + ", ".join(c.addons_missing))
        ver = c.s["mc_version"]
        versions = c.installed_versions()
        items = versions + [v for v in COMMON_VERSIONS if v not in versions]
        if [self.version.itemText(i) for i in range(self.version.count())] != items:
            self.version.blockSignals(True)
            self.version.clear()
            self.version.addItems(items)
            self.version.blockSignals(False)
        if not self.version.lineEdit().hasFocus():
            self.version.setEditText(ver)
        problem = c.target_problem()
        if cs_paths.clean_jar(ver).exists() and problem:
            short = f"target.jar is {c.target_wrong_version}" if c.target_wrong_version else "wrong target.jar"
            self.s_install.chip.set("bad", f"{short}: press Reinstall")
            self.s_install.chip.setToolTip(f"FileStub's {problem}, the version the app is set to. Reinstall "
                                           "rebuilds it; then load it into FileStub again.")
        else:
            self.s_install.done(steps["install"], f"Minecraft {ver} installed", f"{ver} not installed")
        self.install_btn.setText("Reinstall" if steps["install"] else "Install")
        kind = "" if steps["install"] else "Primary"   # the main action only until it is done
        if self.install_btn.objectName() != kind:
            self.install_btn.setObjectName(kind)
            repolish(self.install_btn)

        worlds = c.worlds()
        current = c.s["template_world"]
        items = worlds if current in worlds else worlds + [current]
        self.world.blockSignals(True)
        if [self.world.itemText(i) for i in range(self.world.count())] != items:
            self.world.clear()              # only when the list changed: an open dropdown stays open
            self.world.addItems(items)
        self.world.setCurrentText(current)
        self.world.blockSignals(False)
        too_new = c.template_too_new()
        if too_new:
            self.s_world.chip.set("bad", f"made with {too_new}: too new for {ver}")
            self.s_world.chip.setToolTip(f"Minecraft {ver} can't open a world saved by {too_new}. Make a new "
                                         f"world with {ver} (Make a new world...) and choose it.")
        else:
            self.s_world.chip.setToolTip("")
            self.s_world.done(steps["template"], current,
                              "No worlds yet" if not worlds else f"'{current}' not found: pick one")

        self.s_rtc.done(steps["rtc"], "target.jar ready", "Install the game first")
        cal = c.calibration()
        self.s_cal.done(cal is not None, "Calibrated")
        win = c.calibration_info().get("window")
        self.cal_lbl.setText((f"Saved on RTC's window '{win.get('title')}' (follows it if moved)" if win else
                              f"Saved at {cal[0]}, {cal[1]} on screen. Calibrate again so the press can "
                              "follow RTC's window.") if cal else "")
        if self.isVisible():
            c.check_rtc()
        self.on_busy(c.busy, c.task or "")

    def on_busy(self, busy, task):
        steps = self.ctl.setup_steps()
        for b in (self.install_btn, self.new_world_btn, self.cal_btn):
            b.setEnabled(not busy)
        self.new_world_btn.setEnabled(not busy and steps["install"])
        self.test_btn.setEnabled(not busy and steps["rtc"] and steps["calibrate"])
        self.version.setEnabled(not busy)
        self.world.setEnabled(not busy)
        self.progress.setVisible(busy and task == "install")
        if not busy:
            self.progress.setValue(0)

    def on_progress(self, value, maximum):
        if maximum >= 0:
            self.progress.setMaximum(max(1, maximum))
        if value >= 0:
            self.progress.setValue(min(value, self.progress.maximum()))

    def install_addons(self):
        self.addons_btn.setEnabled(False)
        self.addons_lbl.setText("Installing... (the Log page shows progress)")
        self.ctl.install_addons()

    def set_version(self):
        text = self.version.currentText().strip()
        if text:
            self.ctl.set_setting("mc_version", text)

    def make_world(self):
        QMessageBox.information(
            self, "Make a new world",
            "Minecraft will open. Click Singleplayer › Create New World, give it any name (and your "
            "favourite seed on the World tab), and create it.\n\nOnce you're in, press Esc › Save and "
            "Quit to Title, then close the game. The new world becomes the template.")
        self.ctl.start_task("make_template")

    def calibrate(self):
        QMessageBox.information(
            self, "Calibrate",
            "Put RTC and this window side by side, so this window doesn't cover RTC's Blast Tools › "
            "Corrupt button (not the corrupt button on the far left).\n\nAfter you press OK you have 5 "
            "seconds to rest the mouse on that button and hold it still.")
        self.ctl.start_task("calibrate")

    def copy_target(self):
        QApplication.clipboard().setText(str(cs_paths.TARGET_JAR))
        self.ctl.say(f"Copied to the clipboard: {cs_paths.TARGET_JAR}")
