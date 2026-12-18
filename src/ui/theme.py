"""Shared visual language for the AI Dubber Studio desktop UI.

The palette and QSS live here instead of inside :mod:`main_window` so the main
window and every dialog (settings, batch, OCR, voice tools) share one polished,
high-contrast dark theme.  The generated stylesheet is intentionally applied
once through ``QApplication.setStyleSheet`` to avoid repolishing large widget
trees during startup.
"""
from __future__ import annotations

from pathlib import Path
from string import Template

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QApplication, QLabel, QProxyStyle, QPushButton, QStyle, QTabWidget,
    QVBoxLayout, QWidget,
)

from src.app_settings import get_resource_root

# Core palette ---------------------------------------------------------------------------------
BG = "#101311"
BG_ELEVATED = "#181D19"
SURFACE = "#1C211E"
SURFACE_ALT = "#252C27"
SURFACE_RAISED = "#2E372F"
BORDER = "#343E36"
BORDER_STRONG = "#49554B"
TEXT = "#F1F2EC"
TEXT_SECONDARY = "#BDC6BA"
TEXT_MUTED = "#9AA99B"
ACCENT = "#547553"
ACCENT_HOVER = "#7BA176"
ACCENT_PRESSED = "#3C563C"
SUCCESS = "#A7CF9A"
SUCCESS_PRESSED = "#86AC7D"
WARNING = "#E8B25F"
DANGER = "#F26D7D"

PALETTE = {
    "bg": BG,
    "bg_elevated": BG_ELEVATED,
    "surface": SURFACE,
    "surface_alt": SURFACE_ALT,
    "surface_raised": SURFACE_RAISED,
    "border": BORDER,
    "border_strong": BORDER_STRONG,
    "text": TEXT,
    "text_secondary": TEXT_SECONDARY,
    "text_muted": TEXT_MUTED,
    "accent": ACCENT,
    "accent_hover": ACCENT_HOVER,
    "accent_pressed": ACCENT_PRESSED,
    "success": SUCCESS,
    "success_pressed": SUCCESS_PRESSED,
    "warning": WARNING,
    "danger": DANGER,
}


def _asset_url(name: str) -> str:
    """Absolute, forward-slash URL for a QSS ``image: url(...)`` reference."""
    return (get_resource_root() / "assets" / "ui" / name).as_posix()


