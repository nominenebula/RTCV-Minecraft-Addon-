"""Settings page. Every box only accepts sensible values, and changes save themselves."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFormLayout,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea,
                               QSlider, QSpinBox, QVBoxLayout, QWidget)

import cs_common
import cs_settings
import cs_theme
from studio import style
from studio.widgets import Card, button, muted, page_header, page_layout


LABEL_WIDTH = 190      # the same in every card, so the boxes line up down the page


def form():
    f = QFormLayout()
    f.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    f.setHorizontalSpacing(18)
    f.setVerticalSpacing(10)
    f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
    return f


def row_label(text):
    lbl = QLabel(text)
    lbl.setFixedWidth(LABEL_WIDTH)
    return lbl


def with_hint(widget, hint):
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(12)
    lay.addWidget(widget)
    lay.addWidget(muted(hint), 1)
    return box


class SettingsPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.setObjectName("Page")
        self.ctl = ctl
        self.w = {}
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
        lay.addLayout(page_header("Settings", "Changes are saved as you make them."))

        limits = cs_settings.LIMITS

        # ---- each attempt ----
        card = Card("Each attempt")
        f = form()
        self.number("chunk_wait", f, "Seconds in the world", "Longer means more terrain and more time "
                    "for screenshots.", suffix=" s", decimals=True, step=5)
        self.number("target_successes", f, "Stop after", "Good runs. The Run page has this too.",
                    special="no limit", suffix=" good runs")
        self.number("max_attempts", f, "Give up after", "Attempts in total, good or not.",
                    special="no limit", suffix=" attempts")
        self.text("codeword", f, "Codeword", "random each Start",
                  "First word of every run name, e.g. 'magic' in magic.tree.chaos.")
        self.text("run_notes", f, "Notes", "e.g. your RTC engine settings", "Saved with each kept run.")
        card.body.addLayout(f)
        lay.addWidget(card)

        # ---- screenshots ----
        card = Card("Screenshots")
        f = form()
        self.number("screenshots", f, "Screenshots per attempt", "Spread across the time in the world. "
                    "0 takes none.")
        card.body.addLayout(f)
        self.flag("hide_hud", card, "Hide the hotbar and crosshair in screenshots (presses F1 in the game)")
        self.flag("proof_screenshot", card, "Take a proof screenshot with the F3 screen, which shows the "
                  "run's own version name")
        self.flag("camera_180", card, "Also turn around 180° and take a second set (needs Allow Cheats "
                  "in the template world)")
        card.body.addWidget(muted("Pictures are taken without bringing the game to the front. Only if Windows can't copy the game's window is it brought forward instead."))
        lay.addWidget(card)

        # ---- keeping ----
        card = Card("What to keep")
        self.flag("keep_jar", card, "Keep the corruption with each run (a small patch of about 1 MB; needed "
                  "for Play corrupted)")
        self.flag("keep_crashed_after_join", card, "Keep runs that crash after reaching the world, for "
                  "review (never counted as good)")
        lay.addWidget(card)

        # ---- game ----
        card = Card("Game")
        f = form()
        self.number("game_ram_mb", f, "Memory limit", "The most memory the game may use. 2048 MB is "
                    "plenty; lower it if your PC runs short.", suffix=" MB", step=256)
        self.number("game_width", f, "Window width", "Bigger windows give bigger, clearer pictures.",
                    suffix=" px", step=64)
        self.number("game_height", f, "Window height", "1280 x 720 is a good size.", suffix=" px", step=36)
        self.number("render_distance", f, "Render distance", "How far the game draws terrain. Farther "
                    "shows more but loads slower.", suffix=" chunks")
        card.body.addLayout(f)
        self.flag("mute_game", card, "Mute the game while it runs")
        card.body.addWidget(muted("The app also stops the game pausing when its window isn't in front, so "
                                  "pictures show the world, not the pause menu."))
        lay.addWidget(card)

        # ---- pressing RTC's button ----
        card = Card("Pressing RTC's Blast button")
        self.flag("blast_without_mouse", card, "Press it without moving the mouse when RTC allows it (if "
                  "not, the app clicks it with the mouse as before)")
        card.body.addWidget(muted("Either way RTC is brought to the front first, and nothing is pressed if "
                                  "the saved spot isn't on RTC's window."))
        lay.addWidget(card)

        # ---- watchdog ----
        card = Card("Watchdog", "Stops a run, game included, if something gets out of hand.")
        self.flag("watchdog", card, "Watch the game while it runs")
        f = form()
        self.number("watch_game_ram_gb", f, "Game memory above", "Normal Minecraft uses 2 to 3 GB.",
                    suffix=" GB")
        self.number("watch_free_disk_gb", f, "Free disk space below", "Leave room for Windows and your files.",
                    suffix=" GB")
        self.number("watch_log_mb", f, "Game log above", "A corrupted game can repeat the same error "
                    "millions of times.", suffix=" MB", step=256)
        card.body.addLayout(f)
        lay.addWidget(card)

        # ---- hotkeys ----
        card = Card("Hotkeys", "Start and Stop from anywhere in Windows, handy while RTC is in front. "
                               "Write them like Ctrl+Alt+Shift+S. Emergency Stop's Ctrl+Alt+Shift+X is "
                               "taken.")
        hk = ctl.s["hotkeys"]
        self.hk_on = QCheckBox("Use global hotkeys")
        self.hk_on.setChecked(hk.get("enabled", True))
        card.body.addWidget(self.hk_on)
        f = form()
        self.hk_start = QLineEdit(hk.get("start", ""))
        self.hk_stop = QLineEdit(hk.get("stop", ""))
        for e in (self.hk_start, self.hk_stop):
            e.setFixedWidth(220)
        f.addRow(row_label("Start"), self.hk_start)
        f.addRow(row_label("Stop"), self.hk_stop)
        card.body.addLayout(f)
        row = QHBoxLayout()
        apply = button("Apply hotkeys")
        apply.clicked.connect(self.apply_hotkeys)
        row.addWidget(apply)
        self.hk_status = muted("")
        row.addWidget(self.hk_status, 1)
        card.body.addLayout(row)
        lay.addWidget(card)

        # ---- appearance ----
        card = Card("Appearance")
        grid = QGridLayout()
        grid.setSpacing(8)
        self.swatches = {}
        for i, (name, t) in enumerate(cs_theme.THEMES.items()):
            b = QPushButton(name)
            b.setCursor(Qt.PointingHandCursor)
            b.setMinimumHeight(38)
            b.setStyleSheet(f"QPushButton {{ background: {t['surface']}; color: {t['text']}; "
                            f"border: 2px solid {t['border']}; border-radius: 8px; }}"
                            f"QPushButton:hover {{ border-color: {t['accent']}; }}"
                            f"QPushButton[current=\"true\"] {{ border: 3px solid {t['accent']}; font-weight: 700; }}")
            b.clicked.connect(lambda _c=False, n=name: self.ctl.set_appearance("theme", n))
            grid.addWidget(b, i // 4, i % 4)
            self.swatches[name] = b
        card.body.addLayout(grid)
        f = form()
        row = QHBoxLayout()
        row.setSpacing(8)
        self.accent_sample = QLabel()
        self.accent_sample.setFixedSize(28, 22)
        row.addWidget(self.accent_sample)
        pick = button("Pick a colour...")
        pick.clicked.connect(self.pick_accent)
        row.addWidget(pick)
        reset_accent = button("Use the theme's")
        reset_accent.clicked.connect(lambda: self.ctl.set_appearance("accent", ""))
        row.addWidget(reset_accent)
        row.addStretch(1)
        f.addRow(row_label("Accent colour"), row)
        families = set(QFontDatabase.families())
        self.font_box = QComboBox()
        self.font_box.setFixedWidth(240)
        self.font_box.addItems([x for x in cs_theme.UI_FONTS if x in families] or ["Segoe UI"])
        self.font_box.activated.connect(lambda _i: self.ctl.set_appearance("font_family", self.font_box.currentText()))
        f.addRow(row_label("Text font"), self.font_box)
        self.size_box = QSpinBox()
        self.size_box.setFixedWidth(170)
        self.size_box.setRange(8, 16)
        self.size_box.setSuffix(" pt")
        self.size_box.valueChanged.connect(lambda v: self.ctl.set_appearance("font_size", int(v)))
        f.addRow(row_label("Text size"), self.size_box)
        self.mono_box = QComboBox()
        self.mono_box.setFixedWidth(240)
        self.mono_box.addItems([x for x in cs_theme.MONO_FONTS if x in families] or ["Consolas"])
        self.mono_box.activated.connect(lambda _i: self.ctl.set_appearance("mono_family", self.mono_box.currentText()))
        f.addRow(row_label("Log font"), self.mono_box)
        row = QHBoxLayout()
        self.opacity = QSlider(Qt.Horizontal)
        self.opacity.setRange(60, 100)
        self.opacity.setFixedWidth(220)
        self.opacity_lbl = muted("", wrap=False)
        self.opacity.valueChanged.connect(lambda v: self.ctl.set_appearance("opacity", int(v)))
        row.addWidget(self.opacity)
        row.addWidget(self.opacity_lbl)
        row.addStretch(1)
        f.addRow(row_label("Window opacity"), row)
        card.body.addLayout(f)
        self.topmost = QCheckBox("Keep this window on top of others")
        self.topmost.toggled.connect(lambda v: self.ctl.set_appearance("topmost", bool(v)))
        card.body.addWidget(self.topmost)
        self.color_log = QCheckBox("Colour-code the log (green good, orange failed, red errors)")
        self.color_log.toggled.connect(lambda v: self.ctl.set_appearance("color_log", bool(v)))
        card.body.addWidget(self.color_log)
        reset = button("Reset appearance")
        reset.clicked.connect(self.ctl.reset_appearance)
        row = QHBoxLayout()
        row.addWidget(reset)
        row.addStretch(1)
        card.body.addLayout(row)
        lay.addWidget(card)

        # ---- about ----
        card = Card("About")
        card.body.addWidget(muted(
            f"Corruption Studio {cs_common.APP_VERSION}. Made by Claude Opus 5.5 and Claude Fable 5.2, "
            "AI models by Anthropic. RTC is made by Redscientist Labs and contributors; Minecraft belongs "
            "to Mojang and Microsoft. Not affiliated with either."))
        lay.addWidget(card)
        lay.addStretch(1)

        ctl.setting_changed.connect(self.sync)
        ctl.hotkeys_changed.connect(self.show_hotkeys)
        ctl.busy_changed.connect(self.on_busy)
        self.sync("")
        self.show_hotkeys()

    # ---- builders ----
    def number(self, key, f, label, hint, suffix="", special=None, decimals=False, step=1):
        lo, hi, _kind = cs_settings.LIMITS[key]
        box = QDoubleSpinBox() if decimals else QSpinBox()
        if decimals:
            box.setDecimals(0)
        box.setRange(lo, hi)
        box.setSingleStep(step)
        box.setSuffix(suffix)
        box.setFixedWidth(170)
        if special:
            box.setSpecialValueText(special)
        box.valueChanged.connect(lambda v, k=key, d=decimals: self.ctl.set_setting(k, float(v) if d else int(v)))
        f.addRow(row_label(label), with_hint(box, hint))
        self.w[key] = box

    def text(self, key, f, label, placeholder, hint):
        e = QLineEdit()
        e.setPlaceholderText(placeholder)
        e.setFixedWidth(280)
        e.editingFinished.connect(lambda k=key, w=e: self.ctl.set_setting(k, w.text().strip()))
        f.addRow(row_label(label), with_hint(e, hint))
        self.w[key] = e

    def flag(self, key, card, text):
        c = QCheckBox(text)
        c.toggled.connect(lambda v, k=key: self.ctl.set_setting(k, bool(v)))
        card.body.addWidget(c)
        self.w[key] = c

    # ---- keeping the boxes in step with the settings ----
    def sync(self, key):
        s = self.ctl.s
        for k, w in self.w.items():
            if key not in ("", k):
                continue
            w.blockSignals(True)
            if isinstance(w, QCheckBox):
                w.setChecked(bool(s[k]))
            elif isinstance(w, QLineEdit):
                if not w.hasFocus():
                    w.setText(str(s[k]))
                    w.setCursorPosition(0)
            else:
                w.setValue(s[k])
            w.blockSignals(False)
        if key in ("", "appearance"):
            a = s["appearance"]
            for name, b in self.swatches.items():
                b.setProperty("current", name == a.get("theme"))
                b.setText(("✓  " if name == a.get("theme") else "") + name)
                b.style().unpolish(b)
                b.style().polish(b)
            self.accent_sample.setStyleSheet(f"background: {style.theme()['accent']}; border-radius: 4px;")
            for box, k in ((self.font_box, "font_family"), (self.mono_box, "mono_family")):
                box.blockSignals(True)
                box.setCurrentText(a.get(k, ""))
                box.blockSignals(False)
            for w, v in ((self.size_box, style.font_size(a)), (self.opacity, int(a.get("opacity", 100)))):
                w.blockSignals(True)
                w.setValue(v)
                w.blockSignals(False)
            self.opacity_lbl.setText(f"{int(a.get('opacity', 100))}%")
            for c, k in ((self.topmost, "topmost"), (self.color_log, "color_log")):
                c.blockSignals(True)
                c.setChecked(bool(a.get(k)))
                c.blockSignals(False)

    def on_busy(self, busy, _task):
        # changes made during a run only apply from the next Start; say so by greying out
        for k in ("chunk_wait", "max_attempts", "screenshots", "hide_hud", "proof_screenshot",
                  "camera_180", "keep_jar", "keep_crashed_after_join", "game_ram_mb", "codeword",
                  "run_notes", "target_successes", "game_width", "game_height", "render_distance",
                  "mute_game", "blast_without_mouse"):
            self.w[k].setEnabled(not busy)

    def pick_accent(self):
        c = QColorDialog.getColor(QColor(style.theme()["accent"]), self, "Pick an accent colour")
        if c.isValid():
            self.ctl.set_appearance("accent", c.name())

    def apply_hotkeys(self):
        self.ctl.apply_hotkeys(self.hk_on.isChecked(), self.hk_start.text(), self.hk_stop.text())

    def show_hotkeys(self):
        c = self.ctl
        if not c.s["hotkeys"].get("enabled", True):
            self.hk_status.setText("Hotkeys are off.")
            return
        words = {True: "active", False: "not available (another program uses it)", None: "not set"}
        text = f"Start: {words[c.hotkey_status['start']]}  ·  Stop: {words[c.hotkey_status['stop']]}"
        if c.hotkey_problems:
            text += "\n" + "; ".join(c.hotkey_problems)
        self.hk_status.setText(text)
