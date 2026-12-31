"""Small dialogs used by the Runs page: Send world, and the list of corrupted files."""
import html
from pathlib import Path

from PySide6.QtWidgets import (QDialog, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QVBoxLayout)

import cs_library
import cs_paths
from studio import style
from studio.widgets import button, muted


class SendWorldDialog(QDialog):
    """Copy a run's world into the normal Minecraft launcher or a Prism instance."""

    def __init__(self, ctl, run, parent=None, appdata=None):
        super().__init__(parent)
        self.ctl, self.run = ctl, run
        self.custom = None
        self.setWindowTitle("Send world")
        self.resize(560, 470)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        title = QLabel(f"Send “{run.title}” to a game")
        title.setObjectName("CardTitle")
        lay.addWidget(title)
        lay.addWidget(muted("A copy of the world goes into that game's saves folder; this run stays as "
                            "it is. The terrain already made stays corrupted. New terrain is normal "
                            "unless that game uses this run's corrupted jar (Save jar...)."))
        self.dests = cs_library.destinations(appdata)
        self.list = QListWidget()
        for d in self.dests:
            item = QListWidgetItem(d.label + (f"   ·   Minecraft {d.version}" if d.version else ""))
            item.setToolTip(str(d.saves))
            self.list.addItem(item)
        if not self.dests:
            self.list.addItem("No Minecraft or Prism folders found here. Choose a folder below.")
            self.list.setEnabled(False)
        self.list.currentRowChanged.connect(self.on_pick)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        other = button("Choose another saves folder...")
        other.clicked.connect(self.choose)
        row.addWidget(other)
        row.addStretch(1)
        lay.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("World name"))
        self.name = QLineEdit(f"{run.title} (glitched)")
        row.addWidget(self.name, 1)
        lay.addLayout(row)
        self.note = QLabel()
        self.note.setWordWrap(True)
        lay.addWidget(self.note)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = button("Cancel")
        cancel.clicked.connect(self.reject)
        self.send = button("Send", "Primary")
        self.send.clicked.connect(self.do_send)
        row.addWidget(cancel)
        row.addWidget(self.send)
        lay.addLayout(row)
        if self.dests:
            self.list.setCurrentRow(0)
        self.on_pick(self.list.currentRow())

    def target(self):
        if self.custom:
            return self.custom, None
        row = self.list.currentRow()
        if 0 <= row < len(self.dests):
            return self.dests[row].saves, self.dests[row].version
        return None, None

    def on_pick(self, _row):
        saves, version = self.target()
        self.send.setEnabled(saves is not None)
        t = style.theme()
        made, there = cs_paths.version_key(self.run.version), cs_paths.version_key(version)
        if saves is None:
            text = ""
        elif not version or not made or not there or made == there:
            text = f'<span style="color:{t["muted"]}">Goes to {html.escape(str(saves))}</span>'
        elif there > made:
            text = (f'<span style="color:{t["warn"]}">This world was made with Minecraft {self.run.version}; '
                    f'that game runs {version}. Opening it there upgrades the copy, and the corrupted '
                    'terrain may be changed by the upgrade.</span>')
        else:
            text = (f'<span style="color:{t["danger"]}">This world was made with Minecraft {self.run.version}; '
                    f'that game runs the older {version}, which may refuse to open it.</span>')
        self.note.setText(text)

    def choose(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose a Minecraft saves folder", str(Path.home()))
        if folder:
            self.custom = Path(folder)
            self.list.clearSelection()
            self.on_pick(-1)

    def do_send(self):
        saves, _v = self.target()
        if saves is not None:
            self.ctl.send_world(self.run, saves, self.name.text())
            self.accept()


class ChangedFilesDialog(QDialog):
    """Every game file the blast changed, with readable names when Mojang's list is there."""

    def __init__(self, run, names, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Corrupted game files")
        self.resize(640, 560)
        mapping = cs_library.load_mappings(run.version)
        lay = QVBoxLayout(self)
        title = QLabel(f"{len(names)} game files changed in “{run.title}”")
        title.setObjectName("CardTitle")
        lay.addWidget(title)
        if mapping is None:
            lay.addWidget(muted("These are the game's scrambled file names. 'Get readable names' on the "
                                "Runs page fetches Mojang's list that turns them into real names."))
        groups = {}
        for n in names:
            readable = cs_library.readable(n, mapping)
            groups.setdefault(cs_library.area(readable) or "Other", []).append(readable)
        lines = []
        for area_name, items in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            lines.append(f"{area_name} ({len(items)})")
            lines.extend(f"    {x}" for x in sorted(items))
            lines.append("")
        text = QPlainTextEdit("\n".join(lines))
        text.setObjectName("Log")
        text.setReadOnly(True)
        lay.addWidget(text, 1)
        close = button("Close", "Primary")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        lay.addLayout(row)
        self.text = text
