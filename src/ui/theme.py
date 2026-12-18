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
BG = "#0B0F17"
BG_ELEVATED = "#0E131D"
SURFACE = "#111722"
SURFACE_ALT = "#141B28"
SURFACE_RAISED = "#192233"
BORDER = "#202A3B"
BORDER_STRONG = "#2C3A52"
TEXT = "#EDF2FB"
TEXT_SECONDARY = "#A4B0C5"
TEXT_MUTED = "#748199"
ACCENT = "#6C8CFF"
ACCENT_HOVER = "#839EFF"
ACCENT_PRESSED = "#5878E8"
SUCCESS = "#25D3A4"
SUCCESS_PRESSED = "#14AE85"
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
QLabel#brandTitle { color:#F6F9FF; font-size:19px; font-weight:700; }
QLabel#brandSubtitle { color:$text_muted; font-size:12px; }
QLabel#cardTitle { color:#F1F6FF; font-size:15px; font-weight:600; }
QLabel#cardMeta { color:$text_muted; font-size:12px; }
QLabel#sectionTitle {
  color:#8FA0BC; font-size:11px; font-weight:700; padding-top:6px;
}
QLabel#fieldLabel { color:#8C9BB3; font-size:12px; font-weight:600; }
QLabel#fieldHint { color:$text_muted; font-size:12px; }
QLabel#valueLabel { color:#DCE7FA; font-weight:600; font-size:12px; }
QLabel#statusText { color:#D7E3F8; font-weight:600; }
QLabel#timelineMeta { color:$text_muted; font-size:12px; }
QLabel#contextPill {
  background-color:$surface_alt; color:#C8D9FF; border:1px solid #2B3A57;
  border-radius:13px; padding:5px 12px; font-size:12px; font-weight:600;
}
QLabel#emptyState { color:$text_muted; font-size:13px; font-weight:500; }
QLabel#tableEmpty { color:$text_muted; font-size:13px; font-weight:500; }
QLabel#successLabel { color:$success; font-weight:600; }
QLabel#warningLabel { color:$warning; }
QLabel#badge {
  background:#15243A; color:#A9C0EA; border:1px solid #2A3D5D;
  border-radius:10px; padding:3px 8px; font-size:11px; font-weight:600;
}
QLabel#voxBadge {
  background:#131C2B; color:#92A7C7; border:1px solid #233149;
  border-radius:8px; padding:6px 9px; font-size:12px;
}
QLabel#dropHint { color:$text_muted; font-size:12px; }

/* ---------- Header and navigation ---------- */
QWidget#appHeader {
  background-color:$bg_elevated;
  border-bottom:1px solid $border;
}
QFrame#sidebar {
  background-color:$surface;
  border:1px solid $border;
  border-radius:14px;
}
QScrollArea, QScrollArea > QWidget > QWidget { background:transparent; border:none; }
QWidget#sidebarContent { background:transparent; }
QFrame#divider { background:$border; max-height:1px; min-height:1px; border:none; }
QPushButton#fileButton {
  background:transparent; border:1px solid transparent; border-radius:7px;
  color:#AAB8CE; padding:5px 9px; min-height:28px;
}
QPushButton#fileButton:hover { background:$surface_raised; color:#FFFFFF; }
QPushButton#fileButton::menu-indicator { image:none; width:0px; }

/* ---------- Cards ---------- */
QFrame#pipelineCard, QFrame#previewCard, QFrame#inspectorCard, QFrame#timelineCard {
  background-color:$surface;
  border:1px solid $border;
  border-radius:14px;
}
QFrame#pipelineCard { background-color:#101622; }
QFrame#videoCanvas {
  background-color:#070A10;
  border:1px solid #1D2738;
  border-radius:10px;
}
QFrame#statusBar { background-color:$bg_elevated; border-top:1px solid $border; }

