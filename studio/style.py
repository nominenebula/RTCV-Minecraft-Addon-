"""Turns a colour theme from cs_theme into the Qt look: style sheet, palette and font."""
from string import Template

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPalette, QPen

import cs_paths
import cs_theme
from cs_theme import mix

_current = cs_theme.resolve_theme("Midnight")


def theme():
    """The colours in use now (painted widgets read them at paint time)."""
    return _current


def font_size(appearance):
    try:
        return max(8, min(16, int(appearance.get("font_size", 10))))
    except (TypeError, ValueError):
        return 10


def apply(app, appearance):
    global _current
    t = cs_theme.resolve_theme(appearance.get("theme", "Midnight"), appearance.get("accent", ""))
    t["hover"] = mix(t["surface"], t["surface2"], 0.7)
    t["warn_bg"] = mix(t["surface"], t["warn"], 0.13)
    t["ok_bg"] = mix(t["surface"], t["success"], 0.15)
    t["bad_bg"] = mix(t["surface"], t["danger"], 0.13)
    t["scroll"] = mix(t["surface2"], t["muted"], 0.35)
    _current = t
    size = font_size(appearance)
    font = QFont(appearance.get("font_family") or "Segoe UI")
    font.setPointSize(size)
    app.setFont(font)
    app.setPalette(palette(t))
    app.setStyleSheet(QSS.substitute(
        t, **icons(t), size=size, sub=size + 2, brand=size + 3, tile=size + 9, title=size + 9,
        mono=appearance.get("mono_family") or "Consolas"))
    return t


def icons(t):
    """Arrow and tick pictures in the theme's colours. Qt style sheets can only draw these
    from image files, so they are drawn once per colour into the app's own folder."""
    folder = cs_paths.WORK_DIR / "ui"
    out = {}
    for name, colour in (("up", t["text"]), ("down", t["text"]), ("up_off", t["border"]),
                         ("down_off", t["border"]), ("tick", t["accent_fg"])):
        path = folder / f"{name}_{colour.lstrip('#')}.png"
        if not path.exists():
            try:
                folder.mkdir(parents=True, exist_ok=True)
                _draw_icon(name, colour).save(str(path))
            except OSError:
                pass
        out[name] = path.as_posix()
    return out


