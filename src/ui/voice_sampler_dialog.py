from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Qt, QUrl
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFormLayout, QLabel,
    QLineEdit, QComboBox, QCheckBox, QSpinBox, QPushButton, QTableWidget,
    QTableWidgetItem, QHeaderView, QFileDialog, QScrollArea, QAbstractItemView,
    QSlider, QFrame,
)

from src.voice_profiles import (
    list_voice_profiles, save_voice_profile, delete_voice_profile,
    import_voice_samples, extract_voice_sample,
)
from src.voxcpm_engine import voxcpm_status
from .theme import LiteralButton, section_label, field_label, card_meta


class SampleWorker(QObject):
    finished = Signal(str)
    error = Signal(str)

    def __init__(self, *args, **kwargs):
        super().__init__()
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            self.finished.emit(str(extract_voice_sample(*self.args, **self.kwargs)))
        except Exception as e:
            self.error.emit(str(e))


class VoiceSamplerDialog(QDialog):
    def __init__(self, parent=None, source_path='', voices_dir='voices'):
        super().__init__(parent)
        self.setWindowTitle('Capture / Manage Voices')
        self.resize(1060, 760)
        self.source_path = source_path
        self.voices_dir = Path(voices_dir)
        self._thread = None
        self.sample_path = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(20, 18, 20, 18)
        outer.setSpacing(10)
        title = QLabel("Voice Library")
        title.setObjectName("brandTitle")
        subtitle = card_meta("Capture a reference clip, tune the delivery, and keep reusable voice profiles for your episodes.")
        subtitle.setWordWrap(True)
        outer.addWidget(title)
        outer.addWidget(subtitle)

        body = QHBoxLayout()
        body.setSpacing(16)
        outer.addLayout(body, 1)

        left_scroll = QScrollArea()
        left_scroll.setWidgetResizable(True)
        left_scroll.setFrameShape(QFrame.Shape.NoFrame)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        left_panel = QWidget()
        left_panel_layout = QVBoxLayout(left_panel)
        left_panel_layout.setContentsMargins(0, 0, 0, 0)
        left_panel_layout.setSpacing(8)
        left = QWidget()
        form = QVBoxLayout(left)
        form.setContentsMargins(0, 0, 8, 0)
        form.setSpacing(8)
        left_scroll.setWidget(left)
        left_panel_layout.addWidget(left_scroll, 1)
        body.addWidget(left_panel, 1)

        form.addWidget(section_label("SAMPLE SOURCE"))
        self.preview = QVideoWidget()
        self.preview.setMinimumHeight(150)
        form.addWidget(self.preview)
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 300000)
        form.addWidget(self.seek)
        self.start = QSpinBox()
        self.end = QSpinBox()
        self.start.setRange(0, 99999999)
        self.end.setRange(0, 99999999)
        self.end.setValue(5000)
        times = QGridLayout()
        times.setHorizontalSpacing(10)
        times.setVerticalSpacing(4)
        times.addWidget(field_label("Start (ms)"), 0, 0)
        times.addWidget(field_label("End (ms)"), 0, 1)
        times.addWidget(self.start, 1, 0)
        times.addWidget(self.end, 1, 1)
        form.addLayout(times)
        stamps = QHBoxLayout()
        stamps.setSpacing(6)
        self.set_start_btn = QPushButton('Set Start from Player')
        self.set_end_btn = QPushButton('Set End from Player')
        self.set_start_btn.setObjectName("smallButton")
        self.set_end_btn.setObjectName("smallButton")
        stamps.addWidget(self.set_start_btn)
        stamps.addWidget(self.set_end_btn)
        form.addLayout(stamps)
        self.duration = QLabel('Sample duration: 5.0 s')
        self.duration.setObjectName("fieldHint")
        form.addWidget(self.duration)
        filters = QHBoxLayout()
        filters.setSpacing(12)
        self.denoise = QCheckBox('Denoise')
        self.denoise.setChecked(True)
        self.mono = QCheckBox('Mono Center Extract')
        self.mono.setChecked(True)
        self.trim = QCheckBox('Trim Silence')
        self.trim.setChecked(True)
        filters.addWidget(self.denoise)
        filters.addWidget(self.mono)
        filters.addWidget(self.trim)
        filters.addStretch(1)
        form.addLayout(filters)

        form.addSpacing(4)
        form.addWidget(section_label("VOICE PROFILE"))
        self.profile_name = QLineEdit()
        self.profile_name.setPlaceholderText("For example: Narrator (Male)")
        self.gender = QComboBox()
        self.gender.addItems(['M', 'F'])
        self.engine = QComboBox()
        self.engine.addItems(['gemini-3.8-flash-tts', 'edge-tts', 'voxcpm2'])
        self.style = QLineEdit()
        self.prompt = QLineEdit()
        self.edge_voice = QLineEdit('km-KH-PisethNeural')
        self.edge_pitch = QLineEdit('+0Hz')
        self.edge_rate = QLineEdit('+0%')
        metadata = QFormLayout()
        metadata.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        metadata.setHorizontalSpacing(12)
        metadata.setVerticalSpacing(7)
        for label, widget in (
            ('Profile Name', self.profile_name),
            ('Gender', self.gender),
            ('Engine', self.engine),
            ('Style / Voice Design Prompt', self.style),
            ('Optional Reference Transcript', self.prompt),
            ('Edge Voice', self.edge_voice),
            ('Edge Pitch', self.edge_pitch),
            ('Edge Rate', self.edge_rate),
        ):
            metadata.addRow(label, widget)
        form.addLayout(metadata)
        self.status = QLabel(voxcpm_status())
        self.status.setObjectName("voxBadge")
        self.status.setWordWrap(True)
        form.addWidget(self.status)
        action = QHBoxLayout()
        action.setSpacing(6)
        self.extract_btn = LiteralButton('Extract & Save Profile')
        self.extract_btn.setObjectName("primaryButton")
        self.import_btn = QPushButton('Bulk Import WAV/MP3')
        self.import_btn.setObjectName("smallButton")
        action.addWidget(self.extract_btn)
        action.addWidget(self.import_btn)
        left_panel_layout.addLayout(action)

        right = QVBoxLayout()
        right.setSpacing(8)
        right.addWidget(section_label("SAVED VOICES"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['ID', 'Name', 'Gender', 'Engine'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        right.addWidget(self.table, 1)
        controls = QHBoxLayout()
        controls.setSpacing(6)
        self.preview_btn = QPushButton('Preview Sample')
        self.test_btn = QPushButton('Test Synthesize')
        self.delete_btn = QPushButton('Delete')
        self.preview_btn.setObjectName("smallButton")
        self.test_btn.setObjectName("smallButton")
        self.delete_btn.setObjectName("smallButton")
        controls.addWidget(self.preview_btn)
        controls.addWidget(self.test_btn)
        controls.addStretch(1)
        controls.addWidget(self.delete_btn)
        right.addLayout(controls)
        body.addLayout(right, 1)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.setVideoOutput(self.preview)
        self.seek.sliderMoved.connect(self.player.setPosition)
        if self.source_path:
            self.player.setSource(QUrl.fromLocalFile(str(Path(self.source_path).resolve())))
        self.player.durationChanged.connect(lambda duration: self.seek.setRange(0, duration))

        self.start.valueChanged.connect(self.update_duration)
        self.end.valueChanged.connect(self.update_duration)
        self.set_start_btn.clicked.connect(lambda: self.set_from_player(self.start))
        self.set_end_btn.clicked.connect(lambda: self.set_from_player(self.end))
        self.extract_btn.clicked.connect(self.extract_and_save)
        self.import_btn.clicked.connect(self.bulk_import)
        self.preview_btn.clicked.connect(self.preview_sample)
        self.delete_btn.clicked.connect(self.delete_selected)
        self.test_btn.clicked.connect(self.test_synthesize)
        self.table.itemSelectionChanged.connect(self.load_selected)
        self.refresh()

    def update_duration(self):
        secs = (self.end.value() - self.start.value()) / 1000
        self.duration.setText(
            f'Sample duration: {secs:.1f} s' + (' — choose 1–15 seconds' if not 1 <= secs <= 15 else '')
        )

    def set_from_player(self, widget):
        player = getattr(self.parent(), 'player', None)
        if player:
            widget.setValue(player.position())

    def profile_data(self, reference=None):
        pid = ''.join(c.lower() if c.isalnum() else '_' for c in self.profile_name.text()).strip('_')
        return {
            'id': pid, 'name': self.profile_name.text().strip(),
            'gender': self.gender.currentText(), 'engine': self.engine.currentText(),
            'reference_wav': str(reference or self.sample_path or ''),
            'prompt_text': self.prompt.text(), 'style_prompt': self.style.text(),
            'edge_voice': self.edge_voice.text(), 'edge_pitch': self.edge_pitch.text(),
            'edge_rate': self.edge_rate.text(),
        }

    def save_profile(self, reference=None):
        data = self.profile_data(reference)
        if not data['id']:
            return False
        save_voice_profile(data, self.voices_dir)
        self.refresh()
        return data

    def extract_and_save(self):
        if not self.source_path:
            return
        self._thread = QThread(self)
        dest = self.voices_dir / (self.profile_data()['id'] + '.wav')
        self._worker = SampleWorker(
            self.source_path, self.start.value(), self.end.value(), dest,
            self.denoise.isChecked(), self.mono.isChecked(), self.trim.isChecked(),
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self.extracted)
        self._worker.error.connect(self.status.setText)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.cleanup)
        self.extract_btn.setEnabled(False)
        self._thread.start()

    def extracted(self, path):
        self.sample_path = path
        self.save_profile(path)

    def cleanup(self):
        self._worker = None
        self._thread = None
        self.extract_btn.setEnabled(True)

    def bulk_import(self):
        paths, _ = QFileDialog.getOpenFileNames(self, 'Import Voice Samples', '', 'Audio (*.wav *.mp3)')
        if paths:
            import_voice_samples(paths, self.voices_dir)
            self.refresh()

    def refresh(self):
        self.profiles = list_voice_profiles(self.voices_dir)
        self.table.setRowCount(len(self.profiles))
        for row, profile in enumerate(self.profiles):
            for col, key in enumerate(('id', 'name', 'gender', 'engine')):
                self.table.setItem(row, col, QTableWidgetItem(str(profile.get(key, ''))))

    def selected_profile(self):
        row = self.table.currentRow()
        return self.profiles[row] if 0 <= row < len(self.profiles) else None

    def load_selected(self):
        profile = self.selected_profile()
        if profile:
            self.profile_name.setText(profile.get('name', ''))
            self.gender.setCurrentText(profile.get('gender', 'M'))
            self.engine.setCurrentText(profile.get('engine', 'edge-tts'))
            self.style.setText(profile.get('style_prompt', ''))
            self.prompt.setText(profile.get('prompt_text', ''))
            self.edge_voice.setText(profile.get('edge_voice', ''))
            self.edge_pitch.setText(profile.get('edge_pitch', '+0Hz'))
            self.edge_rate.setText(profile.get('edge_rate', '+0%'))

    def preview_sample(self):
        profile = self.selected_profile()
        if profile and Path(profile.get('reference_wav', '')).exists():
            self.player.setSource(QUrl.fromLocalFile(str(Path(profile['reference_wav']).resolve())))
            self.player.play()

    def test_synthesize(self):
        profile = self.selected_profile()
        if not profile:
            return
        from src.tts_engine import generate_single_segment
        target = Path('temp/voice_profile_test.wav')
        segment = {
            'id': 1, 'target_text': 'សួស្តី នេះជាការសាកល្បងសំឡេង។',
            'speaker': profile.get('gender', 'M'), 'voice_profile': profile['id'],
            'tts_path': str(target),
        }
        try:
            generate_single_segment(segment)
            self.player.setSource(QUrl.fromLocalFile(str(Path(segment['tts_path']).resolve())))
            self.player.play()
        except Exception as e:
            self.status.setText(str(e))

    def delete_selected(self):
        profile = self.selected_profile()
        if profile:
            delete_voice_profile(profile['id'], self.voices_dir)
            self.refresh()