/* ---------- Buttons ---------- */
QPushButton {
  background-color:$surface_raised;
  color:#E8EFFB;
  border:1px solid $border_strong;
  border-radius:8px;
  padding:6px 12px;
  min-height:32px;
  font-size:13px;
  font-weight:500;
}
QPushButton:hover { background-color:#22304A; border-color:#465A80; color:#FFFFFF; }
QPushButton:pressed { background-color:#162033; border-color:#3B4D6E; }
QPushButton:focus { border-color:$accent; }
QPushButton:disabled {
  color:#5F6C82; background-color:#131A26; border-color:#1E2839;
}
QPushButton#primaryButton {
  background-color:$accent; border:1px solid $accent_hover; color:#FFFFFF;
  font-weight:600;
}
QPushButton#primaryButton:hover { background-color:$accent_hover; }
QPushButton#primaryButton:pressed { background-color:$accent_pressed; }
QPushButton#primaryButton:disabled { background-color:#2A365B; border-color:#33436E; color:#8E9CC0; }
QPushButton#pipelineStep {
  background-color:#172134; border-color:#2B3A56; color:#DCE8FB; font-weight:600;
}
QPushButton#pipelineStep:hover { background-color:#1D2C45; border-color:#5676B9; }
QPushButton#renderButton {
  background-color:#117A69; border-color:#1AA88E; color:#F6FFFC; font-weight:600;
}
QPushButton#renderButton:hover { background-color:#13937D; border-color:#2AC3A6; }
QPushButton#renderButton:pressed { background-color:#0D6557; }
QPushButton#renderButton:disabled { background-color:#164039; border-color:#20584D; color:#80AFA5; }
QPushButton#autoDubButton {
  background-color:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #5B78F5, stop:0.55 #7468F4, stop:1 #8A62EE);
  border-color:#8D8CFF; color:#FFFFFF; font-weight:600;
}
QPushButton#autoDubButton:hover {
  background-color:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #6B87FF, stop:0.55 #8479FF, stop:1 #9B74FF);
}
QPushButton#autoDubButton:pressed { background-color:#5A66D8; }
QPushButton#autoDubButton:disabled { background-color:#2F3155; border-color:#41436C; color:#9C9DC1; }
QPushButton#preflightButton {
  background-color:transparent; border-color:#34445F; color:#C4D4F1;
  font-weight:600;
}
QPushButton#preflightButton:hover { background-color:#182338; border-color:$accent; color:#FFFFFF; }
QPushButton#toolButton {
  background-color:transparent; border-color:transparent; color:#9DABC3;
  padding:4px 9px; min-height:30px; font-size:12px; font-weight:500;
}
QPushButton#toolButton:hover { background-color:#1B2639; border-color:#2A3952; color:#EAF1FF; }
QPushButton#toolButton:pressed { background-color:#141D2C; }
QPushButton#toolButton:disabled { color:#4F5B70; background:transparent; border-color:transparent; }
QPushButton#sidebarButton, QToolButton#sidebarButton {
  background-color:transparent; border:1px solid transparent; color:#B4C2D9;
  padding:4px 10px; min-height:26px; text-align:left; font-weight:500;
}
QPushButton#sidebarButton:hover, QToolButton#sidebarButton:hover {
  background-color:#182235; border:1px solid #263550; color:#FFFFFF;
}
QPushButton#sidebarButton:pressed, QToolButton#sidebarButton:pressed { background-color:#121A2A; }
QPushButton#sidebarButton:disabled, QToolButton#sidebarButton:disabled {
  color:#546178; background:transparent; border:1px solid transparent;
}
QPushButton#sidebarButtonPrimary, QToolButton#sidebarButtonPrimary {
  background-color:#192A47; border:1px solid #2C4673; color:#EAF2FF;
  padding:4px 10px; min-height:28px; text-align:left; font-weight:600;
}
QPushButton#sidebarButtonPrimary:hover, QToolButton#sidebarButtonPrimary:hover {
  background-color:#223A62; border:1px solid #4D70B7;
}
QPushButton#sidebarButtonPrimary:disabled, QToolButton#sidebarButtonPrimary:disabled {
  background-color:#172133; border:1px solid #22324D; color:#66748E;
}
QPushButton#newTabButton {
  background-color:transparent; border:1px dashed #2B3950; color:#8796AE;
  padding:4px 10px; min-height:28px; font-size:12px;
}
QPushButton#newTabButton:hover { background-color:#151F2F; border-color:#465C83; color:#DCE8FB; }
QPushButton#smallButton {
  padding:3px 9px; min-height:28px; font-size:12px;
}
QPushButton#rowActionButton {
  padding:1px 7px; min-height:24px; font-size:11px;
  background-color:#1A263B; border-color:#2A3B58; border-radius:6px;
}
QPushButton#rowActionButton:hover { background-color:#223452; border-color:#41609A; }

