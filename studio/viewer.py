"""The viewer: one run's pictures as large as the window allows, with zoom, a filmstrip,
and the clean game's picture of the same moment side by side."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QListView, QListWidget,
                               QListWidgetItem, QVBoxLayout, QWidget)

import cs_library
from studio import style
from studio.widgets import button, muted

ZOOM_STEP = 1.25
MAX_SCALE = 16.0


class ZoomView(QWidget):
    """A picture you can zoom (wheel, + -) and drag. Zoomed in, Minecraft's pixels stay
    sharp squares instead of being blurred."""
    view_changed = Signal(object, float, float)     # scale (None = fit), centre x, centre y (0..1)

    def __init__(self, placeholder=""):
        super().__init__()
        self.pixmap = None
        self.placeholder = placeholder
        self.caption = ""
        self.scale = None
        self.cx = self.cy = 0.5
        self._drag = None
        self.setMinimumSize(200, 150)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.OpenHandCursor)

    def set_pixmap(self, pixmap, caption="", keep_view=False):
        self.pixmap = pixmap
        self.caption = caption
        if not keep_view:
            self.scale, self.cx, self.cy = None, 0.5, 0.5
        self.update()

    def set_placeholder(self, text):
        self.pixmap = None
        self.placeholder = text
        self.caption = ""
        self.update()

    def fit_scale(self):
        if not self.pixmap:
            return 1.0
        dpr = self.pixmap.devicePixelRatio()
        w, h = self.pixmap.width() / dpr, self.pixmap.height() / dpr
        return min(self.width() / max(1, w), self.height() / max(1, h))

    def current_scale(self):
        return self.fit_scale() if self.scale is None else self.scale

    def set_view(self, scale, cx, cy):
        self.scale, self.cx, self.cy = scale, cx, cy
        self.update()

    def changed(self):
        self.update()
        self.view_changed.emit(self.scale, self.cx, self.cy)

    def zoom(self, factor, anchor=None):
        if not self.pixmap:
            return
        old = self.current_scale()
        new = max(self.fit_scale(), min(MAX_SCALE, old * factor))
        if anchor is not None:            # keep the point under the mouse where it is
            img = self.to_image(anchor, old)
            self.scale = new
            dpr = self.pixmap.devicePixelRatio()
            w, h = self.pixmap.width() / dpr, self.pixmap.height() / dpr
            self.cx = (img.x() - (anchor.x() - self.width() / 2) / new) / w
            self.cy = (img.y() - (anchor.y() - self.height() / 2) / new) / h
        self.scale = None if abs(new - self.fit_scale()) < 1e-6 else new
        if self.scale is None:
            self.cx = self.cy = 0.5
        self.changed()

    def actual_size(self):
        self.scale = 1.0
        self.changed()

    def fit(self):
        self.scale, self.cx, self.cy = None, 0.5, 0.5
        self.changed()

    def to_image(self, pos, scale):
        dpr = self.pixmap.devicePixelRatio()
        w, h = self.pixmap.width() / dpr, self.pixmap.height() / dpr
        return QPointF(self.cx * w + (pos.x() - self.width() / 2) / scale,
                       self.cy * h + (pos.y() - self.height() / 2) / scale)

    def wheelEvent(self, e):
        self.zoom(ZOOM_STEP ** (e.angleDelta().y() / 120), e.position())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.pixmap:
            self._drag = (e.position(), self.cx, self.cy)
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self._drag and self.scale is not None:
            start, cx, cy = self._drag
            s = self.current_scale()
            dpr = self.pixmap.devicePixelRatio()
            self.cx = cx - (e.position().x() - start.x()) / s / (self.pixmap.width() / dpr)
            self.cy = cy - (e.position().y() - start.y()) / s / (self.pixmap.height() / dpr)
            self.changed()

    def mouseReleaseEvent(self, _e):
        self._drag = None
        self.setCursor(Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, e):
        if self.scale is None:
            self.zoom(2.0 / self.fit_scale() if self.fit_scale() < 2 else 2.0, e.position())
        else:
            self.fit()

    def paintEvent(self, _e):
        t = style.theme()
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0b0b0e"))
        if not self.pixmap:
            p.setPen(QColor(t["muted"]))
            p.drawText(QRectF(self.rect()).adjusted(24, 24, -24, -24), Qt.AlignCenter | Qt.TextWordWrap,
                       self.placeholder)
            p.end()
            return
        s = self.current_scale()
        dpr = self.pixmap.devicePixelRatio()
        w, h = self.pixmap.width() / dpr * s, self.pixmap.height() / dpr * s
        x = self.width() / 2 - self.cx * w
        y = self.height() / 2 - self.cy * h
        p.setRenderHint(QPainter.SmoothPixmapTransform, s < 2)
        p.drawPixmap(QRectF(x, y, w, h), self.pixmap, QRectF(self.pixmap.rect()))
        if self.caption:
            fm = p.fontMetrics()
            box = QRectF(12, self.height() - 40, fm.horizontalAdvance(self.caption) + 22, 28)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, self.caption)
        if self.scale is not None:
            p.setPen(QColor(255, 255, 255, 170))
            p.drawText(QRectF(0, 8, self.width() - 12, 20), Qt.AlignRight, f"{s * 100:.0f}%")
        p.end()


class ViewerDialog(QDialog):
    run_changed = Signal(str)

    def __init__(self, ctl, runs, index, parent=None):
        super().__init__(parent)
        self.ctl, self.runs, self.index = ctl, runs, index
        self.shot_i = 0
        self.token = 2_000_000_000
        self.strip_tokens = {}
        self.pending = {}
        self.setWindowTitle("Corruption Studio · pictures")
        self.setModal(True)
        if parent is not None:
            self.resize(parent.size())
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("CardTitle")
        top.addWidget(self.title)
        self.where = muted("", wrap=False)
        top.addWidget(self.where, 1)
        self.compare = QCheckBox("Side by side with the clean game")
        self.compare.toggled.connect(lambda _on: self.show_shot())
        top.addWidget(self.compare)
        for text, fn in (("Fit", lambda: self.left.fit()), ("100%", lambda: self.left.actual_size())):
            b = button(text)
            b.clicked.connect(fn)
            top.addWidget(b)
        close = button("Close", "Primary")
        close.clicked.connect(self.accept)
        top.addWidget(close)
        lay.addLayout(top)

        views = QHBoxLayout()
        views.setSpacing(8)
        self.left = ZoomView("Loading...")
        self.right = ZoomView("")
        self.right.setVisible(False)
        self.left.view_changed.connect(lambda s, x, y: self.right.set_view(s, x, y))
        self.right.view_changed.connect(lambda s, x, y: self.left.set_view(s, x, y))
        views.addWidget(self.left, 1)
        views.addWidget(self.right, 1)
        lay.addLayout(views, 1)

        self.strip = QListWidget()
        self.strip.setViewMode(QListView.IconMode)
        self.strip.setFlow(QListView.LeftToRight)
        self.strip.setWrapping(False)
        self.strip.setMovement(QListView.Static)
        self.strip.setIconSize(QSize(144, 81))
        self.strip.setGridSize(QSize(156, 92))
        self.strip.setSpacing(4)
        self.strip.setFixedHeight(112)
        self.strip.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.strip.currentRowChanged.connect(self.on_strip)
        lay.addWidget(self.strip)
        lay.addWidget(muted("←  →  pictures   ·   ↑  ↓  runs   ·   scroll to zoom, drag to move, double-click "
                            "to zoom in or fit   ·   C side by side   ·   F11 full screen   ·   Esc close",
                            wrap=False))
        ctl.image_loaded.connect(self.on_image)
        self.show_run()

    @property
    def run(self):
        return self.runs[self.index]

    # ---- runs and pictures ----
    def show_run(self):
        run = self.run
        self.title.setText(run.title)
        when = run.when.strftime("%d %b %Y, %H:%M") if run.when else ""
        self.where.setText(f"   {run.run_id} · {when} · Minecraft {run.version}"
                           f"   ·   run {self.index + 1} of {len(self.runs)}")
        template = run.template_world or self.ctl.s["template_world"]
        self.reference = cs_library.reference_shots(template, run.version)
        self.compare.setEnabled(bool(self.reference))
        self.compare.setToolTip("" if self.reference else
                                "No clean pictures of this world yet: use 'Clean reference...' on the Runs page.")
        self.strip.blockSignals(True)
        self.strip.clear()
        self.strip_tokens = {}
        for i, shot in enumerate(run.shots):
            item = QListWidgetItem()
            item.setToolTip(cs_library.shot_label(shot))
            item.setSizeHint(QSize(150, 86))      # fixed: pictures arrive a moment later
            self.strip.addItem(item)
            self.token += 1
            self.strip_tokens[self.token] = i
            self.ctl.load_image(shot, self.token)
        names = [p.name for p in run.shots]
        cover = self.ctl.covers.get(run.name)
        start = names.index(cover) if cover in names else next(
            (i for i, p in enumerate(run.shots) if not p.name.startswith("proof")), 0)
        self.strip.setCurrentRow(start)
        self.strip.blockSignals(False)
        self.shot_i = start
        self.left.set_pixmap(None)
        self.show_shot(reset=True)
        self.run_changed.emit(run.name)

    def on_strip(self, row):
        if 0 <= row < len(self.run.shots) and row != self.shot_i:
            self.shot_i = row
            self.show_shot()

    def show_shot(self, reset=False):
        run = self.run
        if not run.shots:
            self.left.set_placeholder("This run has no pictures.")
            return
        shot = run.shots[self.shot_i]
        self.token += 1
        self.pending = {self.token: ("left", shot, reset)}
        self.ctl.load_image(shot, self.token)
        on = self.compare.isChecked() and self.compare.isEnabled()
        self.right.setVisible(on)
        if on:
            ref = self.reference.get(shot.name)
            if ref is None:
                self.right.set_placeholder("The clean pictures have no match for this one "
                                           "(proof shots and extra pictures have none).")
            else:
                self.token += 1
                self.pending[self.token] = ("right", ref, reset)
                self.ctl.load_image(ref, self.token)

    def on_image(self, path, image, token):
        if token in self.strip_tokens and image is not None:
            row = self.strip_tokens.pop(token)
            if row < self.strip.count():
                self.strip.item(row).setIcon(QIcon(QPixmap.fromImage(
                    image.scaled(288, 162, Qt.KeepAspectRatio, Qt.SmoothTransformation))))
            return
        if token not in self.pending:
            return
        side, shot, reset = self.pending.pop(token)
        view = self.left if side == "left" else self.right
        if image is None:
            view.set_placeholder("Couldn't open this picture.")
            return
        label = cs_library.shot_label(shot)
        caption = (f"{self.shot_i + 1} / {len(self.run.shots)} · {label}" if side == "left"
                   else "Clean game · same moment")
        view.set_pixmap(QPixmap.fromImage(image), caption, keep_view=not reset)
        if side == "right":
            view.set_view(self.left.scale, self.left.cx, self.left.cy)

    def step_shot(self, d):
        if len(self.run.shots) > 1:
            self.strip.setCurrentRow((self.shot_i + d) % len(self.run.shots))

    def step_run(self, d):
        i = self.index + d
        if 0 <= i < len(self.runs):
            self.index = i
            self.show_run()

    def keyPressEvent(self, e):
        k = e.key()
        if k in (Qt.Key_Right, Qt.Key_D):
            self.step_shot(1)
        elif k in (Qt.Key_Left, Qt.Key_A):
            self.step_shot(-1)
        elif k in (Qt.Key_Down, Qt.Key_PageDown):
            self.step_run(1)
        elif k in (Qt.Key_Up, Qt.Key_PageUp):
            self.step_run(-1)
        elif k in (Qt.Key_Plus, Qt.Key_Equal):
            self.left.zoom(ZOOM_STEP)
        elif k == Qt.Key_Minus:
            self.left.zoom(1 / ZOOM_STEP)
        elif k == Qt.Key_0:
            self.left.fit()
        elif k == Qt.Key_C and self.compare.isEnabled():
            self.compare.toggle()
        elif k == Qt.Key_F11:
            self.showNormal() if self.isFullScreen() else self.showFullScreen()
        else:
            super().keyPressEvent(e)
