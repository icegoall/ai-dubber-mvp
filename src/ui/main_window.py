from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt, QUrl, QTimer, QRect
from PySide6.QtGui import QKeySequence, QShortcut, QPainter, QPen, QColor, QIcon, QFont
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
    QFileDialog, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QPushButton,
    QProgressBar, QPlainTextEdit, QSlider, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget, QHeaderView, QTabWidget,
    QDoubleSpinBox, QSpinBox, QColorDialog, QDialog, QListWidget, QLineEdit,
    QFormLayout, QGroupBox, QSizePolicy, QStyledItemDelegate, QScrollArea,
    QFrame, QGridLayout, QToolButton, QStackedLayout)
from PySide6.QtWidgets import QAbstractButton

from src.timeline import load_timeline, new_segment, save_timeline
from src.audio_mixer import MixConfig
from src.audio_separator import demucs_available
from src.preflight import check_ready_to_render
from src.project_store import (save_project, load_project, save_preset, load_preset, delete_preset, list_presets,
    PRESET_KEYS, PresetError)
from src.session_guard import SessionGuard, CRASHED, RUNNING_ELSEWHERE
from src.series_profile import list_series, load_series
from .series_dialog import SeriesDialog
from .batch_dialog import BatchDialog
from .sync_dialog import StartTimeDialog, MissedPartsDialog
from .read_screen_dialog import ReadScreenDialog
from .voice_sampler_dialog import VoiceSamplerDialog
from .crowd_dialog import CrowdDialog
from .preset_dialog import PresetManagerDialog
from src.voice_profiles import list_voice_profiles
from src.voxcpm_engine import voxcpm_status
from src.app_settings import (DEFAULT_KEEP_ORIGINAL_VOCALS, DEFAULT_SEPARATION_MODE,
    DEFAULT_SUBTITLE_COLOR, burn_subs_from_settings, get_app_root, get_resource_root,
    load_settings, mix_config_from_settings, settings_path, subtitle_style_from_settings)
from .settings_dialog import SettingsDialog
from .workers import WorkerHandle
from .tabs_mixin import TabsMixin
from .theme import (DARK_QSS, LOW_SPEC_QSS, apply_theme, section_label, field_label,
    card_title, card_meta, divider, add_field, LiteralButton, LiteralTabWidget)
from .icons import decorate, icon

ROOT = get_app_root()
TIMELINE = ROOT / "temp/timeline.json"
OUTPUT = ROOT / "output/dubbed.mp4"
AUTOSAVE = ROOT / "temp/autosave.dubproj.json"

class SubtitleTextDelegate(QStyledItemDelegate):
    """Keep CJK and Khmer text legible in both cells and inline editors."""
    def __init__(self, pixel_size: int, family: str, parent=None):
        super().__init__(parent)
        self.pixel_size = pixel_size
        self.family = family

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        if editor is not None:
            font = QFont(self.family)
            font.setPixelSize(self.pixel_size)
            editor.setFont(font)
            editor.setStyleSheet(
                f"font-family:'{self.family}','Leelawadee UI','Segoe UI';"
                f"font-size:{self.pixel_size}px; padding:2px 6px;"
            )
        return editor

def get_app_icon() -> QIcon:
    assets = get_resource_root() / "assets"
    for name in ("icon.ico", "icon.png"):
        path = assets / name
        if path.is_file():
            icon = QIcon(str(path))
            if not icon.isNull():
                return icon
    return QIcon()

class CoverOverlay(QWidget):
    def __init__(self,parent):
        super().__init__(parent); self.box=None; self.setAttribute(Qt.WA_TransparentForMouseEvents); self.setAttribute(Qt.WA_TranslucentBackground)
    def paintEvent(self,event):
        if not self.box:return
        p=QPainter(self); p.setPen(QPen(QColor(120,170,255),2,Qt.DashLine)); p.setBrush(QColor(70,120,230,70)); p.drawRect(self.box)