/* ---------- Inputs ---------- */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit, QDateEdit, QTimeEdit {
  background-color:$surface_alt;
  color:#EEF4FF;
  border:1px solid $border_strong;
  border-radius:8px;
  padding:5px 10px;
  min-height:32px;
  selection-background-color:$accent_pressed;
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover,
QTextEdit:hover, QPlainTextEdit:hover { border-color:#3A4B69; }
QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QTextEdit:focus, QPlainTextEdit:focus { border-color:$accent; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {
  color:#637089; background-color:#111824; border-color:#1D2738;
}
QComboBox { padding-right:28px; }
QComboBox::drop-down { border:0; width:26px; }
QComboBox::down-arrow { image:url($chevron_down); width:12px; height:12px; }
QComboBox QAbstractItemView {
  background-color:$surface_alt; color:#EEF4FF; border:1px solid $border_strong;
  border-radius:8px; selection-background-color:#2B4270; outline:0; padding:4px;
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
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover { background-color:#1D2940; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image:url($chevron_up); width:9px; height:9px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image:url($chevron_down); width:9px; height:9px; }
QPlainTextEdit, QTextEdit { background-color:#080B12; }
QPlainTextEdit#logView { padding:10px; font-family:'Cascadia Mono','Consolas'; font-size:12px; }

/* ---------- Checkboxes and sliders ---------- */
QCheckBox { spacing:9px; color:#C7D3E8; }
QCheckBox::indicator, QRadioButton::indicator { width:17px; height:17px; }
QCheckBox::indicator:unchecked {
  background-color:$surface_alt; border:1px solid #43536F; border-radius:4px;
}
QCheckBox::indicator:unchecked:hover { border-color:#6B82AE; background-color:#182338; }
QCheckBox::indicator:checked {
  background-color:$accent; border:1px solid $accent_hover; border-radius:4px;
  image:url($check);
}
QRadioButton::indicator:unchecked {
  background-color:$surface_alt; border:1px solid #43536F; border-radius:8px;
}
QRadioButton::indicator:checked {
  background-color:$accent; border:1px solid $accent_hover; border-radius:8px;
  image:url($radio);
}
QSlider::groove:horizontal { height:5px; background:#273247; border-radius:2px; }
QSlider::sub-page:horizontal { background-color:$accent; border-radius:2px; }
QSlider::handle:horizontal {
  background-color:#E9F0FF; width:14px; height:14px; margin:-5px 0;
  border:2px solid $accent; border-radius:7px;
}
QSlider::handle:horizontal:hover { background-color:#FFFFFF; border-color:#93ACFF; }

/* ---------- Tabs ---------- */
QTabWidget::pane { background:transparent; border:none; top:6px; }
QTabBar::tab {
  background:transparent; color:#8796AE; border:none;
  border-bottom:2px solid transparent;
  padding:8px 8px; margin-right:0px; font-size:12px; font-weight:600;
}
QTabBar::tab:hover:!selected { color:#D4E0F5; background:#131C2B; }
QTabBar::tab:selected { color:#F2F7FF; border-bottom:2px solid $accent; }
QTabBar#projectTabBar::tab {
  background:transparent; color:#7F8DA5; border:1px solid transparent;
  border-radius:8px; padding:6px 14px; margin-right:4px; min-width:92px;
  font-size:12px; font-weight:600;
}
QTabBar#projectTabBar::tab:hover:!selected { color:#C8D6ED; background:#111A28; }
QTabBar#projectTabBar::tab:selected {
  background-color:$surface_alt; color:#F0F5FF; border-color:#2A3956;
  border-bottom:2px solid $accent;
}
QTabBar#projectTabBar::close-button {
  image:url($close); subcontrol-position:right; width:14px; height:14px;
}
QTabBar#projectTabBar::close-button:hover { image:url($close); background:#2A354A; border-radius:6px; }

/* ---------- Tables and lists ---------- */
QHeaderView::section {
  background-color:#141D2C; color:#93A4BF; padding:8px 10px;
  border:0; border-right:1px solid #1D283A; border-bottom:1px solid $border;
  font-size:11px; font-weight:700;
}
QTableWidget, QTableView {
  background-color:#0F1520; alternate-background-color:#111925;
  border:1px solid $border; border-radius:9px;
  gridline-color:#1B2536; selection-background-color:#223A63;
  selection-color:#F4F8FF; outline:0;
}
QTableWidget::item, QTableView::item { padding:3px 7px; border:0; }
QTableWidget::item:selected, QTableView::item:selected {
  background-color:#223A63; color:#FFFFFF;
}
QTableCornerButton::section { background-color:#141D2C; border:none; }
QListWidget {
  background-color:#0F1520; border:1px solid $border; border-radius:9px;
  padding:6px; outline:0;
}
QListWidget::item { padding:8px 10px; border-radius:6px; color:#B8C6DD; }
QListWidget::item:hover { background-color:#172235; color:#F2F7FF; }
QListWidget::item:selected { background-color:#223A63; color:#FFFFFF; }
QTreeWidget, QTreeView {
  background-color:#0F1520; alternate-background-color:#111925;
  border:1px solid $border; border-radius:9px; outline:0;
}
QTreeWidget::item, QTreeView::item { padding:6px 8px; border-radius:5px; }
QTreeWidget::item:hover, QTreeView::item:hover { background-color:#172235; }
QTreeWidget::item:selected, QTreeView::item:selected { background-color:#223A63; color:#FFFFFF; }

/* ---------- Progress and scrollbars ---------- */
QProgressBar {
  background-color:#141D2C; border:none; border-radius:3px;
  text-align:center; min-height:6px; max-height:6px; color:transparent;
}
QProgressBar::chunk {
  background-color:qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #5677F0, stop:1 #8A7BFF);
  border-radius:3px;
}
QScrollBar:vertical { background:transparent; width:10px; margin:2px; }
QScrollBar:horizontal { background:transparent; height:10px; margin:2px; }
QScrollBar::handle:vertical {
  background-color:#2A3750; min-height:28px; border-radius:4px;
}
QScrollBar::handle:horizontal {
  background-color:#2A3750; min-width:28px; border-radius:4px;
}
QScrollBar::handle:hover { background-color:#425576; }
QScrollBar::add-line, QScrollBar::sub-line { width:0px; height:0px; background:transparent; border:none; }
QScrollBar::add-page, QScrollBar::sub-page { background:transparent; }
QAbstractScrollArea::corner { background:transparent; }

/* ---------- Menus, tooltips, splitters ---------- */
QMenuBar { background-color:$bg_elevated; color:#B7C5DC; border-bottom:1px solid $border; }
QMenuBar::item { background:transparent; padding:5px 9px; border-radius:5px; }
QMenuBar::item:selected { background-color:$surface_raised; color:#FFFFFF; }
QMenu {
  background-color:$surface_alt; color:#DDE7F7; border:1px solid $border_strong;
  padding:6px; border-radius:8px;
}
QMenu::item { padding:7px 26px 7px 12px; border-radius:5px; }
QMenu::item:selected { background-color:#24385A; color:#FFFFFF; }
QMenu::separator { height:1px; background:$border; margin:5px 8px; }
QToolTip {
  background-color:#1B263B; color:#F3F7FF; border:1px solid #40547A;
  padding:5px 8px; border-radius:5px;
}
QSplitter::handle { background:transparent; }
QSplitter::handle:horizontal { width:10px; }
QSplitter::handle:vertical { height:10px; }
QSplitter::handle:hover { background-color:#1A2639; }

/* ---------- Legacy/utility selectors kept for dialogs ---------- */
QPushButton#alertButton { color:#FFD5DA; border-color:#6D3844; background-color:#3B1F27; }
QPushButton#alertButton:hover { background-color:#4D2731; border-color:#9A4C5B; }
QFrame#videoPlaceholder, QLabel#videoPlaceholder {
  background-color:#080C13; color:#7888A2;
  border:1px dashed #2B3B57; border-radius:10px; padding:24px;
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
