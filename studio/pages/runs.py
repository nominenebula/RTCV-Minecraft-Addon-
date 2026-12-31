"""Runs page: a gallery of every kept run, with search, filters and sorting, and a details
panel (title, star, notes, what crashed, what was corrupted, and every action)."""
import html
from pathlib import Path

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QComboBox, QFileDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem,
                               QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSplitter, QStackedWidget, QStyle, QStyledItemDelegate, QWidget)

import cs_common
import cs_library
import cs_paths
from studio import style
from studio.widgets import Card, ImageView, button, muted, open_path, page_header, page_layout

CARD_W, THUMB_H, TEXT_H = 256, 144, 58
SORTS = ["Newest first", "Oldest first", "Starred first", "Most files changed", "Most different from clean"]
FILTERS = ["All", "Good", "For review", "★ Starred"]


class CardDelegate(QStyledItemDelegate):
    """Draws one run as a card: picture, star, review badge, title and a line of facts."""

    def __init__(self, page):
        super().__init__(page)
        self.page = page

    def sizeHint(self, _option, _index):
        return QSize(CARD_W, THUMB_H + TEXT_H + 12)

    def paint(self, p, option, index):
        run = self.page.by_name.get(index.data(Qt.UserRole))
        if run is None:
            return
        t = style.theme()
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        r = QRectF(option.rect).adjusted(6, 6, -6, -6)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        card = QPainterPath()
        card.addRoundedRect(r, 10, 10)
        p.fillPath(card, QColor(t["surface"] if not hover or selected else t["hover"]))
        pic = QRectF(r.x(), r.y(), r.width(), THUMB_H)
        p.setClipPath(card)
        pm = self.page.thumb_for(run.name, pic.size().toSize())
        if pm is not None:
            p.drawPixmap(pic.topLeft(), pm, QRectF(0, 0, pm.width(), pm.height()))
        else:
            p.fillRect(pic, QColor(t["surface2"]))
            p.setPen(QColor(t["muted"]))
            p.drawText(pic, Qt.AlignCenter, "no pictures" if run.cover is None else "…")
        p.setClipping(False)
        f = p.font()
        if run.starred:
            badge = QRectF(r.x() + 8, r.y() + 8, 26, 26)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(t["accent"]))
            p.drawEllipse(badge)
            p.setPen(QColor(t["accent_fg"]))
            p.drawText(badge, Qt.AlignCenter, "★")
        if run.review:
            f.setBold(True)
            f.setPointSizeF(max(7.0, f.pointSizeF() - 1.5))
            p.setFont(f)
            w = p.fontMetrics().horizontalAdvance("REVIEW") + 16
            chip = QRectF(r.right() - w - 8, r.y() + 10, w, 20)
            path = QPainterPath()
            path.addRoundedRect(chip, 10, 10)
            p.fillPath(path, QColor(t["warn"]))
            p.setPen(QColor("#000000"))
            p.drawText(chip, Qt.AlignCenter, "REVIEW")
        f = option.font
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(t["text"]))
        fm = p.fontMetrics()
        text_x, text_w = r.x() + 12, r.width() - 24
        p.drawText(QRectF(text_x, pic.bottom() + 8, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(run.title, Qt.ElideRight, int(text_w)))
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(t["muted"]))
        bits = [run.when.strftime("%d %b, %H:%M") if run.when else run.name[:16], run.version]
        facts = self.page.ctl.facts.get(run.name) or {}
        if facts.get("changed_count") is not None:
            bits.append(f"{facts['changed_count']} changed")
        sub = "  ·  ".join(bits)
        p.drawText(QRectF(text_x, pic.bottom() + 28, text_w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(sub, Qt.ElideRight, int(text_w)))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(t["accent"]), 2.5) if selected else QPen(QColor(t["border"]), 1))
        p.drawPath(card)
        p.restore()


