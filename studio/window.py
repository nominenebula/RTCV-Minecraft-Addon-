"""The main window: a sidebar with the pages, and the status bar."""
import time

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QListWidget, QMainWindow,
                               QMessageBox, QStackedWidget, QVBoxLayout, QWidget)

import cs_common
from studio import style
from studio.controller import CLOSE_GRACE, Controller
from studio.pages.log import LogPage
from studio.pages.run import RunPage
from studio.pages.runs import RunsPage
from studio.pages.settings import SettingsPage
from studio.pages.setup import SetupPage
from studio.widgets import button

PAGES = ["Run", "Runs", "Setup", "Settings", "Log"]
ICONS = {"Run": "▶", "Runs": "▦", "Setup": "✓", "Settings": "⚙", "Log": "≡"}


class MainWindow(QMainWindow):
    def __init__(self, ctl=None):
        super().__init__()
        self.ctl = ctl or Controller()
        self.close_deadline = None
        self.closed_for_real = False
        self.setWindowTitle("Corruption Studio")
        self.setMinimumSize(1000, 680)
        self.resize(1280, 840)
        style.apply(QApplication.instance(), self.ctl.s["appearance"])

        central = QWidget()
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(212)
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 18, 0, 0)
        sl.setSpacing(4)
        brand = QLabel("Corruption Studio")
        brand.setObjectName("Brand")
        brand.setContentsMargins(20, 0, 10, 0)
        sub = QLabel("RTC × Minecraft")
        sub.setObjectName("BrandSub")
        sub.setContentsMargins(20, 0, 10, 12)
        sl.addWidget(brand)
        sl.addWidget(sub)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setIconSize(QSize(0, 0))
        for name in PAGES:
            self.nav.addItem(f"{ICONS[name]}   {name}")
        sl.addWidget(self.nav, 1)
        made = QLabel(f"Version {cs_common.APP_VERSION}<br>Made by Claude Opus 5.5<br>and Claude Fable 5.2")
        made.setObjectName("BrandSub")
        made.setToolTip(cs_common.CREDIT)
        made.setContentsMargins(20, 0, 10, 8)
        sl.addWidget(made)
        self.ready_btn = button("")
        self.ready_btn.setObjectName("Readiness")
        self.ready_btn.clicked.connect(lambda: self.go("Setup"))
        sl.addWidget(self.ready_btn)
        root.addWidget(side)

        self.stack = QStackedWidget()
        self.pages = {
            "Run": RunPage(self.ctl), "Runs": RunsPage(self.ctl), "Setup": SetupPage(self.ctl),
            "Settings": SettingsPage(self.ctl), "Log": LogPage(self.ctl)}
        for name in PAGES:
            self.stack.addWidget(self.pages[name])
        root.addWidget(self.stack, 1)
        self.setCentralWidget(central)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)

        self.sb_status = QLabel("Idle")
        self.sb_keys = QLabel("")
        self.statusBar().addWidget(self.sb_status, 1)
        self.statusBar().addPermanentWidget(self.sb_keys)
        self.statusBar().setSizeGripEnabled(False)

        c = self.ctl
        run = self.pages["Run"]
        run.start_clicked.connect(self.start_run)
        run.open_setup.connect(lambda: self.go("Setup"))
        run.open_run.connect(self.show_run)
        c.status.connect(self.sb_status.setText)
        c.setup_changed.connect(self.show_readiness)
        c.busy_changed.connect(self.on_busy)
        c.setting_changed.connect(self.on_setting)
        c.hotkeys_changed.connect(self.show_keys)
        c.hotkey_pressed.connect(self.on_hotkey)
        c.watchdog_tripped.connect(lambda why: QTimer.singleShot(0, lambda: QMessageBox.warning(
            self, "Watchdog", f"The watchdog stopped the task because {why}.\n\nThe limits are in "
            "Settings > Watchdog.")))
        c.leftovers_found.connect(lambda items, total: QTimer.singleShot(300, lambda: self.offer_cleanup(items, total)))
        self.apply_window_look()
        self.size_nav()
        self.show_readiness()
        QTimer.singleShot(0, self.startup)

    def startup(self):
        c = self.ctl
        if c.missing_steps():
            self.go("Setup")             # first start, or something needs doing first
            c.say("Welcome! Setup shows what's left to do: " + ", ".join(c.missing_steps()) + ".")
        else:
            c.say("Welcome back. Everything is set up: press Start on the Run page.")
        c.reload_runs()
        c.start_hotkeys()
        c.scan_leftovers()

    # ---- navigation ----
    def go(self, page):
        self.nav.setCurrentRow(PAGES.index(page))

    def show_run(self, name):
        self.go("Runs")
        self.pages["Runs"].show_run(name)

    def show_readiness(self):
        missing = self.ctl.missing_steps()
        self.ready_btn.setText("✓  Ready to run" if not missing else
                               f"⚠  Setup: {len(missing)} step{'s' if len(missing) > 1 else ''} left")
        self.ready_btn.setToolTip("" if not missing else "Still to do: " + ", ".join(missing))

    def show_keys(self):
        hk = self.ctl.s["hotkeys"]
        on = hk.get("enabled", True) and self.ctl.hotkey_status.get("start")
        self.sb_keys.setText(f"Start {hk.get('start')}  ·  Stop {hk.get('stop')}" if on else "")

    # ---- actions ----
    def start_run(self):
        if self.ctl.busy:
            return
        missing = self.ctl.missing_steps()
        if missing:
            QMessageBox.information(self, "Finish setup first", "Still to do: " + ", ".join(missing) + ".")
            self.go("Setup")
            return
        if self.ctl.start_task("run_loop"):
            self.go("Run")

    def on_hotkey(self, tag):
        if tag == "start":
            self.start_run()
        elif tag == "stop":
            self.ctl.stop_task()

    def on_busy(self, busy, task):
        if not busy:
            self.sb_status.setText("Idle")
        self.show_readiness()

    def on_setting(self, key):
        if key == "appearance":
            style.apply(QApplication.instance(), self.ctl.s["appearance"])
            self.apply_window_look()
            self.size_nav()
            for page in self.pages.values():
                page.update()
        elif key == "hotkeys":
            self.show_keys()

    def size_nav(self):
        """Fixed item heights: Qt keeps stale heights after a theme or text-size change,
        which made the sidebar items overlap."""
        h = QFontMetrics(QApplication.instance().font()).height() + 24
        for i in range(self.nav.count()):
            self.nav.item(i).setSizeHint(QSize(0, h))
        self.nav.doItemsLayout()

    def apply_window_look(self):
        a = self.ctl.s["appearance"]
        try:
            self.setWindowOpacity(max(0.6, min(1.0, int(a.get("opacity", 100)) / 100)))
        except (TypeError, ValueError):
            pass
        top = bool(a.get("topmost"))
        if bool(self.windowFlags() & Qt.WindowStaysOnTopHint) != top:
            self.setWindowFlag(Qt.WindowStaysOnTopHint, top)
            if self.isVisible():
                self.show()

    def offer_cleanup(self, items, total):
        if self.ctl.busy or self.ctl.closing:
            return
        answer = QMessageBox.question(
            self, "Leftover files",
            f"Interrupted attempts left these behind ({cs_common.fmt_size(total)}):\n\n"
            + "\n".join(cs_common.describe_temp_items(items))
            + "\n\nThey are temporary copies. Your kept runs, your template world and the game itself "
              "are not part of this.\n\nDelete them now?", QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer == QMessageBox.Yes:
            self.ctl.clean_leftovers(items)

    # ---- closing ----
    def closeEvent(self, e):
        c = self.ctl
        if self.closed_for_real or not c.busy:
            self.closed_for_real = True
            c.shutdown()
            e.accept()
            return
        e.ignore()
        if self.close_deadline is not None:
            return
        answer = QMessageBox.question(self, "Close Corruption Studio",
                                      "A task is still running (a run, an install or a game). "
                                      "Stop it and close?", QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            return
        c.closing = True
        grace = c.stop_task(grace=CLOSE_GRACE)
        self.sb_status.setText("Stopping, then closing...")
        self.close_deadline = time.monotonic() + grace + 5
        self._wait_to_close()

    def _wait_to_close(self):
        if self.ctl.busy and time.monotonic() < self.close_deadline:
            QTimer.singleShot(200, self._wait_to_close)
            return
        self.closed_for_real = True
        self.close()