_QSS_TEMPLATE = Template(
    r"""
/* ---------- Base ---------- */
QWidget {
  background-color: $bg;
  color: $text;
  font-family:'Segoe UI';
  font-size:14px;
  selection-background-color:$accent_pressed;
  selection-color:#FFFFFF;
}
QMainWindow, QDialog { background-color:$bg; }
QLabel, QCheckBox, QRadioButton { background:transparent; }
QLabel { color:$text_secondary; }
QLabel#brandMark {
  background-color:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #566559,stop:.46 #27332B,stop:1 #151D18);
  border:1px solid #9BA99C; border-bottom:2px solid #3E5144; border-radius:4px;
}
QLabel#brandTitle { color:#F7FEF9; font-size:21px; font-weight:700; }
QLabel#brandSubtitle { color:$text_muted; font-size:12px; }
QLabel#cardTitle { color:#F3FAF5; font-size:15px; font-weight:600; }
QLabel#cardMeta { color:$text_muted; font-size:12px; }
QLabel#sectionTitle {
  color:#9CA39E; font-size:11px; font-weight:700; padding-top:6px;
}
QLabel#fieldLabel { color:#979E99; font-size:12px; font-weight:600; }
QLabel#fieldHint { color:$text_muted; font-size:12px; }
QLabel#valueLabel { color:#E4EBE6; font-weight:600; font-size:12px; }
QLabel#statusText { color:#E0E7E2; font-weight:600; }
QLabel#timelineMeta { color:$text_muted; font-size:12px; }
QLabel#contextPill {
  background-color:$surface_alt; color:#D6DDD8; border:1px solid #363D38;
  border-radius:13px; padding:5px 12px; font-size:12px; font-weight:600;
}
QLabel#emptyState { color:$text_muted; font-size:13px; font-weight:500; }
QLabel#tableEmpty { color:$text_muted; font-size:13px; font-weight:500; }
QLabel#successLabel { color:$success; font-weight:600; }
QLabel#warningLabel { color:$warning; }
QLabel#badge {
  background:#202722; color:#BBC2BD; border:1px solid #39403B;
  border-radius:10px; padding:3px 8px; font-size:11px; font-weight:600;
}
QLabel#voxBadge {
  background:#19201B; color:#A2A9A4; border:1px solid #2D342F;
  border-radius:5px; padding:6px 9px; font-size:12px;
}
QLabel#dropHint { color:$text_muted; font-size:12px; }

/* ---------- Header and navigation ---------- */
QWidget#appHeader {
  background-color:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #2E3932,stop:.44 #222A24,stop:1 #141A16);
  border-bottom:2px solid #536657;
}
QFrame#sidebar {
  background-color:$surface;
  border:1px solid $border;
  border-radius:5px;
}
QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:none; }
QWidget#sidebarContent { background:transparent; }
QFrame#divider { background:$border; max-height:1px; min-height:1px; border:none; }
QPushButton#fileButton {
  background:transparent; border:1px solid transparent; border-radius:7px;
  color:#B4BBB6; padding:5px 9px; min-height:28px;
}
QPushButton#fileButton:hover { background:$surface_raised; color:#FFFFFF; }
QPushButton#fileButton::menu-indicator { image:none; width:0px; }

/* ---------- Cards ---------- */
QFrame#pipelineCard, QFrame#previewCard, QFrame#inspectorCard, QFrame#timelineCard {
  background-color:$surface;
  border:1px solid $border;
  border-radius:5px;
}
QFrame#pipelineCard {
  background-color:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #28342C,stop:1 #1C241E);
  border-top:1px solid #5B6B5D;
}
QFrame#videoCanvas {
  background-color:#080F0A;
  border:1px solid #242B26;
  border-radius:10px;
}
QFrame#statusBar { background-color:$bg_elevated; border-top:1px solid $border; }

/* ---------- Buttons ---------- */
QPushButton {
  background-color:$surface_raised;
  color:#ECF3EE;
  border:1px solid $border_strong;
  border-radius:8px;
  padding:6px 12px;
  min-height:32px;
  font-size:13px;
  font-weight:500;
}
QPushButton:hover { background-color:#2C332E; border-color:#565D58; color:#FFFFFF; }
QPushButton:pressed { background-color:#1D241F; border-color:#49504B; }
QPushButton:focus { border-color:$accent; }
QPushButton:disabled {
  color:#686F6A; background-color:#171E19; border-color:#252C27;
}
QPushButton#primaryButton {
  background-color:$accent; border:1px solid $accent_hover; color:#FFFFFF;
  font-weight:600;
}
QPushButton#primaryButton:hover { background-color:#426347; border-color:$accent_hover; }
QPushButton#primaryButton:pressed { background-color:$accent_pressed; }
QPushButton#primaryButton:disabled { background-color:#343B36; border-color:#414843; color:#99A09B; }
QPushButton#pipelineStep {
  background-color:#1E2520; border-color:#363D38; color:#E4EBE6; font-weight:600;
}
QPushButton#pipelineStep:hover { background-color:#282F2A; border-color:#717873; }
QPushButton#renderButton {
  background-color:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #E1E7DD,stop:.48 #CBD4C8,stop:1 #A9B6AA);
  border-color:#E2EAE0; color:#17241B; font-weight:600;
}
QPushButton#renderButton:hover { background-color:#E4E9DE; border-color:#F2F5EE; }
QPushButton#renderButton:pressed { background-color:#A8B5A6; }
QPushButton#renderButton:disabled { background-color:#333F36; border-color:#536656; color:#A0AFA2; }
QPushButton#autoDubButton {
  background-color:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #294637, stop:0.55 #355243, stop:1 #3F5941);
  border-color:#7E9B79; color:#FFFFFF; font-weight:600;
}
QPushButton#autoDubButton:hover {
  background-color:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #3B5B49, stop:0.55 #42604B, stop:1 #55714F);
}
QPushButton#autoDubButton:pressed { background-color:#304A38; }
QPushButton#autoDubButton:disabled { background-color:#29352D; border-color:#46564A; color:#93A398; }
QPushButton#preflightButton {
  background-color:transparent; border-color:#404742; color:#D0D7D2;
  font-weight:600;
}
QPushButton#preflightButton:hover { background-color:#202722; border-color:$accent; color:#FFFFFF; }
QPushButton#toolButton {
  background-color:transparent; border-color:transparent; color:#A7AEA9;
  padding:4px 9px; min-height:30px; font-size:12px; font-weight:500;
}
QPushButton#toolButton:hover { background-color:#232A25; border-color:#353C37; color:#EEF5F0; }
QPushButton#toolButton:pressed { background-color:#1A211C; }
QPushButton#toolButton:disabled { color:#585F5A; background:transparent; border-color:transparent; }
QPushButton#sidebarButton, QToolButton#sidebarButton {
  background-color:transparent; border:1px solid transparent; color:#BEC5C0;
  padding:4px 10px; min-height:26px; text-align:left; font-weight:500;
}
QPushButton#sidebarButton:hover, QToolButton#sidebarButton:hover {
  background-color:#1F2621; border:1px solid #313833; color:#FFFFFF;
}
QPushButton#sidebarButton:pressed, QToolButton#sidebarButton:pressed { background-color:#171E19; }
QPushButton#sidebarButton:disabled, QToolButton#sidebarButton:disabled {
  color:#5D645F; background:transparent; border:1px solid transparent;
}
QPushButton#sidebarButtonPrimary, QToolButton#sidebarButtonPrimary {
  background-color:#262D28; border:1px solid #414843; color:#EFF6F1;
  padding:4px 10px; min-height:28px; text-align:left; font-weight:600;
}
QPushButton#sidebarButtonPrimary:hover, QToolButton#sidebarButtonPrimary:hover {
  background-color:#353C37; border:1px solid #6B726D;
}
QPushButton#sidebarButtonPrimary:disabled, QToolButton#sidebarButtonPrimary:disabled {
  background-color:#1E2520; border:1px solid #2E3530; color:#707772;
}
QPushButton#newTabButton {
  background-color:transparent; border:1px dashed #353C37; color:#929994;
  padding:4px 10px; min-height:28px; font-size:12px;
}
QPushButton#newTabButton:hover { background-color:#1C231E; border-color:#575E59; color:#E4EBE6; }
QPushButton#smallButton {
  padding:3px 9px; min-height:28px; font-size:12px;
}
QPushButton#rowActionButton {
  padding:1px 7px; min-height:24px; font-size:11px;
  background-color:#232A25; border-color:#373E39; border-radius:6px;
}
QPushButton#rowActionButton:hover { background-color:#303732; border-color:#5B625D; }

/* ---------- Inputs ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit, QDateEdit, QTimeEdit {
  background-color:$surface_alt;
  color:#F1F8F3;
  border:1px solid $border_strong;
  border-radius:8px;
  padding:5px 10px;
  min-height:32px;
  selection-background-color:$accent_pressed;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QTextEdit:hover, QPlainTextEdit:hover { border-color:#474E49; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus { border-color:$accent; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
  color:#6D746F; background-color:#151C17; border-color:#242B26;
}
QComboBox { padding-right:28px; }
QComboBox::drop-down { border:0; width:26px; }
QComboBox::down-arrow { image:url($chevron_down); width:12px; height:12px; }
QComboBox QAbstractItemView {
  background-color:$surface_alt; color:#F1F8F3; border:1px solid $border_strong;
  border-radius:8px; selection-background-color:#3E4540; outline:0; padding:4px;
}
QComboBox QAbstractItemView::item { padding:5px 8px; border-radius:5px; }
QSpinBox, QDoubleSpinBox { padding-right:26px; }
QSpinBox::up-button, QDoubleSpinBox::up-button {
  subcontrol-origin:border; subcontrol-position:top right; width:22px;
  border-left:1px solid $border; border-top-right-radius:8px; background:transparent;
}
QSpinBox::down-button, QDoubleSpinBox::down-button {
  subcontrol-origin:border; subcontrol-position:bottom right; width:22px;
  border-left:1px solid $border; border-bottom-right-radius:8px; background:transparent;
}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background-color:#262D28; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image:url($chevron_up); width:9px; height:9px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image:url($chevron_down); width:9px; height:9px; }
QPlainTextEdit, QTextEdit { background-color:#09100B; }
QPlainTextEdit#logView { padding:10px; font-family:'Cascadia Mono','Consolas'; font-size:12px; }

/* ---------- Checkboxes and sliders ---------- */
QCheckBox { spacing:9px; color:#D0D7D2; }
QCheckBox::indicator, QRadioButton::indicator { width:17px; height:17px; }
QCheckBox::indicator:unchecked {
  background-color:$surface_alt; border:1px solid #4F5651; border-radius:4px;
}
QCheckBox::indicator:unchecked:hover { border-color:#7E8580; background-color:#202722; }
QCheckBox::indicator:checked {
  background-color:$accent; border:1px solid $accent_hover; border-radius:4px;
  image:url($check);
}
QRadioButton::indicator:unchecked {
  background-color:$surface_alt; border:1px solid #4F5651; border-radius:8px;
}
QRadioButton::indicator:checked {
  background-color:$accent; border:1px solid $accent_hover; border-radius:8px;
  image:url($radio);
}
QSlider::groove:horizontal { height:5px; background:#2F3631; border-radius:2px; }
QSlider::sub-page:horizontal { background-color:$accent; border-radius:2px; }
QSlider::handle:horizontal {
  background-color:#EDF4EF; width:14px; height:14px; margin:-5px 0;
  border:2px solid $accent; border-radius:7px;
}
QSlider::handle:horizontal:hover { background-color:#FFFFFF; border-color:#B6C9AE; }

/* ---------- Tabs ---------- */
QTabWidget::pane { background:transparent; border:none; top:6px; }
QTabBar::tab {
  background:transparent; color:#929994; border:none;
  border-bottom:2px solid transparent;
  padding:8px 8px; margin-right:0px; font-size:12px; font-weight:600;
}
QTabBar::tab:hover:!selected { color:#DDE4DF; background:#19201B; }
QTabBar::tab:selected { color:#F4FBF6; border-bottom:2px solid $accent; }
QTabBar#projectTabBar::tab {
  background:transparent; color:#89908B; border:1px solid transparent;
  border-radius:8px; padding:6px 14px; margin-right:4px; min-width:92px;
  font-size:12px; font-weight:600;
}
QTabBar#projectTabBar::tab:hover:!selected { color:#D2D9D4; background:#171E19; }
QTabBar#projectTabBar::tab:selected {
  background-color:$surface_alt; color:#F3FAF5; border-color:#353C37;
  border-bottom:2px solid $accent;
}
QTabBar#projectTabBar::close-button {
  image:url($close); subcontrol-position:right; width:14px; height:14px;
}
QTabBar#projectTabBar::close-button:hover { image:url($close); background:#323934; border-radius:6px; }

/* ---------- Tables and lists ---------- */
QHeaderView::section {
  background-color:#1A211C; color:#A0A7A2; padding:8px 10px;
  border:0; border-right:1px solid #252C27; border-bottom:1px solid $border;
  font-size:11px; font-weight:700;
}
QTableWidget, QTableView {
  background-color:#121914; alternate-background-color:#161D18;
  border:1px solid $border; border-radius:9px;
  gridline-color:#222924; selection-background-color:#324938;
  selection-color:#F6FDF8; outline:0;
}
QTableWidget::item, QTableView::item { padding:3px 7px; border:0; }
QTableWidget::item:selected, QTableView::item:selected {
  background-color:#324938; color:#FFFFFF;
}
QTableCornerButton::section { background-color:#1A211C; border:none; }
QListWidget {
  background-color:#121914; border:1px solid $border; border-radius:9px;
  padding:6px; outline:0;
}
QListWidget::item { padding:8px 10px; border-radius:6px; color:#C2C9C4; }
QListWidget::item:hover { background-color:#1F2621; color:#F4FBF6; }
QListWidget::item:selected { background-color:#324938; color:#FFFFFF; }
QTreeWidget, QTreeView {
  background-color:#121914; alternate-background-color:#161D18;
  border:1px solid $border; border-radius:9px; outline:0;
}
QTreeWidget::item, QTreeView::item { padding:6px 8px; border-radius:5px; }
QTreeWidget::item:hover, QTreeView::item:hover { background-color:#1F2621; }
QTreeWidget::item:selected, QTreeView::item:selected { background-color:#324938; color:#FFFFFF; }

/* ---------- Progress and scrollbars ---------- */
QProgressBar {
  background-color:#1A211C; border:none; border-radius:3px;
  text-align:center; min-height:6px; max-height:6px; color:transparent;
}
QProgressBar::chunk {
  background-color:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #547553, stop:1 #A4BA92);
  border-radius:3px;
}
QScrollBar:vertical { background:transparent; width:10px; margin:2px; }
QScrollBar:horizontal { background:transparent; height:10px; margin:2px; }
QScrollBar::handle:vertical {
  background-color:#343B36; min-height:28px; border-radius:4px;
}
QScrollBar::handle:horizontal {
  background-color:#343B36; min-width:28px; border-radius:4px;
}
QScrollBar::handle:hover { background-color:#515853; }
QScrollBar::add-line, QScrollBar::sub-line { width:0px; height:0px; background:transparent; border:none; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QAbstractScrollArea::corner { background:transparent; }

/* ---------- Menus, tooltips, splitters ---------- */
QMenuBar { background-color:$bg_elevated; color:#C1C8C3; border-bottom:1px solid $border; }
QMenuBar::item { background:transparent; padding:5px 9px; border-radius:5px; }
QMenuBar::item:selected { background-color:$surface_raised; color:#FFFFFF; }
QMenu {
  background-color:$surface_alt; color:#E4EBE6; border:1px solid $border_strong;
  padding:6px; border-radius:8px;
}
QMenu::item { padding:7px 26px 7px 12px; border-radius:5px; }
QMenu::item:selected { background-color:#333A35; color:#FFFFFF; }
QMenu::separator { height:1px; background:$border; margin:5px 8px; }
QToolTip {
  background-color:#232A25; color:#F5FCF7; border:1px solid #505752;
  padding:5px 8px; border-radius:5px;
}
QSplitter::handle { background:transparent; }
QSplitter::handle:horizontal { width:10px; }
QSplitter::handle:vertical { height:10px; }
QSplitter::handle:hover { background-color:#222924; }

/* ---------- Legacy/utility selectors kept for dialogs ---------- */
QPushButton#alertButton { color:#FFD5DA; border-color:#6D3844; background-color:#3B1F27; }
QPushButton#alertButton:hover { background-color:#4D2731; border-color:#9A4C5B; }
QFrame#videoPlaceholder, QLabel#videoPlaceholder {
  background-color:#111512; color:#848B86;
  border:1px dashed #373E39; border-radius:10px; padding:24px;
  font-size:14px; font-weight:500;
}
QLabel#lowSpecHint { color:$warning; font-size:12px; }
"""
)