class RunsPage(QWidget):
    def __init__(self, ctl):
        super().__init__()
        self.setObjectName("Page")
        self.ctl = ctl
        self.runs, self.by_name = [], {}
        self.thumbs, self._scaled = {}, {}
        self.token = 0
        self.select_after_load = None
        self.viewer = None
        lay = page_layout(self)

        head = QHBoxLayout()
        head.addLayout(page_header("Runs", "Every run you kept. Double-click to look closer."), 1)
        self.summary = muted("", wrap=False)
        head.addWidget(self.summary, 0, Qt.AlignBottom)
        self.shrink_btn = button("Shrink old runs")
        self.shrink_btn.clicked.connect(self.shrink)
        self.shrink_btn.setVisible(False)
        head.addWidget(self.shrink_btn, 0, Qt.AlignBottom)
        self.ref_btn = button("Clean reference...")
        self.ref_btn.setToolTip("Pictures of your template world in the normal game, so the viewer can "
                                "show each run side by side with what it should look like.")
        self.ref_btn.clicked.connect(self.reference)
        head.addWidget(self.ref_btn, 0, Qt.AlignBottom)
        folder = button("Open folder")
        folder.setToolTip(str(cs_paths.ARCHIVE_DIR))
        folder.clicked.connect(lambda: open_path(cs_paths.ARCHIVE_DIR, self.ctl.say))
        head.addWidget(folder, 0, Qt.AlignBottom)
        lay.addLayout(head)
        self.task_bar = QProgressBar()
        self.task_bar.setVisible(False)
        lay.addWidget(self.task_bar)

        bar = QHBoxLayout()            # search, session, sort
        bar.setSpacing(8)
        chips = QHBoxLayout()          # filters, and how many are shown
        chips.setSpacing(8)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search names, notes and codewords")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(240)
        self._search_timer = QTimer(self, singleShot=True, interval=150)
        self._search_timer.timeout.connect(self.apply_filter)
        self.search.textChanged.connect(lambda _t: self._search_timer.start())
        bar.addWidget(self.search, 1)
        self.filter_group = QButtonGroup(self)
        for i, name in enumerate(FILTERS):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setProperty("seg", True)
            b.setCursor(Qt.PointingHandCursor)
            self.filter_group.addButton(b, i)
            chips.addWidget(b)
        self.filter_group.button(0).setChecked(True)
        self.filter_group.idClicked.connect(lambda _i: self.apply_filter())
        self.session = QComboBox()
        self.session.setMinimumWidth(170)
        self.session.activated.connect(lambda _i: self.apply_filter())
        bar.addWidget(self.session)
        self.sort = QComboBox()
        self.sort.addItems(SORTS)
        self.sort.setMinimumWidth(200)
        self.sort.activated.connect(lambda _i: self.resort())
        bar.addWidget(self.sort)
        lay.addLayout(bar)
        chips.addSpacing(8)
        self.empty_lbl = muted("", wrap=False)
        chips.addWidget(self.empty_lbl)
        chips.addStretch(1)
        lay.addLayout(chips)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        self.list = QListWidget()
        self.list.setObjectName("Gallery")
        self.list.setViewMode(QListView.IconMode)
        self.list.setResizeMode(QListView.Adjust)
        self.list.setMovement(QListView.Static)
        self.list.setUniformItemSizes(True)
        self.list.setGridSize(QSize(CARD_W, THUMB_H + TEXT_H + 12))
        self.list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.verticalScrollBar().setSingleStep(24)
        self.list.setMouseTracking(True)
        self.list.setItemDelegate(CardDelegate(self))
        self.list.itemSelectionChanged.connect(self.on_select)
        self.list.itemDoubleClicked.connect(lambda _i: self.open_viewer())
        split.addWidget(self.list)
        split.addWidget(self.build_details())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 0)
        split.setSizes([700, 380])
        lay.addWidget(split, 1)

        QShortcut(QKeySequence(QKeySequence.Delete), self.list, self.delete)
        QShortcut(QKeySequence(Qt.Key_Return), self.list, self.open_viewer)
        QShortcut(QKeySequence("S"), self.list, self.toggle_star)
        ctl.runs_loaded.connect(self.populate)
        ctl.image_loaded.connect(self.on_image)
        ctl.thumb_ready.connect(self.on_thumb)
        ctl.facts_ready.connect(self.on_facts)
        ctl.selection_measured.connect(self.on_measured)
        ctl.archive_measured.connect(self.on_archive)
        ctl.run_updated.connect(self.on_updated)
        ctl.busy_changed.connect(self.on_busy)
        ctl.progress.connect(self.on_progress)
        ctl.mappings_ready.connect(lambda *_: self.on_select())
        self.on_select()

    # ------------------------------------------------------------ details panel
    def build_details(self):
        self.details = QStackedWidget()
        self.details.setMinimumWidth(320)
        self.details.setMaximumWidth(460)
        empty = Card()
        self.empty_text = muted("Select a run to see it here.")
        self.empty_text.setAlignment(Qt.AlignCenter)
        empty.body.addStretch(1)
        empty.body.addWidget(self.empty_text)
        empty.body.addStretch(1)
        self.details.addWidget(empty)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        one = Card()
        scroll.setWidget(one)
        self.cover = ImageView("")
        self.cover.setFixedHeight(200)
        self.cover.setCursor(Qt.PointingHandCursor)
        self.cover.setToolTip("Look closer (Enter)")
        self.cover.clicked.connect(self.open_viewer)
        one.body.addWidget(self.cover)
        row = QHBoxLayout()
        self.title = QLineEdit()
        self.title.setObjectName("TitleEdit")
        self.title.setPlaceholderText("Give this run a name")
        self.title.editingFinished.connect(self.save_title)
        row.addWidget(self.title, 1)
        self.star = button("☆")
        self.star.setObjectName("Star")
        self.star.setToolTip("Star this run (S)")
        self.star.setFixedWidth(44)
        self.star.clicked.connect(self.toggle_star)
        row.addWidget(self.star)
        one.body.addLayout(row)
        self.meta = muted("")
        one.body.addWidget(self.meta)
        self.state = QLabel()
        self.state.setWordWrap(True)
        self.state.setTextFormat(Qt.RichText)
        self.state.linkActivated.connect(self.on_state_link)
        one.body.addWidget(self.state)
        self.changed = QLabel()
        self.changed.setWordWrap(True)
        self.changed.setTextFormat(Qt.RichText)
        self.changed.linkActivated.connect(self.on_changed_link)
        one.body.addWidget(self.changed)
        self.notes = QPlainTextEdit()
        self.notes.setObjectName("Notes")
        self.notes.setPlaceholderText("Notes about this run")
        self.notes.setFixedHeight(76)
        self._notes_timer = QTimer(self, singleShot=True, interval=800)
        self._notes_timer.timeout.connect(self.save_notes)
        self.notes.textChanged.connect(lambda: self._notes_timer.start())
        one.body.addWidget(self.notes)
        grid = QGridLayout()
        grid.setSpacing(8)
        self.play_c = button("▶  Play corrupted", "Primary",
                             tip="Play this world in the exact corrupted game that made it.\n"
                                 "What you do is saved into the run, and the next Play carries on.")
        self.play_n = button("▶  Play clean", tip="Play this corrupted world in the normal, uncorrupted game.\n"
                                                  "What you do is saved into the run, and the next Play carries on.")
        self.view_btn = button("Look closer", tip="All pictures, zoom, and side by side with the clean game.")
        self.send_btn = button("Send world...", tip="Copy this world into your normal Minecraft or a Prism instance.")
        self.jar_btn = button("Save jar...", tip="Save the corrupted game jar, e.g. to use in Prism.")
        self.open_btn = button("Open folder")
        self.del_btn = button("Delete", "Danger")
        self.play_c.clicked.connect(lambda: self.play(True))
        self.play_n.clicked.connect(lambda: self.play(False))
        self.view_btn.clicked.connect(self.open_viewer)
        self.send_btn.clicked.connect(self.send_world)
        self.jar_btn.clicked.connect(self.save_jar)
        self.open_btn.clicked.connect(lambda: self.current() and open_path(self.current().path, self.ctl.say))
        self.del_btn.clicked.connect(self.delete)
        for i, b in enumerate((self.play_c, self.play_n, self.view_btn, self.send_btn, self.jar_btn, self.open_btn)):
            grid.addWidget(b, i // 2, i % 2)
        grid.addWidget(self.del_btn, 3, 0, 1, 2)
        one.body.addLayout(grid)
        one.body.addStretch(1)
        self.details.addWidget(scroll)

        many = Card()
        self.many_text = QLabel()
        self.many_text.setObjectName("CardTitle")
        self.many_text.setWordWrap(True)
        many.body.addWidget(self.many_text)
        self.many_size = muted("")
        many.body.addWidget(self.many_size)
        self.star_all = button("★  Star them")
        self.star_all.clicked.connect(lambda: self.star_selected(True))
        self.unstar_all = button("☆  Unstar them")
        self.unstar_all.clicked.connect(lambda: self.star_selected(False))
        self.del_many = button("Delete", "Danger")
        self.del_many.clicked.connect(self.delete)
        for b in (self.star_all, self.unstar_all, self.del_many):
            many.body.addWidget(b)
        many.body.addStretch(1)
        self.details.addWidget(many)
        return self.details

    # ------------------------------------------------------------ list
    def populate(self, runs):
        keep = {r.name for r in self.selected()}
        if self.select_after_load:
            keep, self.select_after_load = {self.select_after_load}, None
        self.runs = runs
        self.by_name = {r.name: r for r in runs}
        current = self.session.currentData()
        self.session.blockSignals(True)
        self.session.clear()
        self.session.addItem("All sessions", None)
        counts = {}
        for r in runs:
            counts[r.codeword] = counts.get(r.codeword, 0) + 1
        for word in dict.fromkeys(r.codeword for r in runs):
            self.session.addItem(f"{word}  ({counts[word]})", word)
        i = self.session.findData(current)
        self.session.setCurrentIndex(max(0, i))
        self.session.blockSignals(False)
        self.resort(keep)
        good = sum(1 for r in runs if not r.review)
        self.summary.setText(f"{len(runs)} runs · {good} good · {len(runs) - good} for review")

    def sort_key(self):
        mode = self.sort.currentText()
        facts = self.ctl.facts
        if mode == "Oldest first":
            return lambda r: r.name, False
        if mode == "Starred first":
            return lambda r: (r.starred, r.name), True
        if mode == "Most files changed":
            return lambda r: ((facts.get(r.name) or {}).get("changed_count") or -1, r.name), True
        if mode == "Most different from clean":
            return lambda r: ((facts.get(r.name) or {}).get("diff") or -1, r.name), True
        return lambda r: r.name, True

    def resort(self, keep=None):
        keep = {r.name for r in self.selected()} if keep is None else keep
        key, rev = self.sort_key()
        self.list.blockSignals(True)
        self.list.clear()
        for r in sorted(self.runs, key=key, reverse=rev):
            item = QListWidgetItem()
            item.setData(Qt.UserRole, r.name)
            item.setToolTip(f"{r.title}\n{r.name}")
            self.list.addItem(item)
            if r.name in keep:
                item.setSelected(True)
        self.list.blockSignals(False)
        self.apply_filter()

    def visible(self, run):
        f = self.filter_group.checkedId()
        if f == 1 and run.review or f == 2 and not run.review or f == 3 and not run.starred:
            return False
        word = self.session.currentData()
        if word and run.codeword != word:
            return False
        q = self.search.text().strip().lower()
        return not q or q in " ".join((run.title, run.run_id, run.notes, run.codeword)).lower()

    def apply_filter(self):
        shown = 0
        for i in range(self.list.count()):
            item = self.list.item(i)
            run = self.by_name.get(item.data(Qt.UserRole))
            hide = run is None or not self.visible(run)
            item.setHidden(hide)
            if hide and item.isSelected():
                item.setSelected(False)
            shown += not hide
        if not self.list.selectedItems():
            first = next((self.list.item(i) for i in range(self.list.count())
                          if not self.list.item(i).isHidden()), None)
            if first:
                first.setSelected(True)
                self.list.setCurrentItem(first)
        self.empty_lbl.setText("" if shown == len(self.runs) else
                               f"Showing {shown} of {len(self.runs)} runs." if shown else
                               "No runs match. Clear the search or pick another filter.")
        self.empty_lbl.setVisible(shown != len(self.runs))
        self.on_select()

    def show_run(self, name):
        """Select a run by folder name (used by the Run page's links)."""
        if name not in self.by_name:
            self.select_after_load = name
            self.ctl.reload_runs()
            return
        self.filter_group.button(0).setChecked(True)
        self.session.setCurrentIndex(0)
        self.search.clear()
        self.apply_filter()
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.UserRole) == name:
                self.list.clearSelection()
                item.setSelected(True)
                self.list.setCurrentItem(item)
                self.list.scrollToItem(item)
                return

    def selected(self):
        return [self.by_name[i.data(Qt.UserRole)] for i in self.list.selectedItems()
                if i.data(Qt.UserRole) in self.by_name]

    def current(self):
        sel = self.selected()
        return sel[0] if len(sel) == 1 else None

    # ------------------------------------------------------------ pictures
    def thumb_for(self, name, size):
        img = self.thumbs.get(name)
        if img is None:
            return None
        dpr = self.devicePixelRatioF()
        key = (name, size.width(), size.height(), dpr)
        pm = self._scaled.get(key)
        if pm is None:
            target = QSize(int(size.width() * dpr), int(size.height() * dpr))
            scaled = QPixmap.fromImage(img).scaled(target, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            x = (scaled.width() - target.width()) // 2
            y = (scaled.height() - target.height()) // 2
            pm = scaled.copy(x, y, target.width(), target.height())
            pm.setDevicePixelRatio(dpr)
            self._scaled[key] = pm
        return pm

    def on_thumb(self, name, image):
        self.thumbs[name] = image
        self._scaled = {k: v for k, v in self._scaled.items() if k[0] != name}
        self.list.viewport().update()
        cur = self.current()
        if cur and cur.name == name:          # show the chosen cover, full size
            if self.cover.pixmap is None:
                self.cover.set_image(image)
            self.ctl.load_image(self.cover_of(cur), self.token)

    def on_facts(self, name, _facts):
        self.list.viewport().update()
        cur = self.current()
        if cur and cur.name == name:
            self.show_details(cur, keep_text=True)

    def on_image(self, path, image, token):
        if token == self.token and image is not None:
            self.cover.set_image(image)

    # ------------------------------------------------------------ selection
    def on_select(self):
        sel = self.selected()
        self.token += 1
        if len(sel) == 1:
            self.details.setCurrentIndex(1)
            self.show_details(sel[0])
        elif sel:
            self.details.setCurrentIndex(2)
            self.many_text.setText(f"{len(sel)} runs selected")
            self.many_size.setText("Measuring...")
            self.del_many.setText(f"Delete {len(sel)} runs")
            self.ctl.measure([r.path for r in sel], self.token)
        else:
            self.details.setCurrentIndex(0)
            self.empty_text.setText("No runs kept yet. Press Start on the Run page." if not self.runs
                                    else "Select a run to see it here.")
        self.update_buttons()

    def show_details(self, run, keep_text=False):
        t = style.theme()
        if not keep_text:
            self.title.setText(run.info.get("title") or "")
            self.title.setPlaceholderText(run.run_id)
            self.notes.blockSignals(True)
            self.notes.setPlainText(run.notes)
            self.notes.blockSignals(False)
            if run.name in self.thumbs:
                self.cover.set_image(self.thumbs[run.name])
            else:
                self.cover.set_placeholder("No pictures" if run.cover is None else "")
            cover = self.cover_of(run)
            if cover is not None:
                self.ctl.load_image(cover, self.token)
        self.star.setText("★" if run.starred else "☆")
        when = run.when.strftime("%d %b %Y, %H:%M") if run.when else "?"
        self.meta.setText(f"{run.run_id}  ·  {when}  ·  Minecraft {run.version}  ·  "
                          f"{len(run.shots)} picture{'s' if len(run.shots) != 1 else ''}")
        facts = self.ctl.facts.get(run.name) or {}
        lines = []
        if run.review:
            crash = facts.get("crash")
            what = ("Crashed after reaching the world" if run.crashed else "No usable pictures")
            lines.append(f'<span style="color:{t["warn"]}">⚠ {what}. Kept for review, not counted as '
                         'good.</span>')
            if crash:
                lines.append(f'<span style="color:{t["muted"]}">What happened:</span> {html.escape(crash)}')
        if run.verified:
            extra = " (also confirmed on the running game)" if run.double_checked else ""
            lines.append(f'<span style="color:{t["success"]}">✔ Made with the corrupted jar, not the '
                         f'clean one{extra}.</span>')
        if not run.playable_corrupted:
            lines.append(f'<span style="color:{t["muted"]}">The corruption wasn\'t kept, so this run can '
                         'only be played clean.</span>')
        if run.played:
            last = run.last_played.strftime(" (last %d %b, %H:%M)") if run.last_played else ""
            lines.append(f'<span style="color:{t["muted"]}">This world has been played since the run made '
                         f'it{last}; Play carries on from there.</span> '
                         f'<a href="restore" style="color:{t["accent"]}">Put back the original</a>')
        self.state.setText("<br>".join(lines))
        self.state.setVisible(bool(lines))
        self.changed.setText(self.describe_changes(run, facts))
        self.update_buttons()

    def describe_changes(self, run, facts):
        names = facts.get("changed") if facts else None
        if names is None:
            return "" if not run.playable_corrupted else '<span style="color:%s">Working out what was ' \
                   'corrupted...</span>' % style.theme()["muted"]
        mapping = cs_library.load_mappings(run.version)
        text = f"<b>{facts.get('changed_count', len(names))} game files corrupted</b>"
        areas = cs_library.summarize_areas(names, mapping)
        if areas and sum(n for _a, n in areas) * 2 >= len(names):   # only when most could be placed
            text += ": mostly " + ", ".join(f"{html.escape(a)} ({n})" for a, n in areas[:3])
        link = style.theme()["accent"]
        text += f' &nbsp;<a href="list" style="color:{link}">show list</a>'
        if mapping is None and cs_library.mappings_download(run.version):
            text += (f'<br><a href="names" style="color:{link}">Get readable names</a> '
                     f'<span style="color:{style.theme()["muted"]}">(downloads Mojang\'s name list for '
                     f'{html.escape(run.version)}, about 9 MB, once)</span>')
        return text

    def cover_of(self, run):
        name = self.ctl.covers.get(run.name)
        return run.path / "screenshots" / name if name else run.cover

    def on_changed_link(self, href):
        run = self.current()
        if not run:
            return
        if href == "names":
            self.changed.setText(f'<span style="color:{style.theme()["muted"]}">Downloading the name '
                                 f'list...</span>')
            self.ctl.download_mappings(run.version)
        elif href == "list":
            from studio.dialogs import ChangedFilesDialog
            names = (self.ctl.facts.get(run.name) or {}).get("changed") or []
            dialog = ChangedFilesDialog(run, names, self)
            dialog.exec()
            dialog.deleteLater()

    def on_state_link(self, href):
        run = self.current()
        if href != "restore" or not run:
            return
        if self.ctl.busy:
            QMessageBox.information(self, "Put back the original world",
                                    "Wait until the task that's running (or the game you're playing) "
                                    "has finished.")
            return
        answer = QMessageBox.question(
            self, "Put back the original world",
            f"Put back {run.title}'s world as the run first made it?\n\n"
            "Everything done in it since (in Play corrupted) is lost. This can't be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.ctl.restore_world(run)

    def on_measured(self, token, n, size):
        if token == self.token:
            self.many_size.setText(f"{cs_common.fmt_size(size)} on disk")

    def on_archive(self, total, shrinkable, count):
        good = sum(1 for r in self.runs if not r.review)
        self.summary.setText(f"{len(self.runs)} runs · {good} good · {len(self.runs) - good} for review"
                             f" · {cs_common.fmt_size(total)}")
        self.shrink_btn.setVisible(count > 0)
        self.shrink_btn.setText(f"Shrink old runs · frees {cs_common.fmt_size(shrinkable * 0.97)}")
        self.shrink_btn.setProperty("count", count)

    def on_updated(self, name):
        self.list.viewport().update()
        cur = self.current()
        if cur and cur.name == name:
            self.star.setText("★" if cur.starred else "☆")
        if self.filter_group.checkedId() == 3 or self.sort.currentText() == "Starred first":
            self.resort()

    def update_buttons(self):
        run = self.current()
        idle = not self.ctl.busy
        self.play_c.setEnabled(bool(run and idle and run.playable_corrupted))
        self.play_n.setEnabled(bool(run and idle))
        self.jar_btn.setEnabled(bool(run and idle and run.playable_corrupted))
        self.send_btn.setEnabled(bool(run and (run.path / "world").is_dir()))
        self.view_btn.setEnabled(bool(run and run.shots))
        # not while shrinking, or while a run is played (its world is saved back into it on close)
        for b in (self.del_btn, self.del_many):
            b.setEnabled(bool(self.selected()) and self.ctl.task not in ("shrink_runs", "play_run"))
        self.title.setEnabled(self.ctl.task != "shrink_runs")
        self.notes.setEnabled(self.ctl.task != "shrink_runs")

    def on_busy(self, busy, task):
        self.task_bar.setVisible(busy and task == "shrink_runs")
        self.shrink_btn.setEnabled(not busy)
        self.ref_btn.setEnabled(not busy)
        self.update_buttons()

    def on_progress(self, value, maximum):
        if self.ctl.task != "shrink_runs":
            return
        if maximum >= 0:
            self.task_bar.setMaximum(max(1, maximum))
        if value >= 0:
            self.task_bar.setValue(min(value, self.task_bar.maximum()))

    # ------------------------------------------------------------ editing
    def save_title(self):
        run = self.current()
        if run and self.title.text().strip() != (run.info.get("title") or ""):
            self.ctl.update_run(run, title=self.title.text().strip())

    def save_notes(self):
        run = self.current()
        if run and self.notes.toPlainText() != run.notes:
            self.ctl.update_run(run, notes=self.notes.toPlainText())

    def toggle_star(self):
        run = self.current()
        if run:
            self.ctl.update_run(run, starred=not run.starred)
        elif self.selected():
            self.star_selected(not all(r.starred for r in self.selected()))

    def star_selected(self, on):
        for r in self.selected():
            if r.starred != on:
                self.ctl.update_run(r, starred=on)

    # ------------------------------------------------------------ actions
    def visible_runs(self):
        return [self.by_name[self.list.item(i).data(Qt.UserRole)] for i in range(self.list.count())
                if not self.list.item(i).isHidden()]

    def open_viewer(self):
        run = self.current()
        if not run or not run.shots:
            return
        from studio.viewer import ViewerDialog
        runs = self.visible_runs()
        self.viewer = ViewerDialog(self.ctl, runs, runs.index(run), self.window())
        self.viewer.run_changed.connect(self.show_run)
        self.viewer.exec()
        self.viewer.deleteLater()       # else every closed viewer stays in memory, pictures and all
        self.viewer = None

    def play(self, corrupted):
        run = self.current()
        if not run:
            return
        if not cs_paths.clean_jar(run.version).exists():
            QMessageBox.information(self, "Play", f"Minecraft {run.version}, the version this run was made "
                                    "with, isn't installed. Install it in Setup first.")
            return
        self.ctl.start_task("play_run", run_dir=str(run.path), corrupted=corrupted)

    def send_world(self):
        run = self.current()
        if run:
            from studio.dialogs import SendWorldDialog
            dialog = SendWorldDialog(self.ctl, run, self)
            dialog.exec()
            dialog.deleteLater()

    def save_jar(self):
        run = self.current()
        if not run:
            return
        start = str(Path.home() / "Downloads" / f"{run.run_id}-corrupted-{run.version}.jar")
        dest, _ = QFileDialog.getSaveFileName(self, "Save the corrupted jar", start, "Java archive (*.jar)")
        if dest:
            self.ctl.start_task("export_jar", run_dir=str(run.path), dest=dest)

    def delete(self):
        sel = self.selected()
        if not sel or self.ctl.task in ("shrink_runs", "play_run"):
            return
        names = "\n".join(f"  • {r.title}" for r in sel[:8])
        if len(sel) > 8:
            names += f"\n  ...and {len(sel) - 8} more"
        starred = sum(r.starred for r in sel)
        warn = f"\n\n{starred} of them {'is' if starred == 1 else 'are'} starred." if starred else ""
        answer = QMessageBox.question(
            self, "Delete runs", f"Permanently delete {len(sel)} run(s): worlds, pictures and the "
            f"corruption?\n\n{names}{warn}\n\nThis can't be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer == QMessageBox.Yes:
            self.ctl.delete_runs([r.path for r in sel])

    def shrink(self):
        count = self.shrink_btn.property("count") or 0
        answer = QMessageBox.question(
            self, "Shrink old runs",
            f"{count} kept run(s) still store the whole corrupted jar (about 42 MB each).\n\n"
            "Shrinking keeps only the game files the blast changed (about 1 MB). Each run's jar is "
            "deleted only after its patch has rebuilt it and every file inside has been checked to be "
            "identical. Play corrupted works the same afterwards; it takes 2 or 3 seconds longer to start.\n\n"
            f"Takes about {max(1, round(count * 3.5 / 60))} min. You can Stop at any time.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer == QMessageBox.Yes:
            self.ctl.start_task("shrink_runs")

    def reference(self):
        s = self.ctl.s
        have = cs_library.reference_shots(s["template_world"], s["mc_version"])
        answer = QMessageBox.question(
            self, "Clean reference pictures",
            ("You have clean pictures of " if have else "There are no clean pictures yet of ")
            + f"'{s['template_world']}' in Minecraft {s['mc_version']}.\n\n"
            "Taking them starts the normal game on your template world and takes pictures exactly the "
            "way a run does, so the viewer can show each run side by side with what it should look "
            "like, and the gallery can sort by how different runs look.\n\nThe game window opens "
            "for about a minute. " + ("Take them again?" if have else "Take them now?"),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if answer == QMessageBox.Yes:
            self.ctl.start_task("capture_reference")

