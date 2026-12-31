"""Small building blocks shared by the pages."""
from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
                               QVBoxLayout, QWidget)

import os

from studio import style
from studio.session import STAGES


def open_path(path, say=None):
    """Open a folder or file in Windows. say(text, level) reports it if that fails."""
    try:
        os.startfile(str(path))
    except OSError as e:
        if say:
            say(f"Couldn't open {path}: {e}", "warn")


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def muted(text="", wrap=True):
    lbl = QLabel(text)
    lbl.setObjectName("Muted")
    lbl.setWordWrap(wrap)
    return lbl


def button(text, kind=None, big=False, tip=None):
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    if big:
        b.setProperty("big", True)
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.PointingHandCursor)
    return b


def page_header(title, subtitle=""):
    box = QVBoxLayout()
    box.setSpacing(2)
    t = QLabel(title)
    t.setObjectName("PageTitle")
    box.addWidget(t)
    if subtitle:
        box.addWidget(muted(subtitle))
    return box


def page_layout(widget):
    lay = QVBoxLayout(widget)
    lay.setContentsMargins(26, 20, 26, 20)
    lay.setSpacing(14)
    return lay


class Card(QFrame):
    def __init__(self, title=None, subtitle=None):
        super().__init__()
        self.setObjectName("Card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 16)
        self.body.setSpacing(10)
        self.header = QHBoxLayout()
        self.header.setSpacing(10)
        if title:
            self.title = QLabel(title)
            self.title.setObjectName("CardTitle")
            self.header.addWidget(self.title)
            self.header.addStretch(1)
            self.body.addLayout(self.header)
        if subtitle:
            self.subtitle = muted(subtitle)
            self.body.addWidget(self.subtitle)


class Chip(QLabel):
    KINDS = {"ok": "ChipOk", "todo": "ChipTodo", "info": "ChipInfo", "bad": "ChipBad"}

    def __init__(self, kind="info", text=""):
        super().__init__(text)
        self.set(kind, text)

    def set(self, kind, text):
        self.setText(text)
        if self.objectName() != self.KINDS[kind]:
            self.setObjectName(self.KINDS[kind])
            repolish(self)


class Tile(QFrame):
    def __init__(self, caption):
        super().__init__()
        self.setObjectName("Tile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(0)
        self.value = QLabel("0")
        self.value.setObjectName("TileValue")
        self.caption = QLabel(caption)
        self.caption.setObjectName("TileCaption")
        lay.addWidget(self.value)
        lay.addWidget(self.caption)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set(self, value, tip=None):
        self.value.setText(str(value))
        if tip is not None:
            self.setToolTip(tip)


class StageStepper(QWidget):
    """Blast -> Launch -> Load world -> Capture -> Save, with the current step lit."""

    def __init__(self):
        super().__init__()
        self.current = None
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def sizeHint(self):
        return QSize(520, 64)

    def set_stage(self, key):
        if key != self.current:
            self.current = key
            self.update()

    def paintEvent(self, _e):
        t = style.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        keys = [k for k, _ in STAGES]
        idx = keys.index(self.current) if self.current in keys else -1
        n, r, m = len(STAGES), 13, 46
        w = self.width()
        xs = [m + i * (w - 2 * m) / (n - 1) for i in range(n)]
        y = 18
        for i in range(n - 1):
            done = i < idx
            p.setPen(QPen(QColor(t["success"] if done else t["border"]), 3))
            p.drawLine(int(xs[i] + r + 3), y, int(xs[i + 1] - r - 3), y)
        f = QFont(self.font())
        for i, (key, name) in enumerate(STAGES):
            rect = QRectF(xs[i] - r, y - r, 2 * r, 2 * r)
            if i < idx:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(t["success"]))
                p.drawEllipse(rect)
                fg, mark = "#ffffff" if t["dark"] is False else t["bg"], "✓"
            elif i == idx:
                p.setPen(QPen(QColor(t["accent"]), 3))
                p.setBrush(QColor(t["accent"]))
                p.drawEllipse(rect.adjusted(-3, -3, 3, 3))
                fg, mark = t["accent_fg"], str(i + 1)
            else:
                p.setPen(QPen(QColor(t["border"]), 2))
                p.setBrush(QColor(t["surface"]))
                p.drawEllipse(rect)
                fg, mark = t["muted"], str(i + 1)
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(fg))
            p.drawText(rect, Qt.AlignCenter, mark)
            f.setBold(i == idx)
            p.setFont(f)
            p.setPen(QColor(t["text"] if i <= idx else t["muted"]))
            p.drawText(QRectF(xs[i] - 60, y + r + 6, 120, 22), Qt.AlignHCenter | Qt.AlignTop, name)
        p.end()


