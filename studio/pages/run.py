"""Run page: Start/Stop, where the current attempt is, how the session is going."""
import html

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QScrollArea,
                               QSpinBox, QSplitter, QVBoxLayout, QWidget)

from studio import style
from studio.session import STAGE_NAMES, fmt_duration
from studio.widgets import (BarList, Card, ImageView, LabelList, StageStepper, Tile, button, muted,
                            page_header, page_layout)

MIN_HEIGHT = 780     # below this the page scrolls
OUTCOME = {"good": ("✔", "success"), "review": ("⚠", "warn"), "thrown": ("✖", "danger")}


class RunPage(QWidget):
    start_clicked = Signal()
    open_setup = Signal()
    open_run = Signal(str)

    def __init__(self, ctl):
        super().__init__()
        self.setObjectName("Page")
        self.ctl = ctl
        # scrolls only when the window is shorter than the page needs, instead of squashing it
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("Page")
        body.setMinimumHeight(MIN_HEIGHT)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        lay = page_layout(body)
        lay.addLayout(page_header("Run", "Blast with RTC, launch, look around, keep the good ones. "
                                         "Keep your hands off the mouse while it runs."))

        # setup not finished
        self.banner = QFrame()
        self.banner.setObjectName("Banner")
        bl = QHBoxLayout(self.banner)
        bl.setContentsMargins(14, 10, 10, 10)
        self.banner_text = QLabel()
        self.banner_text.setWordWrap(True)
        bl.addWidget(self.banner_text, 1)
        go = button("Open Setup")
        go.clicked.connect(self.open_setup)
        bl.addWidget(go)
        lay.addWidget(self.banner)

        # controls + where the attempt is
        ctrl = Card()
        top = QHBoxLayout()
        top.setSpacing(10)
        self.start_btn = button("▶  Start", "Primary", big=True)
        self.stop_btn = button("■  Stop", "Danger", big=True)
        self.start_btn.clicked.connect(self.start_clicked)
        self.stop_btn.clicked.connect(lambda: self.ctl.stop_task())
        top.addWidget(self.start_btn)
        top.addWidget(self.stop_btn)
        top.addSpacing(14)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.status_lbl = QLabel("Idle")
        self.status_lbl.setObjectName("StatusBig")
        self.status_lbl.setWordWrap(True)
        self.stage_lbl = muted("Press Start when RTC is ready. It waits 5 seconds before the first blast.")
        col.addWidget(self.status_lbl)
        col.addWidget(self.stage_lbl)
        top.addLayout(col, 1)
        ctrl.body.addLayout(top)
        self.stepper = StageStepper()
        ctrl.body.addWidget(self.stepper)

        opts = QHBoxLayout()
        opts.setSpacing(8)
        opts.addWidget(QLabel("Stop after"))
        self.target = QSpinBox()
        self.target.setRange(0, 100000)
        self.target.setSpecialValueText("no limit")
        self.target.setSuffix(" good runs")
        self.target.setMinimumWidth(140)
        self.target.valueChanged.connect(lambda v: self.ctl.set_setting("target_successes", int(v)))
        opts.addWidget(self.target)
        opts.addSpacing(12)
        opts.addWidget(QLabel("Codeword"))
        self.codeword = QLineEdit()
        self.codeword.setPlaceholderText("random")
        self.codeword.setMaximumWidth(150)
        self.codeword.setToolTip("The first word of every run name this session, e.g. 'magic' in "
                                 "magic.tree.chaos. Blank picks a new one each Start.")
        self.codeword.editingFinished.connect(
            lambda: self.ctl.set_setting("codeword", self.codeword.text().strip()))
        opts.addWidget(self.codeword)
        opts.addSpacing(12)
        opts.addWidget(QLabel("Notes"))
        self.notes = QLineEdit()
        self.notes.setPlaceholderText("saved with each run, e.g. your RTC engine settings")
        self.notes.editingFinished.connect(lambda: self.ctl.set_setting("run_notes", self.notes.text().strip()))
        opts.addWidget(self.notes, 1)
        ctrl.body.addLayout(opts)
        lay.addWidget(ctrl)

        # numbers
        tiles = QGridLayout()
        tiles.setSpacing(10)
        self.tile_grid = tiles
        self.tile_cols = 7
        self.tiles = {}
        for i, (key, caption) in enumerate([
                ("attempts", "Attempts"), ("good", "Good runs"), ("review", "Kept for review"),
                ("thrown", "Thrown away"), ("rate", "Success rate"), ("avg", "Per attempt"),
                ("eta", "Time left")]):
            self.tiles[key] = Tile(caption)
            tiles.addWidget(self.tiles[key], 0, i)
        self.tiles["review"].setToolTip("Reached the world, then crashed, froze while closing or gave no "
                                        "usable pictures: kept so you can look, not counted as good.")
        self.tiles["eta"].setToolTip("To reach 'Stop after', at the pace of good runs so far.")
        lay.addLayout(tiles)

        # live picture | why + recent
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        live = Card("Latest screenshot")
        self.live = ImageView("Screenshots from the running game appear here.\n\n"
                              "Set how many in Settings (Screenshots per attempt).")
        live.body.addWidget(self.live, 1)
        split.addWidget(live)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(14)
        why = Card("Why attempts failed")
        self.bars = BarList("No failures yet.")
        why.body.addWidget(self.bars)
        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        why.body.addWidget(self.hint)
        rl.addWidget(why)
        recent = Card("Recent attempts")
        self.recent = LabelList("No attempts yet this session.")
        self.recent.linkActivated.connect(lambda href: self.open_run.emit(href.split(":", 1)[1]))
        recent.body.addWidget(self.recent, 1)
        rl.addWidget(recent, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setSizes([620, 420])
        lay.addWidget(split, 1)

        self.clock = QTimer(self, interval=500)
        self.clock.timeout.connect(self.show_stage)
        ctl.busy_changed.connect(self.on_busy)
        ctl.status.connect(self.status_lbl.setText)
        ctl.session_changed.connect(self.refresh)
        ctl.live_shot.connect(self.live.set_image)
        ctl.setup_changed.connect(self.refresh_setup)
        ctl.setting_changed.connect(self.sync)
        self.sync("")
        self.refresh()
        self.refresh_setup()
        self.on_busy(False, "")

    def resizeEvent(self, e):
        """Seven tiles in one row when there is room, otherwise two rows (4 + 3)."""
        cols = 7 if self.width() >= 1000 else 4
        if cols != self.tile_cols:
            self.tile_cols = cols
            for i, tile in enumerate(self.tiles.values()):
                self.tile_grid.removeWidget(tile)
                self.tile_grid.addWidget(tile, i // cols, i % cols)
        super().resizeEvent(e)

    # ---- settings shown here ----
    def sync(self, key):
        s = self.ctl.s
        if key in ("", "target_successes") and self.target.value() != s["target_successes"]:
            self.target.blockSignals(True)
            self.target.setValue(s["target_successes"])
            self.target.blockSignals(False)
        if key in ("", "codeword") and not self.codeword.hasFocus():
            self.codeword.setText(s["codeword"])
        if key in ("", "run_notes") and not self.notes.hasFocus():
            self.notes.setText(s["run_notes"])
            self.notes.setCursorPosition(0)

    # ---- state ----
    def refresh_setup(self):
        missing = self.ctl.missing_steps()
        self.banner.setVisible(bool(missing))
        if missing:
            self.banner_text.setText("<b>Setup isn't finished.</b> Still to do: " + ", ".join(missing) + ".")
        self.start_btn.setEnabled(not self.ctl.busy and not missing)

    def on_busy(self, busy, task):
        self.stop_btn.setEnabled(busy)
        self.start_btn.setEnabled(not busy and not self.ctl.missing_steps())
        self.target.setEnabled(not busy)
        self.codeword.setEnabled(not busy)
        self.notes.setEnabled(not busy)
        if busy and task == "run_loop":
            self.clock.start()
            self.live.set_placeholder("Waiting for the first screenshot...")
        else:
            self.clock.stop()
        if not busy:
            self.stepper.set_stage(None)
        self.show_stage()

    def show_stage(self):
        ses = self.ctl.session
        self.stepper.set_stage(ses.stage)
        if ses.current:
            n, run_id = ses.current
            where = STAGE_NAMES.get(ses.stage, "Starting")
            el = ses.stage_elapsed
            self.stage_lbl.setText(f"Attempt {n} · {run_id} · {where}" + (f" · {int(el)} s" if el is not None else ""))
        elif self.ctl.busy and self.ctl.task == "run_loop":
            self.stage_lbl.setText("Between attempts...")
        elif not self.ctl.busy:
            self.stage_lbl.setText("Press Start when RTC is ready. It waits 5 seconds before the first blast."
                                   if not ses.attempts else
                                   f"Last session: {ses.attempts} attempts, {ses.good} good.")

    def refresh(self):
        ses = self.ctl.session
        t = self.tiles
        t["attempts"].set(ses.attempts)
        t["good"].set(ses.good)
        t["review"].set(ses.review)
        t["thrown"].set(ses.thrown)
        rate = ses.success_rate
        t["rate"].set("—" if rate is None else f"{rate:.0%}")
        t["avg"].set(fmt_duration(ses.avg_seconds))
        eta = ses.eta_seconds
        t["eta"].set("—" if eta is None else f"~{fmt_duration(eta)}")
        self.bars.set_rows(ses.reasons.most_common())
        hint = ses.hint()
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint))
        th = style.theme()
        lines = []
        for r in ses.recent:
            icon, colour = OUTCOME[r["outcome"]]
            name = html.escape(r["run_id"])
            if r["kept"]:
                name = f'<a href="run:{html.escape(r["kept"])}" style="color:{th["accent"]}">{name}</a>'
            detail = html.escape(r["label"]) + (" · kept for review" if r["outcome"] == "review" else "")
            why = r["detail"]
            if "(" in why and why.endswith(")"):                 # e.g. the startup crash's exception
                inner = why[why.find("(") + 1:-1]
                detail += " · " + html.escape(inner if len(inner) < 90 else inner[:87] + "...")
            lines.append(f'<span style="color:{th[colour]}; font-weight:700">{icon}</span>&nbsp; '
                         f'<b>#{r["n"]}</b>&nbsp; {name}<br>'
                         f'<span style="color:{th["muted"]}">{detail} · {fmt_duration(r["seconds"])}</span>')
        self.recent.set_lines(lines)
        self.show_stage()