DARK_QSS = _QSS_TEMPLATE.substitute(
    **PALETTE,
    check=_asset_url("check.svg"),
    radio=_asset_url("radio-dot.svg"),
    chevron_down=_asset_url("chevron-down.svg"),
    chevron_up=_asset_url("chevron-up.svg"),
    close=_asset_url("close.svg"),
)
LOW_SPEC_QSS = DARK_QSS


class StudioProxyStyle(QProxyStyle):
    """Keep ampersands in labels literal and avoid platform mnemonic underlines.

    The studio uses "Find & Replace", "Audio & Voices" and similar product copy.
    On the default Windows style an ampersand both hides itself and adds an
    accelerator underline, which makes those labels look broken in a mouse-first
    desktop tool.
    """

    def styleHint(self, hint, option=None, widget=None, return_data=None):  # noqa: N802 (Qt API)
        if hint == QStyle.StyleHint.SH_UnderlineShortcut:
            return 0
        return super().styleHint(hint, option, widget, return_data)


class LiteralButton(QPushButton):
    """A push button that always shows ``&`` literally.

    Qt treats a single ampersand as a mnemonic marker and hides it from the
    rendered label. Product copy such as "Find & Replace" should keep its
    ampersand, while ``text()`` still returns the original human-readable
    string for callers, automation and tests.
    """

    def __init__(self, text: str = "", parent=None):
        super().__init__("", parent)
        self.setText(text)

    @staticmethod
    def _escape(text: str) -> str:
        return str(text).replace("&", "&&")

    def setText(self, text: str) -> None:  # noqa: N802 (Qt API)
        super().setText(self._escape(text))

    def text(self) -> str:
        return super().text().replace("&&", "&")


