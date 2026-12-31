"""Log page: everything the app and the worker reported, colour-coded."""
from datetime import datetime

from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QApplication, QHBoxLayout, QPlainTextEdit, QWidget

import cs_paths
from studio import style
from studio.widgets import button, open_path, page_header, page_layout

MAX_LINES = 5000


class LogPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.setObjectName("Page")
        self.ctl = ctl
        lay = page_layout(self)
        head = QHBoxLayout()
        head.addLayout(page_header("Log", "What the app did, newest at the bottom. Keeps the last "
                                          f"{MAX_LINES} messages."), 1)
        for text, fn in (("Copy all", self.copy), ("Clear", lambda: self.view.clear()),
                         ("Open worker log", lambda: open_path(cs_paths.WORK_DIR / "worker.log", self.ctl.say)),
                         ("Open game folder", lambda: open_path(cs_paths.MC_DIR, self.ctl.say))):
            b = button(text)
            b.clicked.connect(fn)
            head.addWidget(b)
        lay.addLayout(head)
        self.view = QPlainTextEdit()
        self.view.setObjectName("Log")
        self.view.setReadOnly(True)
        self.view.setMaximumBlockCount(MAX_LINES)
        self.view.setUndoRedoEnabled(False)
        lay.addWidget(self.view, 1)
        ctl.log_batch.connect(self.add)

    def add(self, lines):
        """Plain text with colour formats, inserted in one edit: far cheaper than HTML per line,
        so even a flood of messages costs the window only a few milliseconds."""
        t = style.theme()
        colour_on = self.ctl.s["appearance"].get("color_log", True)
        fmts = {}
        for key, colour in (("", t["text"]), ("ts", t["muted"]), ("ok", t["success"]),
                            ("warn", t["warn"]), ("bad", t["danger"])):
            f = QTextCharFormat()
            f.setForeground(QColor(colour))
            fmts[key] = f
        bar = self.view.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - 4
        stamp = f"[{datetime.now():%H:%M:%S}] "
        cur = QTextCursor(self.view.document())
        cur.movePosition(QTextCursor.End)
        cur.beginEditBlock()
        for text, level in lines[-MAX_LINES:]:
            if not self.view.document().isEmpty():
                cur.insertBlock()
            cur.insertText(stamp, fmts["ts"])
            cur.insertText(text, fmts[level if colour_on and level in fmts else ""])
        cur.endEditBlock()
        if at_end:
            bar.setValue(bar.maximum())

    def text(self):
        return self.view.toPlainText()

    def copy(self):
        QApplication.clipboard().setText(self.view.toPlainText())