class ImageView(QWidget):
    """Shows one picture scaled to fit (never stretched), or a message when there is none."""
    clicked = Signal()

    def __init__(self, placeholder=""):
        super().__init__()
        self.placeholder = placeholder
        self.caption = ""
        self.pixmap = None
        self._scaled = None
        self.setMinimumSize(200, 120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_image(self, image, caption=""):
        self.pixmap = QPixmap.fromImage(image) if image is not None and not image.isNull() else None
        self._scaled = None
        self.caption = caption
        self.update()

    def set_placeholder(self, text):
        self.placeholder = text
        self.pixmap = self._scaled = None
        self.caption = ""
        self.update()

    def mouseReleaseEvent(self, _e):
        self.clicked.emit()

    def paintEvent(self, _e):
        t = style.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        area = QRectF(self.rect())
        clip = QPainterPath()
        clip.addRoundedRect(area, 10, 10)
        p.fillPath(clip, QColor(t["input"]))
        if self.pixmap is None:
            p.setPen(QColor(t["muted"]))
            p.drawText(area.adjusted(20, 20, -20, -20), Qt.AlignCenter | Qt.TextWordWrap, self.placeholder)
            p.end()
            return
        size = self.pixmap.size().scaled(self.size(), Qt.KeepAspectRatio)
        if self._scaled is None or self._scaled.size() != size:
            self._scaled = self.pixmap.scaled(size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        x = (self.width() - size.width()) / 2
        y = (self.height() - size.height()) / 2
        p.setClipPath(clip)
        p.drawPixmap(int(x), int(y), self._scaled)
        if self.caption:
            fm = p.fontMetrics()
            w = fm.horizontalAdvance(self.caption) + 20
            box = QRectF(x + 10, y + size.height() - 34, w, 24)
            path = QPainterPath()
            path.addRoundedRect(box, 6, 6)
            p.fillPath(path, QColor(0, 0, 0, 160))
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, self.caption)
        p.end()


class BarList(QWidget):
    """Rows of  label ---- bar ---- count."""

    def __init__(self, empty=""):
        super().__init__()
        self.rows = []
        self.empty = empty
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_rows(self, rows):
        self.rows = list(rows)
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        return QSize(260, max(28, 28 * len(self.rows)))

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, _e):
        t = style.theme()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if not self.rows:
            p.setPen(QColor(t["muted"]))
            p.drawText(self.rect(), Qt.AlignLeft | Qt.AlignVCenter, self.empty)
            p.end()
            return
        top = max(c for _, c in self.rows) or 1
        fm = p.fontMetrics()
        label_w = min(self.width() // 2, max(fm.horizontalAdvance(lbl) for lbl, _ in self.rows) + 12)
        count_w = fm.horizontalAdvance("0000") + 8
        bar_w = max(20, self.width() - label_w - count_w)
        for i, (label, count) in enumerate(self.rows):
            y = i * 28
            p.setPen(QColor(t["text"]))
            p.drawText(QRectF(0, y, label_w, 26), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(label, Qt.ElideRight, label_w - 8))
            track = QRectF(label_w, y + 9, bar_w - 8, 8)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["surface2"]))
            p.drawRoundedRect(track, 4, 4)
            fill = QRectF(track.x(), track.y(), max(8.0, track.width() * count / top), 8)
            p.setBrush(QColor(t["danger"] if label != "Crashed in the world" else t["warn"]))
            p.drawRoundedRect(fill, 4, 4)
            p.setPen(QColor(t["text"]))
            p.drawText(QRectF(self.width() - count_w, y, count_w, 26), Qt.AlignRight | Qt.AlignVCenter,
                       str(count))
        p.end()


class LabelList(QScrollArea):
    """A scrollable column of rich-text lines (links are reported by linkActivated)."""
    linkActivated = Signal(str)

    def __init__(self, empty=""):
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.inner = QWidget()
        self.lay = QVBoxLayout(self.inner)
        self.lay.setContentsMargins(0, 0, 4, 0)
        self.lay.setSpacing(6)
        self.lay.addStretch(1)
        self.setWidget(self.inner)
        self.empty = empty
        self.set_lines([])

    def set_lines(self, lines):
        while self.lay.count() > 1:
            item = self.lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for html in (lines or [f"<span>{self.empty}</span>"]):
            lbl = QLabel(html)
            lbl.setTextFormat(Qt.RichText)
            lbl.setWordWrap(True)
            lbl.linkActivated.connect(self.linkActivated)
            if not lines:
                lbl.setObjectName("Muted")
            self.lay.insertWidget(self.lay.count() - 1, lbl)