def _draw_icon(name, colour):
    tick = name == "tick"
    img = QImage(32 if tick else 24, 32 if tick else 14, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(colour), 4.5 if tick else 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if tick:
        pts = [(7, 17), (13.5, 23.5), (25.5, 9)]
    elif name.startswith("up"):
        pts = [(3, 11), (12, 3), (21, 11)]
    else:
        pts = [(3, 3), (12, 11), (21, 3)]
    p.drawPolyline([QPointF(x, y) for x, y in pts])
    p.end()
    return img


def palette(t):
    p = QPalette()
    roles = ((QPalette.Window, "bg"), (QPalette.WindowText, "text"), (QPalette.Base, "input"),
             (QPalette.AlternateBase, "surface"), (QPalette.Text, "text"),
             (QPalette.Button, "surface2"), (QPalette.ButtonText, "text"),
             (QPalette.Highlight, "accent"), (QPalette.HighlightedText, "accent_fg"),
             (QPalette.ToolTipBase, "surface2"), (QPalette.ToolTipText, "text"),
             (QPalette.PlaceholderText, "muted"), (QPalette.Link, "accent"),
             (QPalette.Mid, "border"), (QPalette.Dark, "border"), (QPalette.Light, "surface2"))
    for role, key in roles:
        p.setColor(role, QColor(t[key]))
    for role in (QPalette.Text, QPalette.ButtonText, QPalette.WindowText):
        p.setColor(QPalette.Disabled, role, QColor(t["muted"]))
    return p


QSS = Template("""
QWidget { color: $text; }
QMainWindow, QDialog, QMessageBox, QStackedWidget, QWidget#Page { background: $bg; }
QFrame#Sidebar { background: $surface; border: none; border-right: 1px solid $border; }
QLabel#Brand { font-size: ${brand}pt; font-weight: 700; color: $accent; }
QLabel#BrandSub { color: $muted; }
QListWidget#Nav { background: transparent; border: none; outline: 0; }
QListWidget#Nav::item { color: $muted; padding: 9px 12px; margin: 2px 10px; border-radius: 8px; }
QListWidget#Nav::item:hover { background: $hover; color: $text; }
QListWidget#Nav::item:selected { background: $surface2; color: $text; font-weight: 700; }
QPushButton#Readiness { text-align: left; padding: 9px 12px; margin: 0 10px 12px 10px; }
QLabel#PageTitle { font-size: ${title}pt; font-weight: 700; }
QLabel#Muted { color: $muted; }
QLabel#Hint { color: $warn; }
QLabel#CardTitle { font-weight: 700; font-size: ${sub}pt; }
QLabel#StatusBig { font-weight: 700; font-size: ${sub}pt; }
QLabel#TileValue { font-size: ${tile}pt; font-weight: 700; }
QLabel#TileCaption { color: $muted; }
QFrame#Card { background: $surface; border: 1px solid $border; border-radius: 12px; }
QFrame#Tile { background: $surface; border: 1px solid $border; border-radius: 10px; }
QFrame#Banner { background: $warn_bg; border: 1px solid $warn; border-radius: 10px; }
QLabel#ChipOk { background: $ok_bg; color: $success; border-radius: 10px; padding: 3px 12px; font-weight: 700; }
QLabel#ChipTodo { background: $warn_bg; color: $warn; border-radius: 10px; padding: 3px 12px; font-weight: 700; }
QLabel#ChipInfo { background: $surface2; color: $muted; border-radius: 10px; padding: 3px 12px; font-weight: 700; }
QLabel#ChipBad { background: $bad_bg; color: $danger; border-radius: 10px; padding: 3px 12px; font-weight: 700; }
QPushButton { background: $surface2; color: $text; border: 1px solid $border; border-radius: 8px; padding: 7px 16px; }
QPushButton:hover { border-color: $accent; }
QPushButton:pressed { background: $surface; }
QPushButton:disabled { color: $muted; background: $surface; border-color: $border; }
QPushButton#Primary { background: $accent; color: $accent_fg; border: 1px solid $accent; font-weight: 700; }
QPushButton#Primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#Primary:pressed { background: $accent_press; }
QPushButton#Primary:disabled { background: $surface2; color: $muted; border-color: $border; }
QPushButton#Danger { background: $danger; color: $danger_fg; border: 1px solid $danger; font-weight: 700; }
QPushButton#Danger:hover { background: $danger_hover; border-color: $danger_hover; }
QPushButton#Danger:disabled { background: $surface2; color: $muted; border-color: $border; }
QPushButton[big="true"] { padding: 11px 30px; font-size: ${sub}pt; }
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {
    background: $input; color: $text; border: 1px solid $border; border-radius: 6px;
    padding: 5px 8px; selection-background-color: $accent; selection-color: $accent_fg; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: $accent; }
QComboBox QAbstractItemView { background: $input; color: $text; border: 1px solid $border;
    selection-background-color: $accent; selection-color: $accent_fg; outline: 0; }
QSpinBox, QDoubleSpinBox { padding-right: 26px; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right;
    width: 22px; background: $surface2; border-left: 1px solid $border; border-bottom: 1px solid $border;
    border-top-right-radius: 6px; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right;
    width: 22px; background: $surface2; border-left: 1px solid $border; border-bottom-right-radius: 6px; }
QSpinBox::up-button:hover, QSpinBox::down-button:hover,
QDoubleSpinBox::up-button:hover, QDoubleSpinBox::down-button:hover { background: $hover; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url($up); width: 10px; height: 6px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url($down); width: 10px; height: 6px; }
QSpinBox::up-arrow:disabled, QSpinBox::up-arrow:off,
QDoubleSpinBox::up-arrow:disabled, QDoubleSpinBox::up-arrow:off { image: url($up_off); }
QSpinBox::down-arrow:disabled, QSpinBox::down-arrow:off,
QDoubleSpinBox::down-arrow:disabled, QDoubleSpinBox::down-arrow:off { image: url($down_off); }
QComboBox { padding-right: 30px; }
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: top right; width: 24px;
    background: $surface2; border-left: 1px solid $border; border-top-right-radius: 6px;
    border-bottom-right-radius: 6px; }
QComboBox::down-arrow { image: url($down); width: 10px; height: 6px; }
QComboBox::down-arrow:disabled { image: url($down_off); }
QPlainTextEdit, QListWidget { background: $input; color: $text; border: 1px solid $border; border-radius: 8px;
    selection-background-color: $accent; selection-color: $accent_fg; outline: 0; }
QPlainTextEdit#Log { font-family: "$mono"; padding: 6px; }
QListWidget#RunList::item { padding: 7px 8px; border-radius: 6px; }
QListWidget#RunList::item:selected { background: $accent; color: $accent_fg; }
QListWidget#RunList::item:hover:!selected { background: $hover; }
QProgressBar { background: $surface2; border: none; border-radius: 4px; max-height: 8px; color: transparent; }
QProgressBar::chunk { background: $accent; border-radius: 4px; }
QCheckBox { spacing: 9px; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid $muted; border-radius: 4px; background: $input; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; image: url($tick); }
QCheckBox::indicator:disabled { border-color: $border; background: $surface; }
QCheckBox::indicator:checked:disabled { background: $border; image: url($tick); }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 11px; margin: 2px; }
QScrollBar::handle:vertical { background: $scroll; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $muted; }
QScrollBar:horizontal { background: transparent; height: 11px; margin: 2px; }
QScrollBar::handle:horizontal { background: $scroll; border-radius: 4px; min-width: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: $surface; color: $muted; border-top: 1px solid $border; }
QStatusBar QLabel { color: $muted; padding: 0 6px; }
QSplitter::handle { background: transparent; }
QToolTip { background: $surface2; color: $text; border: 1px solid $border; padding: 5px; }
QSlider::groove:horizontal { height: 6px; background: $surface2; border-radius: 3px; }
QSlider::sub-page:horizontal { background: $accent; border-radius: 3px; }
QSlider::handle:horizontal { width: 16px; height: 16px; margin: -5px 0; border-radius: 8px; background: $accent; }
QMenu { background: $surface; border: 1px solid $border; }
QPushButton[seg="true"] { padding: 6px 14px; border-radius: 15px; }
QPushButton[seg="true"]:checked { background: $accent; color: $accent_fg; border-color: $accent; font-weight: 700; }
QListWidget#Gallery { background: transparent; border: none; }
QLineEdit#TitleEdit { font-size: ${sub}pt; font-weight: 700; }
QPushButton#Star { font-size: ${sub}pt; padding: 4px 0; color: $accent; }
QPlainTextEdit#Notes { padding: 4px; }
QMenu::item:selected { background: $accent; color: $accent_fg; }
""")
