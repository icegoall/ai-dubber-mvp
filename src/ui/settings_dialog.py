from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QTabWidget, QWidget, QFormLayout,
    QLineEdit, QPushButton, QComboBox, QCheckBox, QLabel, QFileDialog,
    QTableWidget, QTableWidgetItem, QHeaderView, QApplication, QListWidget,
)

from src.app_settings import (
    DEFAULT_GATEWAY_URL, AppSettings, load_settings, save_settings,
    resolve_ffmpeg_binaries,
)
from src.diagnostics import collect_diagnostics, format_diagnostics_report
from src.settings_search import SettingEntry, search_settings
from .theme import LiteralTabWidget, section_label


GEMINI_MODELS = (
    ("gemini-3.8-flash", "Recommended — current Gemini Flash"),
    ("gemini-4-hydrogen", "Gemini 4 reasoning — quota may vary"),
    ("gemini-4-carbon", "Highest reasoning — may require paid API quota"),
    ("gemini-4-neon", "High quality with faster responses"),
    ("gemini-3.5-flash-lite", "Fast, low-cost translation"),
    ("gemini-3.1-flash-lite", "Lightweight Gemini Flash model"),
)


class ApiTestWorker(QObject):
    finished = Signal(bool, str)

    def __init__(self, base_url, key):
        super().__init__()
        self.base_url = base_url
        self.key = key

    def run(self):
        if not self.key:
            self.finished.emit(False, "Enter a Gemini API key first.")
            return
        try:
            import httpx

            url = f"{self.base_url.rstrip('/')}/models?pageSize=1"
            response = httpx.get(
                url,
                headers={"x-goog-api-key": self.key},
                timeout=12,
            )
            if 200 <= response.status_code < 300:
                self.finished.emit(True, "Connected to Gemini API")
            else:
                detail = (response.text or "").strip()[:500]
                suffix = f": {detail}" if detail else ""
                self.finished.emit(False, f"HTTP {response.status_code}{suffix}")
        except Exception as exc:
            self.finished.emit(False, f"Connection failed: {exc}")