class LiteralTabWidget(QTabWidget):
    """QTabWidget whose tab captions display ampersands literally."""

    @staticmethod
    def _escape(text: str) -> str:
        return str(text).replace("&", "&&")

    @staticmethod
    def _unescape(text: str) -> str:
        return str(text).replace("&&", "&")

    def addTab(self, widget, label):  # noqa: N802 (Qt API)
        return super().addTab(widget, self._escape(label))

    def insertTab(self, index, widget, label):  # noqa: N802 (Qt API)
        return super().insertTab(index, widget, self._escape(label))

    def setTabText(self, index, text):  # noqa: N802 (Qt API)
        super().setTabText(index, self._escape(text))

    def tabText(self, index):  # noqa: N802 (Qt API)
        return self._unescape(super().tabText(index))


def install_style(app: QApplication | None = None) -> None:
    """Install the literal-ampersand proxy style once."""
    app = app or QApplication.instance()
    if app is None:
        return
    if not isinstance(app.style(), StudioProxyStyle):
        app.setStyle(StudioProxyStyle(app.style()))


def apply_theme(app: QApplication | None = None) -> None:
    """Install the proxy style and the shared dark stylesheet."""
    app = app or QApplication.instance()
    if app is None:
        return
    install_style(app)
    if app.styleSheet() != DARK_QSS:
        app.setStyleSheet(DARK_QSS)
    _ensure_font(app)


def _ensure_font(app: QApplication) -> None:
    font = QFont("Segoe UI")
    font.setPixelSize(14)
    app.setFont(font)


# Small helpers used by the window and dialogs ---------------------------------------------------
def section_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("sectionTitle")
    return label


def field_label(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("fieldLabel")
    return label


def card_title(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("cardTitle")
    return label


def card_meta(text: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("cardMeta")
    return label


def divider() -> QWidget:
    line = QWidget()
    line.setObjectName("divider")
    line.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
    return line


def add_field(layout: QVBoxLayout, label: str, widget: QWidget, hint: str | None = None) -> QLabel:
    """Add a compact caption + control pair to an inspector column."""
    caption = field_label(label)
    layout.addWidget(caption)
    layout.addWidget(widget)
    if hint:
        note = QLabel(hint)
        note.setObjectName("fieldHint")
        note.setWordWrap(True)
        layout.addWidget(note)
    return caption