class MainWindow(TabsMixin, QMainWindow):
    def __init__(self):
        app = QApplication.instance()
        if app:
            base_font = QFont("Segoe UI")
            base_font.setPixelSize(14)
            app.setFont(base_font)
        super().__init__()
        icon=get_app_icon()
        if not icon.isNull():
            self.setWindowIcon(icon)
            app=QApplication.instance()
            if app:app.setWindowIcon(icon)
        self.settings_path=settings_path();self.settings=load_settings(self.settings_path)
        self.setWindowTitle("AI Dubber Studio")
        self.resize(1440, 940)
        self.video_path = ""
        self.srt_path = ""
        self.last_render = None
        self.session_guard = None
        self._blocked = False
        self.segments: list[dict[str, Any]] = []
        self.worker_handle: WorkerHandle | None = None
        self._loading_table = False
        self._dirty = False
        self._history=[]; self._redo=[]; self._history_state=[]; self.preflight_issues=[]; self.project_path=None
        root = QWidget(); self.setCentralWidget(root)
        shell = QVBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self._tabs_ready = False
        self._build_header(shell)
        self._build_tab_strip(shell)

        body = QHBoxLayout()
        body.setContentsMargins(18, 6, 18, 4)
        body.setSpacing(14)
        body.addWidget(self._build_sidebar())

        content = QVBoxLayout()
        content.setSpacing(12)
        content.addWidget(self._build_pipeline_card())
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(10)
        self.split.addWidget(self._build_preview_card())
        self.split.addWidget(self._build_inspector_card())
        self.split.setStretchFactor(0, 3)
        self.split.setStretchFactor(1, 2)
        self.split.setSizes([720, 430])
        content.addWidget(self.split, 2)
        content.addWidget(self._build_timeline_card(), 3)
        body.addLayout(content, 1)
        shell.addLayout(body, 1)
        self._build_status_bar(shell)
        self.refresh_context_pill()
        self.load_btn.clicked.connect(self.choose_video); self.srt_btn.clicked.connect(self.choose_srt); self.read_screen_btn.clicked.connect(self.open_read_screen); self.output_btn.clicked.connect(self.open_output); self.apply_voice.clicked.connect(self.apply_all_voice); self.add_btn.clicked.connect(self.add_row); self.del_btn.clicked.connect(self.delete_row); self.reload_btn.clicked.connect(self.reload)
        self.settings_btn.clicked.connect(self.open_settings)
        self.save_project_btn.clicked.connect(self.save_project_dialog); self.open_project_btn.clicked.connect(self.open_project_dialog); self.preflight_btn.clicked.connect(lambda: self.start_job("check"))
        self.series_btn.clicked.connect(self.open_series_dialog); self.batch_btn.clicked.connect(self.open_batch_dialog); self.active_series.currentIndexChanged.connect(self.mark_dirty)
        self.preset_apply.clicked.connect(self.apply_selected_preset); self.preset_save.clicked.connect(self.save_preset_dialog); self.preset_delete.clicked.connect(self.delete_selected_preset); self.preset_manage.clicked.connect(self.open_preset_manager)
        self.merge_btn.clicked.connect(self.merge_selected); self.split_btn.clicked.connect(self.split_selected); self.find_btn.clicked.connect(self.show_find_replace); self.undo_btn.clicked.connect(self.undo); self.redo_btn.clicked.connect(self.redo)
        self.sync_btn.clicked.connect(self.open_sync_dialog); self.missed_btn.clicked.connect(self.open_missed_dialog)
        self.crowd_btn.clicked.connect(self.open_crowd_dialog);self.manage_voices.clicked.connect(self.open_voice_manager);self.tts_engine.currentIndexChanged.connect(self.mark_dirty)
        self.text_color_btn.clicked.connect(self.pick_text_color); self.cover_color_btn.clicked.connect(self.pick_cover_color); self.clear_log_btn.clicked.connect(self.log.clear); self.export_log_btn.clicked.connect(self.export_log)
        self.shortcuts=[]
        for key,fn in (("Ctrl+S",self.save_project_dialog),("Ctrl+Z",self.undo),("Ctrl+Y",self.redo),("Ctrl+F",self.show_find_replace)):
            sc=QShortcut(QKeySequence(key),self); sc.activated.connect(fn); self.shortcuts.append(sc)
        self.autosave_timer=QTimer(self); self.autosave_timer.setInterval(120000); self.autosave_timer.timeout.connect(self.autosave)
        if self.settings.autosave_enabled:self.autosave_timer.start()
        self.refresh_presets()
        self.refresh_series()
        for widget in (self.voice,self.separation,self.duck_strength,self.cover_mode,self.quality,self.final_speed): widget.currentIndexChanged.connect(self.mark_dirty)
        for widget in (self.keep_vocals,self.ducking,self.original_gaps,self.burn_subs,self.cover_enabled): widget.toggled.connect(self.mark_dirty)
        for widget in (self.bgm_slider,self.voice_slider,self.font_size,self.outline,self.margin_slider,self.opacity_slider,*self.box_sliders.values()): widget.valueChanged.connect(self.mark_dirty)
        self.min_gap.valueChanged.connect(self.mark_dirty); self.max_tts_speed.valueChanged.connect(self.mark_dirty); self.subtitle_font.currentTextChanged.connect(self.mark_dirty); self.output_name.textChanged.connect(self.mark_dirty)
        if TIMELINE.exists(): self.load_segments()
        self._history_state=json.loads(json.dumps(self.segments))
        self.update_source_toggle()
        self.apply_settings(self.settings)
        self._tabs_ready=True
        # The first tab adopts what startup just loaded (timeline file, video and settings); loading
        # an empty tab here would drop those rows from the window and a later save would erase the file.
        first=self.tab_manager.current
        self._capture_into(first)
        if self.segments: self.tab_manager.workspace(first).retarget(first.segments)
        self._load_from(first)
        self._start_session()

    # ---- visual shell --------------------------------------------------------------------------
    def _build_header(self, shell):
        header = QWidget()
        header.setObjectName("appHeader")
        header.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        header.setFixedHeight(58)
        row = QHBoxLayout(header)
        row.setContentsMargins(18, 0, 18, 0)
        row.setSpacing(12)

        logo = QLabel()
        logo.setFixedSize(38, 38)
        logo_icon = self.windowIcon()
        if logo_icon.isNull():
            logo_icon = get_app_icon()
        if not logo_icon.isNull():
            logo.setPixmap(logo_icon.pixmap(38, 38))
        row.addWidget(logo, 0, Qt.AlignmentFlag.AlignVCenter)

        titles = QVBoxLayout()
        titles.setSpacing(0)
        title = QLabel("AI Dubber Studio")
        title.setObjectName("brandTitle")
        subtitle = QLabel("Khmer dubbing workstation")
        subtitle.setObjectName("brandSubtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        row.addLayout(titles)
        row.addStretch(1)

        self.file_btn = QPushButton("File  ▾")
        self.file_btn.setObjectName("fileButton")
        self.file_btn.setToolTip("Project, session and tab commands")
        row.addWidget(self.file_btn)

        self.context_pill = QLabel("Checking model and hardware…")
        self.context_pill.setObjectName("contextPill")
        self.context_pill.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self.context_pill.setToolTip(
            "Active Gemini model and detected hardware. Hardware detection does not load CUDA or PyTorch."
        )
        row.addWidget(self.context_pill)
        shell.addWidget(header)

    def _build_tab_strip(self, shell):
        strip = QWidget()
        strip.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(strip)
        row.setContentsMargins(18, 3, 18, 0)
        row.setSpacing(8)
        self._init_tabs(row)
        self.tab_bar.setObjectName("projectTabBar")
        self.new_tab_btn = decorate(QPushButton("New Tab"), "plus", "#8796AE", 14)
        self.new_tab_btn.setObjectName("newTabButton")
        self.new_tab_btn.setToolTip("Open another project in a new tab (Ctrl+T)")
        self.new_tab_btn.clicked.connect(self.new_tab)
        row.insertWidget(1, self.new_tab_btn)
        row.addStretch(1)
        self.menuBar().setVisible(False)
        menu_actions = self.menuBar().actions()
        if menu_actions and menu_actions[0].menu() is not None:
            self.file_btn.setMenu(menu_actions[0].menu())
        shell.addWidget(strip)

    def _build_sidebar(self):
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        sidebar.setFixedWidth(246)
        outer = QVBoxLayout(sidebar)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setObjectName("sidebarScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("sidebarContent")
        col = QVBoxLayout(content)
        col.setContentsMargins(14, 12, 14, 12)
        col.setSpacing(4)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        full_width = (QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        def add_action(button, icon_name, color="#9FB2D0"):
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            decorate(button, icon_name, color, 16)
            button.setSizePolicy(*full_width)
            button.setMinimumHeight(36)
            col.addWidget(button)

        col.addWidget(section_label("PROJECT"))
        self.load_btn = QToolButton()
        self.load_btn.setText("Load Video")
        self.load_btn.setObjectName("sidebarButtonPrimary")
        self.load_btn.setToolTip("Choose a video or audio file to dub")
        self.srt_btn = QToolButton()
        self.srt_btn.setText("Import SRT")
        self.srt_btn.setObjectName("sidebarButton")
        self.srt_btn.setToolTip("Import an existing SubRip subtitle file")
        self.read_screen_btn = QToolButton()
        self.read_screen_btn.setText("Read Screen (OCR)")
        self.read_screen_btn.setObjectName("sidebarButton")
        self.read_screen_btn.setToolTip("Detect burned-in subtitles with OCR")
        self.open_project_btn = QToolButton()
        self.open_project_btn.setText("Open Project")
        self.open_project_btn.setObjectName("sidebarButton")
        self.save_project_btn = QToolButton()
        self.save_project_btn.setText("Save Project")
        self.save_project_btn.setObjectName("sidebarButton")
        for button, name in (
            (self.load_btn, "film"), (self.srt_btn, "subtitles"),
            (self.read_screen_btn, "scan"), (self.open_project_btn, "folder-open"),
            (self.save_project_btn, "save"),
        ):
            add_action(button, name, "#EAF2FF" if button is self.load_btn else "#9FB2D0")

        col.addSpacing(4)
        col.addWidget(divider())
        col.addSpacing(4)
        col.addWidget(section_label("LIBRARY"))
        col.addWidget(field_label("Preset"))
        self.presets = QComboBox()
        self.presets.setSizePolicy(*full_width)
        self.presets.setToolTip("Saved audio, subtitle and delivery presets")
        col.addWidget(self.presets)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.preset_apply = QPushButton("Apply")
        self.preset_apply.setObjectName("smallButton")
        self.preset_manage = QPushButton("Manage")
        self.preset_manage.setObjectName("smallButton")
        row.addWidget(self.preset_apply, 1)
        row.addWidget(self.preset_manage, 1)
        col.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.preset_save = QPushButton("Save As")
        self.preset_save.setObjectName("smallButton")
        self.preset_delete = QPushButton("Delete")
        self.preset_delete.setObjectName("smallButton")
        row.addWidget(self.preset_save, 1)
        row.addWidget(self.preset_delete, 1)
        col.addLayout(row)
        self.preset_save.setToolTip("Save the current studio setup as a reusable preset")
        self.preset_delete.setToolTip("Delete the selected preset")
        self.preset_manage.setToolTip("Rename, import or remove presets")

        col.addSpacing(4)
        col.addWidget(field_label("Series"))
        self.active_series = QComboBox()
        self.active_series.setSizePolicy(*full_width)
        self.active_series.setToolTip("Apply a series glossary for consistent names and voices")
        col.addWidget(self.active_series)
        self.series_btn = QToolButton()
        self.series_btn.setText("Series Glossary")
        self.series_btn.setObjectName("sidebarButton")
        self.series_btn.setToolTip("Edit series terms, preferred spellings and voice overrides")
        add_action(self.series_btn, "book")
        self.batch_btn = QToolButton()
        self.batch_btn.setText("Batch Automate")
        self.batch_btn.setObjectName("sidebarButton")
        self.batch_btn.setToolTip("Dub a whole folder of episodes unattended")
        add_action(self.batch_btn, "layers")

        col.addStretch(1)
        col.addWidget(divider())
        col.addSpacing(2)
        col.addWidget(section_label("APPLICATION"))
        self.settings_btn = QToolButton()
        self.settings_btn.setText("Settings")
        self.settings_btn.setObjectName("sidebarButton")
        self.settings_btn.setToolTip("API keys, models, FFmpeg and hardware diagnostics")
        add_action(self.settings_btn, "settings")

        self.project_tools_buttons = [
            self.load_btn, self.srt_btn, self.read_screen_btn,
            self.open_project_btn, self.save_project_btn, self.preset_apply,
            self.preset_save, self.preset_delete, self.preset_manage, self.series_btn,
            self.batch_btn, self.settings_btn,
        ]
        return sidebar

    def _build_pipeline_card(self):
        card = QFrame()
        card.setObjectName("pipelineCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(card)
        col.setContentsMargins(16, 6, 16, 6)
        col.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(card_title("Production pipeline"))
        hint = QLabel("Transcribe  →  Translate  →  Synthesize  →  Render")
        hint.setObjectName("cardMeta")
        hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        top.addWidget(hint)
        top.addStretch(1)
        self.preflight_btn = decorate(QPushButton("Ready to Render"), "check-circle", "#B5C6E4", 15)
        self.preflight_btn.setObjectName("preflightButton")
        self.preflight_btn.setToolTip("Check timings, missing voice clips and render readiness")
        self.preflight_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        top.addWidget(self.preflight_btn)
        col.addLayout(top)

        steps = QHBoxLayout()
        steps.setSpacing(8)
        self.step_buttons = []
        specs = (
            ("1. Transcribe", "transcribe", "subtitles", "#B4C7EE", "Transcribe speech from the loaded video"),
            ("2. Translate", "translate", "book", "#B4C7EE", "Translate the dialogue into Khmer"),
            ("3. Generate TTS", "tts", "mic", "#B4C7EE", "Synthesize Khmer speech for the dialogue rows"),
            ("4. Render MP4", "render", "download", "#DDFBF4", "Render the final dubbed video"),
        )
        for label, action, icon_name, icon_color, tip in specs:
            button = decorate(QPushButton(label), icon_name, icon_color, 15)
            button.setObjectName("renderButton" if action == "render" else "pipelineStep")
            button.setToolTip(tip)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            button.clicked.connect(lambda checked=False, a=action: self.start_job(a))
            self.step_buttons.append(button)
            steps.addWidget(button)
        self.run_btn = decorate(QPushButton("Auto-Dub All (1→4)"), "sparkles", "#FFFFFF", 16)
        self.run_btn.setObjectName("autoDubButton")
        self.run_btn.setToolTip("Run Transcribe, Translate, Generate TTS and Render in one pass")
        self.run_btn.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.run_btn.clicked.connect(lambda: self.start_job("run_all"))
        self.step_buttons.append(self.run_btn)
        steps.addWidget(self.run_btn)
        steps.addStretch(1)
        col.addLayout(steps)

        self.top_toolbar_buttons = list(self.project_tools_buttons) + [self.preflight_btn, *self.step_buttons]
        return card

    def _build_preview_card(self):
        card = QFrame()
        card.setObjectName("previewCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 8, 14, 8)
        col.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(card_title("Preview monitor"))
        self.preview_file_label = QLabel("No media loaded")
        self.preview_file_label.setObjectName("cardMeta")
        self.preview_file_label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        top.addWidget(self.preview_file_label)
        top.addStretch(1)
        col.addLayout(top)

        self.video_canvas = QFrame()
        self.video_canvas.setObjectName("videoCanvas")
        self.video_canvas.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.video_canvas.setMinimumHeight(160)
        self.video_canvas.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        # Keep the placeholder on its own stack page. A QLabel parented directly to
        # QVideoWidget is painted behind the native video surface on Windows, which left
        # an empty black monitor with no "No Video Loaded" guidance.
        self.canvas_stack = QStackedLayout(self.video_canvas)
        self.canvas_stack.setContentsMargins(1, 1, 1, 1)
        self.video_widget = QVideoWidget()
        self.video_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.video_placeholder = QLabel(
            "No Video Loaded\n\nDrop a video or SRT file here, or click Load Video.",
        )
        self.video_placeholder.setObjectName("videoPlaceholder")
        self.video_placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video_placeholder.setWordWrap(True)
        self.video_placeholder.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.canvas_stack.addWidget(self.video_widget)
        self.canvas_stack.addWidget(self.video_placeholder)
        self.canvas_stack.setCurrentWidget(self.video_placeholder)
        self.video_widget.installEventFilter(self)
        col.addWidget(self.video_canvas, 1)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.play_btn = decorate(QPushButton("Play"), "play", "#FFFFFF", 14)
        self.play_btn.setObjectName("primaryButton")
        self.play_btn.setMinimumWidth(86)
        self.play_btn.setToolTip("Play or pause the preview")
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setToolTip("Seek through the preview")
        self.time_label = QLabel("00:00.000 / 00:00.000")
        self.time_label.setObjectName("valueLabel")
        self.time_label.setMinimumWidth(148)
        self.source_btn = QPushButton("Original Video")
        self.source_btn.setToolTip("Switch between the source video and the last dubbed output")
        controls.addWidget(self.play_btn)
        controls.addWidget(self.seek, 1)
        controls.addWidget(self.time_label)
        controls.addWidget(self.source_btn)
        col.addLayout(controls)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.video_widget)
        self.setAcceptDrops(True)
        self.player.positionChanged.connect(self.on_position)
        self.player.durationChanged.connect(self.on_duration)
        self.player.playbackStateChanged.connect(self.on_playback_state_changed)
        self.play_btn.clicked.connect(self.toggle_play)
        self.seek.sliderMoved.connect(self.player.setPosition)
        self.source_btn.clicked.connect(self.toggle_source)
        self.playback_timer = QTimer(self)
        self.playback_timer.setInterval(250)
        self.playback_timer.timeout.connect(self.update_playback_progress)
        self.playback_timer.stop()
        self.player.pause()
        return card

    def _build_inspector_card(self):
        card = QFrame()
        card.setObjectName("inspectorCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 8, 14, 8)
        col.setSpacing(6)
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(card_title("Inspector"))
        hint = QLabel("Voices, mix, subtitles & delivery")
        hint.setObjectName("cardMeta")
        hint.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        top.addWidget(hint)
        top.addStretch(1)
        col.addLayout(top)

        self.tabs = LiteralTabWidget()
        self.tabs.setObjectName("inspectorTabs")
        self.tabs.setUsesScrollButtons(True)
        col.addWidget(self.tabs, 1)
        defaults = self.settings
        mix_defaults = mix_config_from_settings(defaults)
        style_defaults = subtitle_style_from_settings(defaults)
        page_margins = (0, 8, 0, 4)

        audio_tab = QWidget()
        av = QVBoxLayout(audio_tab)
        av.setContentsMargins(*page_margins)
        av.setSpacing(6)
        av.addWidget(section_label("SPEECH SYNTHESIS"))
        self.tts_engine = QComboBox()
        self.tts_engine.addItem("Edge-TTS (Native Khmer, no API quota)", "edge-tts")
        self.tts_engine.addItem("Gemini TTS (Natural Khmer, API quota)", "gemini-3.8-flash-tts")
        self.tts_engine.addItem("VoxCPM2 (Local Clone/Design)", "voxcpm2")
        add_field(av, "TTS engine", self.tts_engine)
        self.voxcpm_badge = QLabel(voxcpm_status())
        self.voxcpm_badge.setObjectName("voxBadge")
        self.voxcpm_badge.setWordWrap(True)
        av.addWidget(self.voxcpm_badge)
        av.addWidget(field_label("Voice"))
        voices = QHBoxLayout()
        voices.setSpacing(6)
        self.voice = QComboBox()
        self.voice.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.refresh_voice_profiles()
        self.apply_voice = QPushButton("Apply to All Rows")
        self.apply_voice.setObjectName("smallButton")
        voices.addWidget(self.voice, 1)
        voices.addWidget(self.apply_voice)
        av.addLayout(voices)
        self.manage_voices = QPushButton("Capture / Manage Voices")
        self.manage_voices.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        av.addWidget(self.manage_voices)
        av.addSpacing(4)
        av.addWidget(divider())
        av.addSpacing(2)
        av.addWidget(section_label("AUDIO MIX"))
        self.separation = QComboBox()
        self.separation.addItem("Keep original quietly under Khmer", "center_cancel")
        self.separation.addItem("Demucs BGM+SFX", "demucs_bgm")
        self.separation.addItem("Demucs SFX Only", "demucs_sfx_only")
        self.separation.setCurrentIndex(max(0, self.separation.findData(DEFAULT_SEPARATION_MODE)))
        add_field(av, "Audio separation", self.separation)
        self.demucs_status = QLabel(
            "Demucs detected" if demucs_available() else "Demucs unavailable — keeping original audio"
        )
        self.demucs_status.setObjectName("fieldHint")
        self.demucs_status.setWordWrap(True)
        av.addWidget(self.demucs_status)
        self.keep_vocals = QCheckBox("Keep Original Vocals")
        self.keep_vocals.setChecked(DEFAULT_KEEP_ORIGINAL_VOCALS)
        av.addWidget(self.keep_vocals)
        self.bgm_slider, self.bgm_value = self._volume_slider(
            av, "Original volume", round(mix_defaults.bgm_volume * 100), 0, 150, lambda v: v / 100
        )
        self.voice_slider, self.voice_value = self._volume_slider(
            av, "Voice volume", round(mix_defaults.voice_volume * 100), 0, 200, lambda v: v / 100
        )
        self.ducking = QCheckBox("Auto-Ducking")
        self.ducking.setChecked(mix_defaults.ducking_enabled)
        av.addWidget(self.ducking)
        self.duck_strength = QComboBox()
        self.duck_strength.addItems(["Light", "Medium", "Strong"])
        self.duck_strength.setCurrentText(mix_defaults.ducking_strength.title())
        add_field(av, "Ducking strength", self.duck_strength)
        self.original_gaps = QCheckBox("Original Sound in Gaps")
        av.addWidget(self.original_gaps)
        preview_button = QPushButton("Preview selected row")
        preview_button.clicked.connect(self.preview_row)
        av.addWidget(preview_button)
        self.min_gap = QDoubleSpinBox()
        self.min_gap.setRange(.5, 10)
        self.min_gap.setSingleStep(.25)
        self.min_gap.setDecimals(2)
        self.min_gap.setValue(1.5)
        self.min_gap.setToolTip("Only restore source audio in silent dialogue gaps at least this long.")
        self.max_tts_speed = QDoubleSpinBox()
        self.max_tts_speed.setRange(1.0, 1.5)
        self.max_tts_speed.setSingleStep(.05)
        self.max_tts_speed.setDecimals(2)
        self.max_tts_speed.setValue(1.5)
        self.max_tts_speed.setToolTip(
            "Preflight warns when a TTS clip must be time-stretched beyond this speed multiplier to fit "
            "its subtitle slot. Higher compression may make speech sound faster."
        )
        add_field(av, "Minimum gap duration (s)", self.min_gap)
        add_field(
            av, "Max TTS speed-up (x)", self.max_tts_speed,
            "Preflight flags rows that need faster speech than this limit.",
        )
        self.tabs.addTab(audio_tab, "Audio & Voices")

        visual = QWidget()
        vv = QVBoxLayout(visual)
        vv.setContentsMargins(*page_margins)
        vv.setSpacing(6)
        vv.addWidget(section_label("SUBTITLES"))
        self.burn_subs = QCheckBox("Burn-in Khmer Subtitles")
        self.burn_subs.setChecked(burn_subs_from_settings(defaults))
        vv.addWidget(self.burn_subs)
        self.subtitle_font = QComboBox()
        self.subtitle_font.setEditable(True)
        self.subtitle_font.addItems(["Leelawadee UI", "Khmer OS Battambang", "Segoe UI"])
        self.subtitle_font.setCurrentText(style_defaults["font"])
        add_field(vv, "Subtitle font", self.subtitle_font)
        self.font_size = QSpinBox()
        self.font_size.setRange(12, 120)
        self.font_size.setValue(int(style_defaults["font_size"]))
        add_field(vv, "Font size", self.font_size)
        self.text_color = style_defaults["color"]
        self.text_color_btn = QPushButton("Text Color")
        self.text_color_btn.setToolTip("Choose the subtitle fill colour")
        add_field(vv, "Text color", self.text_color_btn)
        self.outline = QSpinBox()
        self.outline.setRange(0, 10)
        self.outline.setValue(int(style_defaults["outline"]))
        add_field(vv, "Outline width", self.outline)
        margin_head = QHBoxLayout()
        margin_head.addWidget(field_label("Vertical position (MarginV)"))
        margin_head.addStretch(1)
        self.margin_value = QLabel(str(int(style_defaults["margin_v"])))
        self.margin_value.setObjectName("valueLabel")
        margin_head.addWidget(self.margin_value)
        vv.addLayout(margin_head)
        self.margin_slider = QSlider(Qt.Orientation.Horizontal)
        self.margin_slider.setRange(0, 200)
        self.margin_slider.setValue(int(style_defaults["margin_v"]))
        self.margin_slider.valueChanged.connect(lambda value: self.margin_value.setText(str(value)))
        vv.addWidget(self.margin_slider)
        vv.addSpacing(4)
        vv.addWidget(divider())
        vv.addSpacing(2)
        vv.addWidget(section_label("ORIGINAL HARDSUB COVER"))
        self.cover_enabled = QCheckBox("Cover Original Hardsubs")
        vv.addWidget(self.cover_enabled)
        self.cover_mode = QComboBox()
        self.cover_mode.addItem("Blur", "blur")
        self.cover_mode.addItem("Pixelate", "pixelate")
        self.cover_mode.addItem("Solid Color", "solid")
        add_field(vv, "Cover style", self.cover_mode)
        self.cover_color = "black"
        self.cover_color_btn = QPushButton("Cover Color")
        self.cover_color_btn.setToolTip("Choose the colour used by the Solid Color cover style")
        add_field(vv, "Cover color", self.cover_color_btn)
        opacity_head = QHBoxLayout()
        opacity_head.addWidget(field_label("Cover opacity"))
        opacity_head.addStretch(1)
        self.opacity_value = QLabel("100%")
        self.opacity_value.setObjectName("valueLabel")
        opacity_head.addWidget(self.opacity_value)
        vv.addLayout(opacity_head)
        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(0, 100)
        self.opacity_slider.setValue(100)
        self.opacity_slider.valueChanged.connect(lambda value: self.opacity_value.setText(f"{value}%"))
        vv.addWidget(self.opacity_slider)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(2)
        self.box_sliders = {}
        for index, (key, value) in enumerate((("x", 10), ("y", 72), ("w", 80), ("h", 20))):
            cell = QVBoxLayout()
            cell.setSpacing(2)
            cell.addWidget(field_label(key.upper()))
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(value)
            slider.valueChanged.connect(self.update_overlay)
            self.box_sliders[key] = slider
            cell.addWidget(slider)
            grid.addLayout(cell, index // 2, index % 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        vv.addLayout(grid)
        self.overlay = CoverOverlay(self.video_widget)
        self.cover_enabled.toggled.connect(self.update_overlay)
        self.tabs.addTab(visual, "Visuals & Subtitles")

        export = QWidget()
        ev = QVBoxLayout(export)
        ev.setContentsMargins(*page_margins)
        ev.setSpacing(6)
        ev.addWidget(section_label("DELIVERY"))
        self.quality = QComboBox()
        self.quality.addItems(["Best", "Balanced", "Small"])
        self.quality.setCurrentText("Balanced")
        add_field(ev, "Export quality", self.quality)
        self.final_speed = QComboBox()
        self.final_speed.addItems(["1.0x", "1.05x", "1.1x", "1.15x", "1.2x", "1.25x"])
        self.final_speed.setCurrentText(f"{defaults.render_final_speed:g}x")
        add_field(ev, "Final speed", self.final_speed)
        ev.addWidget(field_label("Export folder"))
        folder_row = QHBoxLayout()
        folder_row.setSpacing(6)
        self.output_folder = QLineEdit()
        self.output_folder.setPlaceholderText("Default: output folder beside the app")
        self.output_browse_btn = QPushButton("Browse…")
        self.output_browse_btn.setObjectName("smallButton")
        folder_row.addWidget(self.output_folder, 1)
        folder_row.addWidget(self.output_browse_btn)
        ev.addLayout(folder_row)
        ev.addWidget(field_label("Output file name"))
        self.output_name = QLineEdit("dubbed.mp4")
        ev.addWidget(self.output_name)
        self.output_btn = QPushButton("Open Output Folder")
        decorate(self.output_btn, "folder-open", "#B7C8E6", 15)
        self.output_btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        ev.addSpacing(4)
        ev.addWidget(self.output_btn)
        self.output_browse_btn.clicked.connect(self.choose_output_folder)
        self.output_folder.textChanged.connect(self.mark_dirty)
        self.tabs.addTab(export, "Export")

        logs = QWidget()
        lv = QVBoxLayout(logs)
        lv.setContentsMargins(*page_margins)
        lv.setSpacing(6)
        lv.addWidget(section_label("ACTIVITY LOG"))
        self.log = QPlainTextEdit()
        self.log.setObjectName("logView")
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setMinimumHeight(240)
        lv.addWidget(self.log, 1)
        log_buttons = QHBoxLayout()
        log_buttons.setSpacing(6)
        self.clear_log_btn = QPushButton("Clear Logs")
        self.clear_log_btn.setObjectName("smallButton")
        self.export_log_btn = QPushButton("Export Log")
        self.export_log_btn.setObjectName("smallButton")
        log_buttons.addWidget(self.clear_log_btn)
        log_buttons.addWidget(self.export_log_btn)
        log_buttons.addStretch(1)
        lv.addLayout(log_buttons)
        self.tabs.addTab(logs, "Logs")
        self._make_tab_pages_scrollable()
        return card

    def _build_timeline_card(self):
        card = QFrame()
        card.setObjectName("timelineCard")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        col = QVBoxLayout(card)
        col.setContentsMargins(14, 8, 14, 10)
        col.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(card_title("Dialogue timeline"))
        self.timeline_meta = QLabel("No dialogue lines")
        self.timeline_meta.setObjectName("timelineMeta")
        head.addWidget(self.timeline_meta)
        head.addStretch(1)
        self.add_btn = decorate(QPushButton("Add Row"), "plus", "#A9B8CF", 14)
        self.add_btn.setObjectName("smallButton")
        self.del_btn = QPushButton("Delete Row")
        self.del_btn.setObjectName("smallButton")
        self.reload_btn = decorate(QPushButton("Reload from Disk"), "refresh", "#A9B8CF", 14)
        self.reload_btn.setObjectName("smallButton")
        self.add_btn.setToolTip("Add a new dialogue row at the current playhead")
        self.del_btn.setToolTip("Remove the selected row")
        self.reload_btn.setToolTip("Reload the timeline from the working file")
        for button in (self.add_btn, self.del_btn, self.reload_btn):
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            head.addWidget(button)
        col.addLayout(head)

        tools = QHBoxLayout()
        tools.setSpacing(2)
        self.merge_btn = QPushButton("Merge Selected")
        self.split_btn = QPushButton("Split Row")
        self.find_btn = LiteralButton("Find & Replace")
        self.sync_btn = QPushButton("Start Time Sync")
        self.missed_btn = QPushButton("Missed Parts")
        self.crowd_btn = QPushButton("Crowd Voice")
        self.undo_btn = QPushButton("Undo")
        self.redo_btn = QPushButton("Redo")
        for button, tip in (
            (self.merge_btn, "Merge contiguous selected rows into one subtitle"),
            (self.split_btn, "Split the current row at the playhead"),
            (self.find_btn, "Find and replace text in the Khmer translation column"),
            (self.sync_btn, "Suggest subtitle start shifts toward speech onsets"),
            (self.missed_btn, "Find dialogue not covered by any subtitle row"),
            (self.crowd_btn, "Build a layered crowd delivery for the selected row"),
            (self.undo_btn, "Undo the last timeline edit (Ctrl+Z)"),
            (self.redo_btn, "Redo the last undone edit (Ctrl+Y)"),
        ):
            button.setObjectName("toolButton")
            button.setToolTip(tip)
            button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
            tools.addWidget(button)
        tools.addStretch(1)
        col.addLayout(tools)

        self.table = QTableWidget(0, 8)
        self.table.setObjectName("timelineTable")
        self.table.setHorizontalHeaderLabels(
            ["ID", "Start (ms)", "End (ms)", "Speaker", "Source Text", "Khmer Translation", "Keep Orig", "Actions"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.verticalHeader().setMinimumSectionSize(44)
        header = self.table.horizontalHeader()
        for index in (0, 1, 2, 3, 6):
            header.setSectionResizeMode(index, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        header.setMinimumSectionSize(40)
        header.setHighlightSections(False)
        self.table.setColumnWidth(7, 176)
        self.table.setItemDelegateForColumn(4, SubtitleTextDelegate(15, "Microsoft YaHei UI", self.table))
        self.table.setItemDelegateForColumn(5, SubtitleTextDelegate(16, "Khmer OS Battambang", self.table))
        self.table.setMinimumHeight(40)
        self.table.cellClicked.connect(self.seek_row)
        self.table.cellChanged.connect(self.on_cell_changed)
        self._table_viewport = self.table.viewport()
        self._table_viewport.installEventFilter(self)
        self.table_empty = QLabel(
            "No dialogue lines yet\nLoad a video, import an SRT, or add a row to start building the timeline.",
            self._table_viewport,
        )
        self.table_empty.setObjectName("tableEmpty")
        self.table_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.table_empty.setWordWrap(True)
        self.table_empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.table_empty.setGeometry(self._table_viewport.rect())
        self.table_empty.hide()
        col.addWidget(self.table, 1)
        self._update_timeline_meta()
        self._update_table_empty_state()
        return card

    def _build_status_bar(self, shell):
        bar = QFrame()
        bar.setObjectName("statusBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row = QHBoxLayout(bar)
        row.setContentsMargins(18, 2, 18, 2)
        row.setSpacing(12)
        self.status_label = QLabel("Ready")
        self.status_label.setObjectName("statusText")
        self.status_label.setMinimumWidth(70)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.setTextVisible(False)
        self.progress.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.low_spec_hint = QLabel("")
        self.low_spec_hint.setObjectName("lowSpecHint")
        row.addWidget(self.status_label)
        row.addWidget(self.progress, 1)
        row.addWidget(self.low_spec_hint)
        shell.addWidget(bar)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            if obj is getattr(self, "video_widget", None):
                if hasattr(self, "overlay"):
                    self.update_overlay()
            elif obj is getattr(self, "_table_viewport", None) and hasattr(self, "table_empty"):
                self.table_empty.setGeometry(obj.rect())
        return super().eventFilter(obj, event)

    def _show_video_placeholder(self):
        if hasattr(self, "canvas_stack"):
            self.canvas_stack.setCurrentWidget(self.video_placeholder)
        elif hasattr(self, "video_placeholder"):
            self.video_placeholder.show()

    def _hide_video_placeholder(self):
        if hasattr(self, "canvas_stack"):
            self.canvas_stack.setCurrentWidget(self.video_widget)
        elif hasattr(self, "video_placeholder"):
            self.video_placeholder.hide()

    def _update_timeline_meta(self):
        if not hasattr(self, "timeline_meta"):
            return
        count = len(self.segments)
        if not count:
            self.timeline_meta.setText("No dialogue lines")
            return
        last_ms = max(int(segment.get("end_ms", 0) or 0) for segment in self.segments)
        minutes, seconds = divmod(last_ms // 1000, 60)
        suffix = "line" if count == 1 else "lines"
        self.timeline_meta.setText(f"{count} {suffix}  ·  {minutes:02d}:{seconds:02d}")

    def _update_table_empty_state(self):
        if not hasattr(self, "table_empty"):
            return
        empty = self.table.rowCount() == 0
        if empty:
            self.table_empty.setGeometry(self._table_viewport.rect())
            self.table_empty.show()
            self.table_empty.raise_()
        else:
            self.table_empty.hide()

    def _set_preview_meta(self, path=""):
        label = getattr(self, "preview_file_label", None)
        if label is None:
            return
        if path:
            label.setText(Path(path).name)
            label.setToolTip(str(path))
        else:
            label.setText("No media loaded")
            label.setToolTip("")

    # ---- session lifecycle: crash recovery, single window, safe close ---------------------------
    def _ask_recover(self, backup_path):
        import time as _time
        try:
            when = _time.strftime("%Y-%m-%d %H:%M", _time.localtime(Path(backup_path).stat().st_mtime))
            rows = len((load_project(backup_path) or {}).get("timeline", []))
        except (OSError, ValueError, AttributeError):
            when, rows = "unknown time", 0
        answer = QMessageBox.question(self, "Recover previous session",
            f"The app did not close properly last time.\nA backup from {when} with {rows} subtitle row(s) is available.\n\nRecover it?")
        return answer == QMessageBox.Yes

    def _restore_autosave(self):
        try:
            project = load_project(AUTOSAVE)
            if not isinstance(project, dict):
                self.log_line("Autosave recovery skipped: the saved project data is invalid.")
                return False
            # temp/timeline.json is rewritten on every edit, so it is at least as fresh as the autosave copy.
            disk_rows = load_timeline(TIMELINE) if TIMELINE.exists() else []
            if disk_rows:
                project = {**project, "timeline": disk_rows}
            self.load_project_data(project)
            # load_project_data resets _dirty at the end, but its widget updates emit
            # mark_dirty() while the signals are still live. The tab title would keep the
            # unsaved bullet (● Project 1) even though the restored project is clean.
            self._dirty = False
            self._sync_tab_title()
            self.log_line("Restored the previous session.")
            return True
        except Exception as exc:  # a stale or damaged backup must never block the studio
            self.log_line(f"Autosave recovery skipped: {exc}")
            return False

    def _keep_discarded_backup(self):
        import time as _time
        kept = AUTOSAVE.with_name(f"autosave_discarded_{_time.strftime('%Y%m%d_%H%M%S')}.dubproj.json")
        try:
            AUTOSAVE.replace(kept)
            old = sorted(AUTOSAVE.parent.glob("autosave_discarded_*.dubproj.json"))
            for stale in old[:-5]:
                stale.unlink(missing_ok=True)
            self.log_line(f"The backup was not loaded; it is kept as {kept.name}")
        except OSError as exc:
            self.log_line(f"Could not set the backup aside: {exc}")

    def _start_session(self):
        if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return  # automated tests must never touch the real session files
        guard = SessionGuard(ROOT / "temp" / "session.lock")
        state = guard.acquire()
        if state == RUNNING_ELSEWHERE:
            self._blocked = True
            self.autosave_timer.stop()
            QMessageBox.critical(self, "Already running",
                "Another AI Video Dubber window is already using this folder.\nOpening a second one could overwrite its work, so this window will close.")
            QTimer.singleShot(0, self.close)
            return
        self.session_guard = guard
        if not AUTOSAVE.is_file():
            return
        if state == CRASHED and not self._ask_recover(AUTOSAVE):
            self._keep_discarded_backup()
            return
        self._restore_autosave()

    def _stop_worker(self):
        """Stop the running job cooperatively, then drop the handle.

        ``WorkerHandle.stop_thread`` never destroys a QThread that is still running: it waits a
        bounded time for the worker to honour the cancellation request and only terminates a job
        that ignores it. A handle with no usable thread (or a test double) is simply cleared.
        """
        handle = self.worker_handle
        self.worker_handle = None
        stop = getattr(handle, "stop_thread", None)
        if callable(stop):
            stop()
            return
        thread = getattr(handle, "thread", None)
        try:
            if thread is not None and thread.isRunning():
                thread.terminate()
            if thread is not None:
                thread.wait(2000)
        except Exception:
            pass

    def closeEvent(self, event):
        if self.worker_handle:
            answer = QMessageBox.question(self, "Job still running",
                "A job is still running. Quit anyway? The job will be stopped and its unfinished output lost.")
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            # Ask the job to stop at its next stage boundary and bound the wait. Only a job that
            # ignores the request is terminated, so a running QThread is never destroyed.
            self._stop_worker()
        self.autosave_timer.stop()
        if self.session_guard is not None and not self._blocked:
            try:
                save_project(AUTOSAVE, self._project_data())
            except OSError as exc:
                self.log_line(f"Could not write the final backup: {exc}")
            self.session_guard.release()
        event.accept()

    # ---- export folder ---------------------------------------------------------------------------
    def output_dir(self):
        raw = self.output_folder.text().strip()
        if not raw:
            return ROOT / "output"
        path = Path(raw)
        return path if path.is_absolute() else ROOT / path

    def output_path(self):
        return self.output_dir() / Path(self.output_name.text() or "dubbed.mp4").name

    def dubbed_path(self):
        if self.last_render and Path(self.last_render).exists():
            return Path(self.last_render)
        return self.output_path()

    def choose_output_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Export Folder", str(self.output_dir()))
        if folder:
            self.output_folder.setText(folder)

    def open_preset_manager(self):
        PresetManagerDialog(self, ROOT / "presets").exec()
        self.refresh_presets()

    def log_line(self,text:str): self.log.appendPlainText(text)
    def show_logs_tab(self):
        """Used by Settings search: jump the main window to its Logs tab."""
        for index in range(self.tabs.count()):
            if self.tabs.tabText(index) == "Logs":
                self.tabs.setCurrentIndex(index)
                return True
        return False
    def open_settings(self):SettingsDialog(self,self.settings,self.settings_path).exec()
    def apply_settings(self,settings):
        self.settings=settings
        if settings.autosave_enabled:self.autosave_timer.start(120000)
        else:self.autosave_timer.stop()
        if hasattr(self,'subtitle_font'):
            was_blocked=self.subtitle_font.blockSignals(True)
            self.subtitle_font.setCurrentText(settings.default_khmer_font)
            self.subtitle_font.blockSignals(was_blocked)
        app=QApplication.instance()
        if app:
            # apply_theme() is idempotent: it only pushes the stylesheet when it differs from
            # what is already applied, so creating another window does not repolish every
            # widget in the process.
            apply_theme(app)
        if hasattr(self, 'playback_timer'):
            self.playback_timer.setInterval(500 if settings.low_spec_mode else 250)
        hint = getattr(self, 'low_spec_hint', None)
        if hint is not None:
            hint.setText("Slow PC: preview updates every 500 ms." if settings.low_spec_mode else "")
        self.refresh_context_pill()
        for button in getattr(self, "top_toolbar_buttons", ()):
            button.ensurePolished()
            button.setMinimumWidth(max(button.minimumWidth(), button.sizeHint().width()))
    def refresh_context_pill(self):
        if not hasattr(self,"context_pill"):return
        try:
            if not hasattr(self,"_context_diagnostics"):
                from src.diagnostics import collect_diagnostics
                self._context_diagnostics=collect_diagnostics(self.settings)
            diagnostics=self._context_diagnostics
            gpu=diagnostics.get("gpu","")
            if gpu and gpu!="No NVIDIA GPU detected":
                gpu=gpu.replace("NVIDIA ","").replace("GeForce ","").replace(" Laptop GPU","").replace(" Laptop","")
                hardware=f"GPU: {gpu}"
            else:hardware="CPU Mode"
            self.context_pill.setText(f"Model: {self.settings.translation_model}  |  {hardware}")
            self.context_pill.setToolTip(f"Translation model: {self.settings.translation_model}\nHardware tier: {diagnostics.get('smart_tier','Unknown')}\n{diagnostics.get('recommendation',{}).get('advice','')}")
        except Exception as exc:
            self.context_pill.setText(f"Model: {self.settings.translation_model}  |  CPU Mode")
            self.context_pill.setToolTip(f"Hardware diagnostics unavailable: {exc}")
    def mark_dirty(self,*_):
        self._dirty=True
        if not getattr(self,'_switching',False): self._sync_tab_title()
    def refresh_voice_profiles(self):
        self.voice.clear();self.voice.addItem('Male - Piseth','M');self.voice.addItem('Female - Sreymom','F')
        for profile in list_voice_profiles(ROOT/'voices'):self.voice.addItem(profile.get('name',profile['id']),profile['id'])
    def _make_tab_pages_scrollable(self):
        """Wrap every tab page in a scroll area so a tall page cannot starve the subtitle table.

        Each page demands 300-600 px of minimum height. Unwrapped, that pushes the window minimum
        height to 1136 px, which exceeds the usable height of a 1200 px screen, so Qt shrinks the
        only flexible widget -- the subtitle table -- to its 70 px header-only floor. The rows were
        loaded all along; they simply had nowhere to draw. A scroll area caps a page's minimum at
        its viewport height, which drops the window minimum to 815 px and gives the table 366 px.
        """
        current_index = self.tabs.currentIndex()
        snapshot=[(index,self.tabs.widget(index),self.tabs.tabText(index)) for index in range(self.tabs.count())]
        for index,page,title in snapshot:
            scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QScrollArea.NoFrame)
            scroll.setWidget(page)  # re-parents the page, so QTabWidget drops that tab on its own
            self.tabs.insertTab(index,scroll,title)
        # Re-parenting pages resets QTabWidget's current index. Restore the selected tab so the
        # inspector always opens on Audio & Voices instead of whichever page was re-inserted last.
        self.tabs.setCurrentIndex(max(0, min(current_index, self.tabs.count() - 1)))
    def _volume_slider(self,layout,label,value,low,high,format_value):
        row=QHBoxLayout(); row.addWidget(field_label(label)); row.addStretch(1)
        number=QLabel(f"{format_value(value):.2f}"); number.setObjectName("valueLabel")
        row.addWidget(number); layout.addLayout(row)
        slider=QSlider(Qt.Horizontal); slider.setRange(low,high); slider.setValue(value)
        slider.valueChanged.connect(lambda v,n=number,f=format_value:n.setText(f"{f(v):.2f}"))
        layout.addWidget(slider); return slider,number
    def update_overlay(self,*_):
        if not hasattr(self,'overlay'):return
        if self.cover_enabled.isChecked():
            parent=self.video_widget; self.overlay.setGeometry(parent.rect()); x,y,w,h=[self.box_sliders[k].value()/100 for k in ('x','y','w','h')]; self.overlay.box=QRect(int(x*parent.width()),int(y*parent.height()),int(w*parent.width()),int(h*parent.height())); self.overlay.show(); self.overlay.raise_()
        else:self.overlay.box=None; self.overlay.hide()
        self.overlay.update()
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'overlay'):self.update_overlay()
    def choose_video(self):
        path,_=QFileDialog.getOpenFileName(self,"Load Video",str(ROOT/"input"),"Video (*.mp4 *.mkv *.mov *.avi *.webm)")
        if path:self.load_video_path(path)
    def choose_srt(self):
        path,_=QFileDialog.getOpenFileName(self,"Import SRT",str(ROOT/"input"),"SubRip (*.srt)")
        if path:self.import_srt_path(path)
    def load_video_path(self,path):
        path=str(Path(path).resolve())
        self.video_path=path; self._dirty=True; self.player.stop(); self.player.setSource(QUrl.fromLocalFile(path)); self.player.pause(); self._hide_video_placeholder(); self.source_btn.setText("Original Video"); self._set_preview_meta(path); self.log_line(f"Loaded video: {path}")
    def import_srt_path(self,path):
        self.srt_path=str(Path(path).resolve()); self._dirty=True; self.log_line(f"Imported subtitles: {self.srt_path}")
    @staticmethod
    def _supported_drop_paths(event):
        if not event.mimeData().hasUrls():return []
        supported={".mp4",".mkv",".mov",".avi",".webm",".srt"}
        return [Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in supported]
    def dragEnterEvent(self,event):
        if self._supported_drop_paths(event):event.acceptProposedAction()
        else:event.ignore()
    def dropEvent(self,event):
        paths=self._supported_drop_paths(event)
        video=next((path for path in paths if path.suffix.lower()!=".srt"),None)
        subtitle=next((path for path in paths if path.suffix.lower()==".srt"),None)
        if video and video.is_file():self.load_video_path(video)
        if subtitle and subtitle.is_file():self.import_srt_path(subtitle)
        if video or subtitle:event.acceptProposedAction()
        else:event.ignore()
    def open_output(self):
        folder=self.output_dir(); folder.mkdir(parents=True,exist_ok=True)
        if sys.platform=="win32": os.startfile(str(folder))
        else: subprocess.Popen(["xdg-open",str(folder)])
    def toggle_play(self):
        if self.player.playbackState()==QMediaPlayer.PlayingState: self.player.pause()
        else: self.player.play()
    def on_playback_state_changed(self,state):
        playing = state == QMediaPlayer.PlayingState
        self.play_btn.setText("Pause" if playing else "Play")
        self.play_btn.setIcon(icon("pause" if playing else "play", "#FFFFFF", 14))
        if playing:
            if not self.playback_timer.isActive():self.playback_timer.start()
        else:
            self.playback_timer.stop()
    def update_playback_progress(self):
        if self.player.playbackState()!=QMediaPlayer.PlayingState:
            self.playback_timer.stop()
            return
        self.on_position(self.player.position())
    def toggle_source(self):
        dubbed=self.dubbed_path()
        if not dubbed.exists(): return
        was_playing=self.player.playbackState()==QMediaPlayer.PlayingState
        self.player.stop()
        if self.source_btn.text()=="Original Video":
            self.player.setSource(QUrl.fromLocalFile(str(dubbed))); self.source_btn.setText("Dubbed Output")
        else:
            self.player.setSource(QUrl.fromLocalFile(self.video_path)); self.source_btn.setText("Original Video")
        self.player.pause()
        if was_playing:self.player.play()
    def update_source_toggle(self): self.source_btn.setEnabled(self.dubbed_path().exists())
    def on_position(self,pos):
        self.seek.setValue(pos); self.time_label.setText(f"{self.timecode(pos)} / {self.timecode(self.player.duration())}")
    def on_duration(self,dur): self.seek.setRange(0,dur); self.on_position(self.player.position())
    @staticmethod
    def timecode(ms): return f"{ms//60000:02d}:{(ms//1000)%60:02d}.{ms%1000:03d}"
    def seek_row(self,row,_col):
        if row<len(self.segments): self.player.setPosition(max(0,int(self.segments[row].get("start_ms",0))))
    def load_segments(self): self.segments=load_timeline(TIMELINE); self.populate_table()
    def populate_table(self):
        voice_profiles=list_voice_profiles(ROOT/'voices')  # read once per rebuild, not once per row
        self._loading_table=True
        # Release every interactive cell from earlier rebuilds. Qt keeps replaced cell
        # widgets parented to the viewport until their deferred deletion runs, so an edit
        # rebuild can otherwise leave old Play/Regen buttons painted over the text columns.
        # The marker property identifies our roots without touching the table's own
        # children (such as the empty-state label).
        for child in list(self._table_viewport.children()):
            if isinstance(child, QWidget) and child is not self.table_empty and child.property("timelineCell"):
                child.hide()
                child.deleteLater()
        # setRowCount(0) removes cell widgets from the previous rebuild. Replacing widgets on
        # an existing row leaves the old ones parented to the viewport, where they would stay
        # visible as ghost Play/Regen buttons over the source columns.
        self.table.setRowCount(0)
        self.table.setRowCount(len(self.segments))
        for row,seg in enumerate(self.segments):
            for col,key in ((0,"id"),(1,"start_ms"),(2,"end_ms"),(4,"source_text"),(5,"target_text")):
                item=QTableWidgetItem(str(seg.get(key,""))); item.setFlags(item.flags() & ~Qt.ItemIsEditable if col==0 else item.flags())
                if col==0 and seg.get("source_kind"):
                    item.setText(f"{seg['id']}\n{seg['source_kind'].upper()}")
                    item.setToolTip(seg.get("asr_text") or seg["source_kind"].upper())
                if col==4:
                    font=QFont("Microsoft YaHei UI"); font.setPixelSize(15); item.setFont(font)
                elif col==5:
                    font=QFont("Khmer OS Battambang"); font.setPixelSize(16); item.setFont(font)
                if col in (0,1,2):item.setTextAlignment(Qt.AlignCenter)
                else:item.setTextAlignment(Qt.AlignLeft|Qt.AlignVCenter)
                self.table.setItem(row,col,item)
            combo=QComboBox(); combo.setEditable(True); combo.lineEdit().setReadOnly(True); combo.lineEdit().setAlignment(Qt.AlignCenter); combo.addItem('M','M');combo.addItem('F','F')
            for profile in voice_profiles:combo.addItem(profile.get('name',profile['id']),profile['id'])
            for option in range(combo.count()):combo.setItemData(option,Qt.AlignCenter,Qt.TextAlignmentRole)
            current=str(seg.get('speaker','M'));idx=combo.findData(current)
            if idx<0:idx=combo.findText(current.upper())
            if idx>=0:combo.setCurrentIndex(idx)
            combo.setProperty("timelineCell", True)
            combo.currentIndexChanged.connect(lambda _idx,r=row,w=combo:self.on_speaker_changed(r,w.currentData())); self.table.setCellWidget(row,3,combo)
            keep_cell=QWidget(); keep_layout=QHBoxLayout(keep_cell); keep_layout.setContentsMargins(0,0,0,0); keep_layout.setAlignment(Qt.AlignCenter)
            keep_cell.setProperty("timelineCell", True)
            keep=QCheckBox(); keep.setChecked(bool(seg.get('keep_original',False))); keep.toggled.connect(lambda checked,r=row:self.set_keep_original(r,checked)); keep_layout.addWidget(keep); self.table.setCellWidget(row,6,keep_cell)
            action=QWidget(); actions=QHBoxLayout(action); actions.setContentsMargins(3,0,3,0); actions.setSpacing(4)
            action.setProperty("timelineCell", True)
            play=QPushButton("Play"); regen=QPushButton("Regen")
            decorate(play, "play", "#D6E4FA", 12)
            decorate(regen, "refresh", "#D6E4FA", 12)
            for button in (play,regen):
                button.setObjectName("rowActionButton")
                button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
                button.setMinimumWidth(button.sizeHint().width())
            play.clicked.connect(lambda checked=False,r=row:self.play_row(r)); regen.clicked.connect(lambda checked=False,r=row:self.regen_row(r)); actions.addWidget(play); actions.addWidget(regen); self.table.setCellWidget(row,7,action)
            for col in range(6):
                item=self.table.item(row,col)
                if item:
                    issue=next((i for i in self.preflight_issues if i.get('row_id')==seg.get('id')),None)
                    if issue:
                        item.setBackground(QColor('#3C2228' if issue['severity']=='error' else '#3C3320'))
        self._loading_table=False
        self._update_timeline_meta()
        self._update_table_empty_state()
    def on_cell_changed(self,row,col):
        if self._loading_table or row>=len(self.segments): return
        key={1:"start_ms",2:"end_ms",4:"source_text",5:"target_text"}.get(col)
        if not key:return
        raw=self.table.item(row,col).text()
        try: self.segments[row][key]=int(raw) if col in (1,2) else raw
        except ValueError: self.log_line(f"Row {row+1}: time must be an integer in milliseconds"); self.populate_table(); return
        self.save_edits()
    def on_speaker_changed(self,row,val):
        if not self._loading_table and row<len(self.segments): self.segments[row]["speaker"]=val; self.save_edits()
    def save_edits(self):
        now=json.loads(json.dumps(self.segments))
        if self._history_state!=now:
            self._history.append(self._history_state); self._redo.clear()
        save_timeline(self.segments,TIMELINE); self._dirty=True; self._history_state=now
    def set_keep_original(self,row,value):
        if self._loading_table or row>=len(self.segments):return
        self.segments[row]['keep_original']=value; self.save_edits()
    def apply_all_voice(self):
        val=self.voice.currentData()
        for seg in self.segments: seg["speaker"]=val
        self.populate_table(); self.save_edits()
    def merge_selected(self):
        rows=sorted(set(i.row() for i in self.table.selectedIndexes()))
        if len(rows)<2 or rows!=list(range(rows[0],rows[-1]+1)):return False
        first,last=self.segments[rows[0]],self.segments[rows[-1]]
        for i in rows:
            stale=self.segments[i].get('tts_path')
            if stale:(ROOT/stale).unlink(missing_ok=True)
        merged=dict(first); merged['end_ms']=last['end_ms']; merged['source_text']=' '.join(self.segments[i].get('source_text','').strip() for i in rows if self.segments[i].get('source_text','').strip()); merged['target_text']=' '.join(self.segments[i].get('target_text','').strip() for i in rows if self.segments[i].get('target_text','').strip()); merged['tts_path']=f"temp/seg_{int(merged['id']):04d}.mp3"
        self.segments[rows[0]:rows[-1]+1]=[merged]; self._renumber(); self.populate_table(); self.save_edits(); return True
    def split_selected(self):
        row=self.table.currentRow()
        if row<0:return False
        seg=self.segments[row]; text=seg.get('source_text',''); mid=(int(seg['start_ms'])+int(seg['end_ms']))//2
        boundary=len(text)//2
        spaces=[i for i,ch in enumerate(text) if ch.isspace()];
        if spaces:boundary=min(spaces,key=lambda i:abs(i-len(text)/2))
        left=text[:boundary].strip(); right=text[boundary:].strip()
        if not left or not right:
            target=seg.get('target_text',''); boundary=max(1,len(target)//2); left=left or target[:boundary]; right=right or target[boundary:]
        stale=seg.get('tts_path')
        if stale:(ROOT/stale).unlink(missing_ok=True)
        a=dict(seg); b=dict(seg); a['end_ms']=mid; b['start_ms']=mid; a['source_text']=left; b['source_text']=right
        target=seg.get('target_text',''); cut=max(1,len(target)//2); a['target_text']=target[:cut].strip(); b['target_text']=target[cut:].strip()
        a['tts_path']=f"temp/seg_{int(a['id']):04d}.mp3"; b['id']=int(a['id'])+1; b['tts_path']=f"temp/seg_{b['id']:04d}.mp3"
        self.segments[row:row+1]=[a,b]; self._renumber(); self.populate_table(); self.save_edits(); return True
    def _renumber(self):
        for i,seg in enumerate(self.segments,1):seg['id']=i; seg['tts_path']=f"temp/seg_{i:04d}.mp3"
    def replace_target_text(self,search,replacement,all_matches=True):
        if not search:return 0
        count=0; rows=range(len(self.segments)) if all_matches else [self.table.currentRow()]
        for i in rows:
            if i>=0 and search in self.segments[i].get('target_text',''):
                self.segments[i]['target_text']=self.segments[i]['target_text'].replace(search,replacement) if all_matches else self.segments[i]['target_text'].replace(search,replacement,1); count+=1
                if not all_matches:break
        if count:self.populate_table(); self.save_edits()
        return count
    def show_find_replace(self):
        dlg=QDialog(self); dlg.setWindowTitle("Find & Replace"); dlg.resize(460,300)
        layout=QVBoxLayout(dlg); layout.setContentsMargins(20,18,20,18); layout.setSpacing(10)
        title=QLabel("Find and Replace"); title.setObjectName("brandTitle")
        subtitle=QLabel("Search and replace text in the Khmer translation column."); subtitle.setObjectName("brandSubtitle"); subtitle.setWordWrap(True)
        layout.addWidget(title); layout.addWidget(subtitle)
        form=QFormLayout(); form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft|Qt.AlignmentFlag.AlignVCenter); form.setHorizontalSpacing(14); form.setVerticalSpacing(8)
        find=QLineEdit(); find.setPlaceholderText("Text to find"); repl=QLineEdit(); repl.setPlaceholderText("Replacement text")
        form.addRow("Find",find); form.addRow("Replace with",repl); layout.addLayout(form)
        self.find_result=QLabel(""); self.find_result.setObjectName("fieldHint"); layout.addWidget(self.find_result)
        layout.addStretch(1)
        buttons=QHBoxLayout(); buttons.setSpacing(8)
        close=QPushButton("Close"); one=QPushButton("Replace"); one.setObjectName("smallButton"); allb=QPushButton("Replace All"); allb.setObjectName("primaryButton")
        buttons.addWidget(close); buttons.addStretch(1); buttons.addWidget(one); buttons.addWidget(allb); layout.addLayout(buttons)
        def replace(all_matches):
            count=self.replace_target_text(find.text(),repl.text(),all_matches)
            self.find_result.setText(f"Replaced {count} matching row(s)." if count else "No matching text was found.")
        close.clicked.connect(dlg.accept)
        one.clicked.connect(lambda:replace(False)); allb.clicked.connect(lambda:replace(True))
        find.setFocus(); dlg.exec()
    def undo(self):
        if not self._history:return
        self._redo.append(json.loads(json.dumps(self.segments))); self.segments=self._history.pop(); self._history_state=json.loads(json.dumps(self.segments)); self.populate_table(); save_timeline(self.segments,TIMELINE); self._dirty=True
    def redo(self):
        if not self._redo:return
        self._history.append(json.loads(json.dumps(self.segments))); self.segments=self._redo.pop(); self._history_state=json.loads(json.dumps(self.segments)); self.populate_table(); save_timeline(self.segments,TIMELINE); self._dirty=True
    def run_preflight(self):
        self.preflight_issues=check_ready_to_render(self.segments,self.video_path,max_tts_speed=self.max_tts_speed.value()); self.populate_table(); return self.preflight_issues
    def show_preflight(self):
        from src.preflight import source_counts
        issues=self.preflight_issues
        dlg=QDialog(self); dlg.setWindowTitle("Ready to Render Checklist"); dlg.resize(680,480)
        layout=QVBoxLayout(dlg); layout.setContentsMargins(20,18,20,18); layout.setSpacing(10)
        title=QLabel("Render Readiness"); title.setObjectName("brandTitle")
        layout.addWidget(title)
        layout.addWidget(QLabel(source_counts(self.segments)))
        if issues:
            summary=QLabel(f"{len(issues)} item(s) need attention before rendering. Click an item to jump to its row.")
        else:
            summary=QLabel("Everything looks ready. No blocking issues were found.")
        summary.setObjectName("brandSubtitle"); summary.setWordWrap(True); layout.addWidget(summary)
        listing=QListWidget()
        for issue in issues:
            listing.addItem(f"{issue['severity'].upper()}  —  Row {issue['row_id'] or 'Project'}: {issue['message']}")
        if not issues:
            listing.addItem("Ready to render — no issues found")
        layout.addWidget(listing,1)
        buttons=QHBoxLayout(); buttons.setSpacing(8)
        close=QPushButton("Close"); close.setObjectName("primaryButton"); buttons.addStretch(1); buttons.addWidget(close); layout.addLayout(buttons)
        def jump(item):
            row=listing.row(item)
            if issues and 0<=row<len(issues): self.jump_to_issue(issues[row])
        listing.itemClicked.connect(jump)
        listing.itemDoubleClicked.connect(lambda item:(jump(item),dlg.accept()))
        close.clicked.connect(dlg.accept)
        dlg.exec()
    def jump_to_issue(self,issue):
        row=next((i for i,s in enumerate(self.segments) if s.get('id')==issue.get('row_id')),None)
        if row is not None:self.table.selectRow(row); self.table.scrollToItem(self.table.item(row,0))
    def _project_data(self):
        return {'video_path':self.video_path,'timeline':self.segments,'separation_mode':self.separation.currentData(),'active_series':self.active_series.currentData(),'tts_engine':self.tts_engine.currentData(),
            'mix_config':{'bgm_volume':self.bgm_slider.value()/100,'voice_volume':self.voice_slider.value()/100,'ducking_enabled':self.ducking.isChecked(),'ducking_strength':self.duck_strength.currentText().lower(),'original_in_gaps':self.original_gaps.isChecked(),'min_gap_sec':self.min_gap.value(),'export_quality':self.quality.currentText().lower(),'final_speed':float(self.final_speed.currentText().rstrip('x'))},
            'subtitle_style':{'font':self.subtitle_font.currentText(),'font_size':self.font_size.value(),'color':self.text_color,'outline':self.outline.value(),'margin_v':self.margin_slider.value(),'burn_subs':self.burn_subs.isChecked()},
            'cover_box':{'enabled':self.cover_enabled.isChecked(),**{k:self.box_sliders[k].value()/100 for k in ('x','y','w','h')},'mode':self.cover_mode.currentData(),'color':self.cover_color,'opacity':self.opacity_slider.value()/100},'default_voice':self.voice.currentData(),'keep_original_vocals':self.keep_vocals.isChecked(),'max_tts_speed':self.max_tts_speed.value(),'output_name':self.output_name.text(),'output_folder':self.output_folder.text().strip()}
    def _apply_mix_data(self,data):
        # A project saved before these keys existed falls back to the app-level reference
        # defaults rather than to a hard-coded number here.
        reference=mix_config_from_settings(self.settings)
        self.bgm_slider.setValue(round(data.get('bgm_volume',reference.bgm_volume)*100)); self.voice_slider.setValue(round(data.get('voice_volume',reference.voice_volume)*100)); self.ducking.setChecked(data.get('ducking_enabled',reference.ducking_enabled)); self.duck_strength.setCurrentText(data.get('ducking_strength',reference.ducking_strength).title()); self.original_gaps.setChecked(data.get('original_in_gaps',reference.original_in_gaps)); self.min_gap.setValue(data.get('min_gap_sec',reference.min_gap_sec)); self.quality.setCurrentText(data.get('export_quality',reference.export_quality).title()); self.final_speed.setCurrentText(f"{data.get('final_speed',reference.final_speed):g}x")
    def load_project_data(self,data,write_timeline=True):
        self.video_path=data.get('video_path',''); self.segments=data.get('timeline',[]); self.populate_table(); self._history_state=json.loads(json.dumps(self.segments)); self._apply_mix_data(data.get('mix_config',{})); self.keep_vocals.setChecked(data.get('keep_original_vocals',DEFAULT_KEEP_ORIGINAL_VOCALS)); self.max_tts_speed.setValue(data.get('max_tts_speed',1.5)); self.voice.setCurrentIndex(max(0,self.voice.findData(data.get('default_voice','M')))); self.output_name.setText(data.get('output_name','dubbed.mp4')); self.output_folder.setText(data.get('output_folder',''))
        self.tts_engine.setCurrentIndex(max(0,self.tts_engine.findData(data.get('tts_engine','edge-tts'))))
        self.separation.setCurrentIndex(max(0,self.separation.findData(data.get('separation_mode',DEFAULT_SEPARATION_MODE))))
        if data.get('active_series'):self.active_series.setCurrentIndex(max(0,self.active_series.findData(data['active_series'])))
        st=data.get('subtitle_style',{}); reference=subtitle_style_from_settings(self.settings)
        self.subtitle_font.setCurrentText(st.get('font',reference['font'])); self.font_size.setValue(int(st.get('font_size',reference['font_size']))); self.text_color=st.get('color',reference['color']); self.outline.setValue(int(st.get('outline',reference['outline']))); self.margin_slider.setValue(int(st.get('margin_v',reference['margin_v']))); self.burn_subs.setChecked(st.get('burn_subs',burn_subs_from_settings(self.settings)))
        box=data.get('cover_box',{}); self.cover_enabled.setChecked(box.get('enabled',False)); self.cover_mode.setCurrentIndex(max(0,self.cover_mode.findData(box.get('mode','blur')))); self.cover_color=box.get('color','black'); self.opacity_slider.setValue(round(box.get('opacity',1)*100))
        for k,sl in self.box_sliders.items():sl.setValue(round(box.get(k,0)*100))
        if write_timeline: save_timeline(self.segments,TIMELINE)
        self._dirty=False; self._history=[]; self._redo=[]; self._history_state=json.loads(json.dumps(self.segments))
        if self.video_path and Path(self.video_path).is_file():self.player.stop(); self.player.setSource(QUrl.fromLocalFile(self.video_path)); self.player.pause(); self._hide_video_placeholder(); self._set_preview_meta(self.video_path)
        else:self.player.stop(); self.player.setSource(QUrl()); self.player.pause(); self._show_video_placeholder(); self._set_preview_meta("")
        self.update_overlay()
    def save_project_dialog(self):
        path=str(self.project_path) if self.project_path else QFileDialog.getSaveFileName(self,'Save Project',str(ROOT/'project.dubproj.json'),'Dubber Project (*.dubproj.json)')[0]
        if path:self.project_path=Path(path); save_project(path,self._project_data()); self._dirty=False; AUTOSAVE.unlink(missing_ok=True)
    def open_project_dialog(self):
        path,_=QFileDialog.getOpenFileName(self,'Open Project',str(ROOT),'Dubber Project (*.dubproj.json)')
        if path:self.load_project_data(load_project(path)); self.project_path=Path(path)
    def autosave(self):
        if self.settings.autosave_enabled and self._dirty:
            AUTOSAVE.parent.mkdir(parents=True,exist_ok=True); save_project(AUTOSAVE,self._project_data()); self.log_line('Autosaved project recovery data')
    def refresh_presets(self):
        self.presets.clear(); self.presets.addItems(list_presets(ROOT/'presets'))
    def refresh_series(self):
        current=self.active_series.currentData(); self.active_series.blockSignals(True); self.active_series.clear(); self.active_series.addItem('None',None)
        for name in list_series(ROOT/'series'):self.active_series.addItem(name,name)
        if current:self.active_series.setCurrentIndex(max(0,self.active_series.findData(current)))
        self.active_series.blockSignals(False)
    def open_series_dialog(self):
        SeriesDialog(self,ROOT/'series').exec(); self.refresh_series()
    def open_batch_dialog(self):
        self.player.stop(); self.player.setSource(QUrl()); self.play_btn.setText('Play'); self.play_btn.setIcon(icon("play", "#FFFFFF", 14)); self._show_video_placeholder()
        BatchDialog(self,presets_dir=ROOT/'presets',series_dir=ROOT/'series').exec(); self.refresh_series()
        if self.video_path and Path(self.video_path).exists():self.player.setSource(QUrl.fromLocalFile(self.video_path)); self.player.pause(); self._hide_video_placeholder(); self._set_preview_meta(self.video_path)
    def _vad_wav(self):
        from src.vad_utils import ensure_16k_wav
        return ensure_16k_wav(self.video_path,ROOT/'temp/source_16k.wav')
    def open_sync_dialog(self):
        if not self.video_path:return
        StartTimeDialog(self,self.segments,self._vad_wav(),self.player.setPosition).exec()
    def open_missed_dialog(self):
        if not self.video_path:return
        profile=load_series(self.active_series.currentData(),ROOT/'series') if self.active_series.currentData() else None
        MissedPartsDialog(self,self.video_path,self.segments,ROOT/'temp/missed_parts',profile).exec()
    def open_voice_manager(self):
        VoiceSamplerDialog(self,self.video_path,ROOT/'voices').exec();self.refresh_voice_profiles();self.populate_table()
    def open_crowd_dialog(self):
        row=self.table.currentRow()
        if 0<=row<len(self.segments):CrowdDialog(self,row,self.segments[row]).exec()
    def open_read_screen(self):
        if not self.video_path:return
        profile=load_series(self.active_series.currentData(),ROOT/'series') if self.active_series.currentData() else None
        ReadScreenDialog(self,self.video_path,ROOT/'temp/ocr',profile).exec()
    def apply_screen_result(self,result,roi,auto_cover=False):
        self.segments=self.workspace.retarget([dict(s) for s in result.get('segments',[])]); self.populate_table(); self.save_edits()
        if auto_cover:
            self.cover_enabled.setChecked(True)
            for key,value in zip(('x','y','w','h'),roi):self.box_sliders[key].setValue(max(0,min(100,round(float(value)*100))))
        self.log_line(f"Loaded {len(self.segments)} OCR subtitle segment(s)")
    def apply_selected_preset(self):
        name=self.presets.currentText()
        if not name:return
        try:preset=load_preset(name,ROOT/'presets')
        except (PresetError,OSError,ValueError) as exc:
            QMessageBox.warning(self,'Presets',f'Could not load preset "{name}": {exc}'); return
        data=self._project_data()
        for key in PRESET_KEYS:
            if key in preset:data[key]=preset[key]
        self.load_project_data(data)
    def save_preset_dialog(self):
        from PySide6.QtWidgets import QInputDialog
        name,ok=QInputDialog.getText(self,'Save Preset','Preset name (use folder/name to save inside a folder)')
        if ok and name.strip():self.save_preset_as(name.strip())
    def save_preset_as(self,name):
        data=self._project_data(); preset={k:data[k] for k in PRESET_KEYS if k in data}
        try:save_preset(name,preset,ROOT/'presets')
        except (PresetError,OSError) as exc:
            QMessageBox.warning(self,'Presets',str(exc)); return False
        self.refresh_presets(); self.presets.setCurrentText(name); return True
    def delete_selected_preset(self):
        name=self.presets.currentText()
        if not name:return
        try:delete_preset(name,ROOT/'presets')
        except (PresetError,OSError) as exc:QMessageBox.warning(self,'Presets',str(exc))
        self.refresh_presets()
    def pick_text_color(self):
        color=QColorDialog.getColor(QColor('white'),self)
        if color.isValid():self.text_color=f"&H00{color.blue():02X}{color.green():02X}{color.red():02X}"; self._dirty=True
    def pick_cover_color(self):
        color=QColorDialog.getColor(QColor(self.cover_color),self)
        if color.isValid():self.cover_color=color.name(); self._dirty=True
    def export_log(self):
        path,_=QFileDialog.getSaveFileName(self,'Export Log','dubbing.log','Log (*.log *.txt)')
        if path:Path(path).write_text(self.log.toPlainText(),encoding='utf-8')
    def add_row(self):
        index=len(self.segments)+1; start=int(self.player.position()); self.segments.append(new_segment(index,start,start+2000,self.voice.currentData(),"")); self.populate_table(); self.save_edits()
    def delete_row(self):
        row=self.table.currentRow()
        if row<0:return
        self.segments.pop(row)
        for i,seg in enumerate(self.segments,1): seg["id"]=i; seg["tts_path"]=f"temp/seg_{i:04d}.mp3"
        self.populate_table(); self.save_edits()
    def reload(self):
        self.load_segments(); self._dirty=False; self.log_line("Timeline reloaded from disk")
    def play_row(self,row):
        if row>=len(self.segments):return
        path=Path(self.segments[row].get("tts_path","")); path=path if path.is_absolute() else ROOT/path
        if path.exists(): self.player.stop(); self.player.setSource(QUrl.fromLocalFile(str(path))); self.player.play()
        else:self.log_line(f"No TTS clip for row {row+1}: {path}")
    def regen_row(self,row):
        if row>=len(self.segments):return
        self.start_job("regen", segments=[self.segments[row]])
    def preview_row(self):
        row = self.table.currentRow()
        if 0 <= row < len(self.segments):
            self.start_job("render", preview_id=self.segments[row]["id"])
        else:
            QMessageBox.information(self,"Preview","Select a subtitle row first.")

    def start_job(self,action,segments=None,preview_id=None):
        if self.worker_handle:return
        if action in ("transcribe","run_all","render") and not self.video_path:
            if action=="run_all":QMessageBox.critical(self,"Auto-Dub unavailable","Load a video before running Auto-Dub All (1→4).")
            else:QMessageBox.information(self,"Load video","Load a video first.")
            return
        self.set_busy(True); self.progress.setValue(0); self.status_label.setText(f"Running {action}…")
        if action in ("render","run_all","tts","regen"):
            # QMediaPlayer can retain a handle to a row clip opened by Play. Release it
            # before TTS replaces that clip; Windows otherwise rejects the rename.
            self.player.stop(); self.player.setSource(QUrl()); self.play_btn.setText("Play"); self.play_btn.setIcon(icon("play", "#FFFFFF", 14)); self.source_btn.setText("Original Video"); self._show_video_placeholder()
        from src.app_settings import render_options
        options = render_options(self.settings, self._project_data())
        options["mix_config"] = options.pop("config")
        options["keep_original"] = options.pop("keep_original_vocals")
        dest=self.output_path()
        if preview_id is not None:
            dest=Path(self.workspace.rel)/"preview.mp4"
        profile=load_series(self.active_series.currentData(),ROOT/'series') if self.active_series.currentData() and action in ('translate','tts','run_all','regen') else None
        selection=self.voice.currentData();profile_id=selection if selection not in ('M','F') else None
        worker=WorkerHandle(action, preview_id=preview_id, max_tts_speed=self.max_tts_speed.value(),
            video=self.video_path, srt=self.srt_path, voice=selection, segments=segments or self.segments,
            output_path=str(dest), series_profile=profile, tts_engine=self.tts_engine.currentData(),
            voice_profile_id=profile_id, work_dir=self.workspace.rel, timeline_path=str(self.workspace.timeline),
            **options)
        self.worker_handle=worker
        # Every connection below must target a bound method of this QObject. A lambda has no
        # receiver context, so Qt cannot tell which thread owns it and falls back to a direct
        # call: the slot then ran inside the worker thread and touched the table widget from
        # there, which froze the process at 100%. Storing the action lets the slot stay a
        # real method and stay queued onto the UI thread.
        self._job_action=action
        worker.worker.log.connect(self.log_line); worker.worker.progress.connect(self.progress.setValue); worker.worker.finished.connect(self._on_worker_finished); worker.worker.error.connect(self.job_error); worker.thread.finished.connect(self.job_thread_finished)
    def _on_worker_finished(self,result):
        """Queued slot: runs on the UI thread, so touching widgets here is safe."""
        self.job_finished(getattr(self,"_job_action",""),result)
    def set_busy(self,busy):
        for button in [self.load_btn,self.srt_btn,self.read_screen_btn,self.settings_btn,self.output_btn,*self.step_buttons,self.apply_voice,self.add_btn,self.del_btn,self.reload_btn]:button.setDisabled(busy)
        self.table.setDisabled(busy)
    def job_finished(self,action,result):
        if action=="check":
            self.preflight_issues=result["issues"]
            self.populate_table()
            self.show_preflight()
        if isinstance(result,list): self.segments=result; self.populate_table(); save_timeline(self.segments,TIMELINE)
        elif action=="run_all":
            self.load_segments(); self._history_state=json.loads(json.dumps(self.segments))
        if action=="regen": self.log_line("Single row TTS regenerated"); self.save_edits()
        if action in ("render","run_all"):
            self.last_render=str(result); self.player.setSource(QUrl.fromLocalFile(str(result))); self.player.pause(); self.update_source_toggle(); self.log_line(f"Render complete: {result}")
        elif action in ("tts","regen"):
            self._restore_video_preview()
        self.status_label.setText("Ready"); self.progress.setValue(100)
    def job_error(self,error):
        if isinstance(error, InterruptedError):
            # Cooperative cancellation is a deliberate stop, not a pipeline failure.
            self.log_line(str(error)); self.status_label.setText("Stopped"); self.progress.setValue(0)
            return
        self.log_line(error)
        if getattr(self,"_job_action","") in ("run_all","tts"):
            # The worker saved the translated timeline before speech synthesis began.
            # Load it so users can inspect/fix the rows whose voice request failed.
            try:
                self.load_segments(); self._history_state=json.loads(json.dumps(self.segments))
            except Exception as exc:
                self.log_line(f"Could not reload the saved timeline after failure: {exc}")
        self._restore_video_preview()
        self.status_label.setText("Failed"); self.progress.setValue(0)
        QMessageBox.critical(self,"Pipeline failed",str(error)[:4000])
    def _restore_video_preview(self):
        if self.video_path and Path(self.video_path).is_file():
            self.player.stop(); self.player.setSource(QUrl.fromLocalFile(self.video_path)); self.player.pause()
            self._hide_video_placeholder(); self.source_btn.setText("Original Video"); self.update_source_toggle()
    def job_thread_finished(self):
        self.worker_handle=None; self.set_busy(False)