class SettingsDialog(QDialog):
    def __init__(self, parent=None, settings=None, path=None):
        super().__init__(parent)
        self.setWindowTitle("Settings & Hardware Diagnostics")
        self.resize(930, 730)
        self.parent_window = parent
        self.path = Path(path) if path else getattr(parent, "settings_path", None)
        self.settings = settings or load_settings(self.path)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)
        title = QLabel("Settings")
        title.setObjectName("brandTitle")
        subtitle = QLabel("API access, model defaults, binaries and hardware diagnostics.")
        subtitle.setObjectName("brandSubtitle")
        root.addWidget(title)
        root.addWidget(subtitle)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search settings (for example: font, crash, gpu)")
        root.addWidget(self.search_edit)
        self.search_results = QListWidget()
        self.search_results.setMaximumHeight(96)
        self.search_results.setVisible(False)
        root.addWidget(self.search_results)
        self.tabs = LiteralTabWidget()
        self.tabs.setObjectName("settingsTabs")
        root.addWidget(self.tabs)

        api = QWidget()
        layout = QVBoxLayout(api)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setHorizontalSpacing(16)
        form.setVerticalSpacing(9)
        self.api_key = QLineEdit(self.settings.gemini_api_key)
        self.api_key.setPlaceholderText("AIza...")
        self.api_key.setEchoMode(QLineEdit.Password)
        self.show_key = QPushButton("Show")
        key_row = QHBoxLayout()
        key_row.addWidget(self.api_key)
        key_row.addWidget(self.show_key)
        form.addRow("Gemini API Key", key_row)

        self.gateway = QLineEdit(self.settings.gateway_url or DEFAULT_GATEWAY_URL)
        self.gateway.setPlaceholderText(DEFAULT_GATEWAY_URL)
        form.addRow("Base URL", self.gateway)

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        for model_id, description in GEMINI_MODELS:
            self.model.addItem(f"{model_id} — {description}", model_id)
            self.model.setItemData(self.model.count() - 1, description, Qt.ToolTipRole)
        model_index = self.model.findData(self.settings.translation_model)
        if model_index >= 0:
            self.model.setCurrentIndex(model_index)
        else:
            self.model.setEditText(self.settings.translation_model)
        form.addRow("Translation Model", self.model)

        self.font = QComboBox()
        self.font.setEditable(True)
        self.font.addItems(["Khmer OS Battambang", "Leelawadee UI", "Noto Sans Khmer", "Segoe UI"])
        self.font.setCurrentText(self.settings.default_khmer_font)
        form.addRow("Default Khmer Font", self.font)

        self.ffmpeg = QLineEdit(self.settings.ffmpeg_path)
        self.ffprobe = QLineEdit(self.settings.ffprobe_path)
        form.addRow("FFmpeg Path", self._path_row(self.ffmpeg, "ffmpeg"))
        form.addRow("FFprobe Path", self._path_row(self.ffprobe, "ffprobe"))

        self.low_spec = QCheckBox("Enable Low-Spec Smooth Mode")
        self.low_spec.setChecked(self.settings.low_spec_mode)
        form.addRow(self.low_spec)
        self.autosave = QCheckBox("Enable 2-Minute Autosave")
        self.autosave.setChecked(self.settings.autosave_enabled)
        form.addRow(self.autosave)
        self.default_folder = QLineEdit(self.settings.default_save_dir)
        self.default_folder.setPlaceholderText("Folder for new projects")
        form.addRow("Default Save Folder", self._path_row(self.default_folder, "folder", directory=True))
        self.build_search_index()
        layout.addLayout(form)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.test_btn = QPushButton("Test API Connection")
        self.test_btn.setObjectName("smallButton")
        self.save_btn = QPushButton("Save Settings")
        self.save_btn.setObjectName("primaryButton")
        actions.addWidget(self.test_btn)
        actions.addStretch(1)
        actions.addWidget(self.save_btn)
        layout.addLayout(actions)
        self.api_status = QLabel("")
        self.api_status.setObjectName("fieldHint")
        self.api_status.setWordWrap(True)
        layout.addWidget(self.api_status)
        self.tabs.addTab(api, "API & General")

        diag = QWidget()
        diag_layout = QVBoxLayout(diag)
        diag_layout.setContentsMargins(0, 12, 0, 0)
        diag_layout.setSpacing(10)
        self.summary = QLabel()
        self.summary.setObjectName("fieldHint")
        self.summary.setWordWrap(True)
        diag_layout.addWidget(self.summary)
        self.engines = QTableWidget(0, 4)
        self.engines.setHorizontalHeaderLabels(["Engine", "Status", "Purpose", "Install Command"])
        self.engines.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        diag_layout.addWidget(self.engines)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.refresh_btn = QPushButton("Refresh Scan")
        self.copy_btn = QPushButton("Copy Report")
        self.refresh_btn.setObjectName("smallButton")
        self.copy_btn.setObjectName("smallButton")
        buttons.addWidget(self.refresh_btn)
        buttons.addWidget(self.copy_btn)
        diag_layout.addLayout(buttons)
        self.tabs.addTab(diag, "Hardware & Engines")

        self.show_key.clicked.connect(self.toggle_key)
        self.test_btn.clicked.connect(self.test_connection)
        self.save_btn.clicked.connect(self.save)
        self.refresh_btn.clicked.connect(self.refresh_diagnostics)
        self.copy_btn.clicked.connect(self.copy_report)
        self.search_edit.textChanged.connect(self.update_search)
        self.search_results.itemClicked.connect(self.open_result)
        self.search_results.itemActivated.connect(self.open_result)
        self.update_search()
        self.refresh_diagnostics()

    def _path_row(self, line, name, directory=False):
        wrap = QWidget()
        row = QHBoxLayout(wrap)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        browse = QPushButton("Browse")
        browse.setObjectName("smallButton")
        row.addWidget(line)
        row.addWidget(browse)
        browse.clicked.connect(lambda: self.browse(line, name, directory))
        if not directory:
            auto = QPushButton("Auto-Detect")
            auto.setObjectName("smallButton")
            row.addWidget(auto)
            auto.clicked.connect(self.auto_detect)
        return wrap

    def browse(self, line, name, directory=False):
        if directory:
            path = QFileDialog.getExistingDirectory(self, f"Select {name}", line.text().strip())
        else:
            path, _ = QFileDialog.getOpenFileName(
                self, f"Select {name}", filter="Executable (*.exe);;All files (*)"
            )
        if path:
            line.setText(path)

    def auto_detect(self):
        ffmpeg, ffprobe = resolve_ffmpeg_binaries(AppSettings(ffmpeg_path="", ffprobe_path=""))
        self.ffmpeg.setText(ffmpeg if Path(ffmpeg).is_file() else "")
        self.ffprobe.setText(ffprobe if Path(ffprobe).is_file() else "")

    def toggle_key(self):
        visible = self.api_key.echoMode() == QLineEdit.Password
        self.api_key.setEchoMode(QLineEdit.Normal if visible else QLineEdit.Password)
        self.show_key.setText("Hide" if visible else "Show")

    def test_connection(self):
        if getattr(self, "_thread", None):
            return
        self._thread = QThread(self)
        self._worker = ApiTestWorker(self.gateway.text().strip(), self.api_key.text().strip())
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self.api_test_done)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.cleanup)
        self.test_btn.setEnabled(False)
        self._thread.start()

    def api_test_done(self, ok, message):
        self.api_status.setText(message if ok else f"Failed — {message}")

    def cleanup(self):
        self._worker = None
        self._thread = None
        self.test_btn.setEnabled(True)

    def _model_id(self):
        index = self.model.currentIndex()
        if index >= 0 and self.model.currentText() == self.model.itemText(index):
            model_id = self.model.itemData(index)
            if model_id:
                return str(model_id)
        return self.model.currentText().strip()

    def build_search_index(self):
        """Every setting a user might search for, mapped to the tab and control that owns it."""
        self.search_index = [
            SettingEntry('api_key', 'API & General', 'Gemini API Key', 'gemini google translate token'),
            SettingEntry('gateway', 'API & General', 'Base URL', 'endpoint url'),
            SettingEntry('model', 'API & General', 'Translation Model', 'gemini llm translate'),
            SettingEntry('font', 'API & General', 'Default Khmer Font', 'khmer unicode typeface'),
            SettingEntry('ffmpeg', 'API & General', 'FFmpeg Path', 'binary executable'),
            SettingEntry('ffprobe', 'API & General', 'FFprobe Path', 'binary executable'),
            SettingEntry('low_spec', 'API & General', 'Low-Spec Smooth Mode', 'slow pc performance'),
            SettingEntry('autosave', 'API & General', '2-Minute Autosave', 'backup crash recovery'),
            SettingEntry('default_folder', 'API & General', 'Default Save Folder', 'projects where files go'),
            SettingEntry('logs', 'Application Logs', 'Application Logs', 'log pane history'),
            SettingEntry('engines', 'Hardware & Engines', 'Hardware & Engines', 'gpu vram torch demucs'),
        ]

    def _widget_for(self, key):
        return {'api_key': self.api_key, 'gateway': self.gateway, 'model': self.model,
                'font': self.font, 'ffmpeg': self.ffmpeg, 'ffprobe': self.ffprobe,
                'low_spec': self.low_spec, 'autosave': self.autosave,
                'default_folder': self.default_folder, 'engines': self.engines}.get(key)

    def update_search(self):
        self.search_results.clear()
        matches = search_settings(self.search_index, self.search_edit.text()) if self.search_edit.text().strip() else []
        for entry in matches:
            self.search_results.addItem(f"{entry.tab}  ›  {entry.label}")
        self.search_results.setVisible(bool(matches))

    def open_result(self, item):
        index = self.search_results.row(item)
        matches = search_settings(self.search_index, self.search_edit.text())
        if not 0 <= index < len(matches):
            return
        entry = matches[index]
        if entry.key == 'logs':
            window = self.parent_window
            if window is not None and hasattr(window, 'show_logs_tab'):
                self.accept()
                window.show_logs_tab()
            return
        for position in range(self.tabs.count()):
            if self.tabs.tabText(position) == entry.tab:
                self.tabs.setCurrentIndex(position)
                break
        widget = self._widget_for(entry.key)
        if widget is not None:
            widget.setFocus()

    def settings_from_ui(self):
        current = self.settings
        return AppSettings(
            gemini_api_key=self.api_key.text().strip(),
            gateway_url=self.gateway.text().strip() or DEFAULT_GATEWAY_URL,
            translation_model=self._model_id(),
            default_khmer_font=self.font.currentText().strip(),
            ffmpeg_path=self.ffmpeg.text().strip(),
            ffprobe_path=self.ffprobe.text().strip(),
            low_spec_mode=self.low_spec.isChecked(),
            autosave_enabled=self.autosave.isChecked(),
            default_save_dir=self.default_folder.text().strip(),
            # This dialog edits API/hardware settings only. The render defaults it does not
            # show are carried over, so saving here cannot silently reset them.
            render_bgm_volume=current.render_bgm_volume,
            render_voice_volume=current.render_voice_volume,
            render_ducking_enabled=current.render_ducking_enabled,
            render_ducking_strength=current.render_ducking_strength,
            render_burn_subs=current.render_burn_subs,
            render_font=current.render_font,
            render_font_size=current.render_font_size,
            render_outline=current.render_outline,
            render_margin_v=current.render_margin_v,
            render_final_speed=current.render_final_speed,
        )

    def save(self):
        self.settings = self.settings_from_ui()
        save_settings(self.settings, self.path)
        if self.parent_window and hasattr(self.parent_window, "apply_settings"):
            self.parent_window.apply_settings(self.settings)
        self.api_status.setText("Settings saved.")
        return self.settings

    def refresh_diagnostics(self):
        self.diag = collect_diagnostics(self.settings)
        self.summary.setText(
            f"{self.diag['smart_tier']} — CPU {self.diag['cpu_cores']} cores · "
            f"RAM {self.diag['ram_gb']} GB · {self.diag['gpu']} "
            f"({self.diag['vram_gb']} GB VRAM)\n"
            f"FFmpeg: {'Available' if self.diag['ffmpeg_exists'] else 'Missing'} — "
            f"{self.diag['ffmpeg_version']}\n{self.diag['recommendation']['advice']}"
        )
        self.engines.setRowCount(len(self.diag["engines"]))
        for row, engine in enumerate(self.diag["engines"]):
            values = (
                engine["name"],
                "Installed" if engine["installed"] else "Optional",
                engine["purpose"],
                engine["install_hint"],
            )
            for col, value in enumerate(values):
                self.engines.setItem(row, col, QTableWidgetItem(str(value)))

    def copy_report(self):
        report = format_diagnostics_report(self.diag)
        QApplication.clipboard().setText(report)
        return report
