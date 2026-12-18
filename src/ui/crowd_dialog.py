from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Qt
from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QSlider, QLabel, QPushButton, QSpinBox

from src.crowd_voice import CrowdConfig, generate_crowd_clip
from .theme import LiteralButton, card_meta, field_label, section_label


class CrowdWorker(QObject):
    finished = Signal(str)
    error = Signal(str)

    def __init__(self, text, path, config):
        super().__init__()
        self.text = text
        self.path = path
        self.config = config

    def run(self):
        try:
            self.finished.emit(str(generate_crowd_clip(self.text, self.path, self.config)))
        except Exception as e:
            self.error.emit(str(e))


class CrowdDialog(QDialog):
    def __init__(self, parent, row, segment):
        super().__init__(parent)
        self.setWindowTitle('Crowd Voice Builder')
        self.resize(560, 480)
        self.parent_window = parent
        self.row = row
        self.segment = segment
        self._thread = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)
        title = QLabel("Crowd Voice")
        title.setObjectName("brandTitle")
        subtitle = card_meta("Layer several takes into a group delivery and assign it to this dialogue row.")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        root.addWidget(section_label("ENSEMBLE"))
        self.count = QSpinBox()
        self.count.setRange(2, 16)
        self.count.setValue(5)
        root.addWidget(field_label("Voice Count"))
        root.addWidget(self.count)
        self.sliders = {}
        for key, label, default in (
            ('spread', 'Stereo Spread', 70),
            ('tightness', 'Tightness / Sync', 50),
            ('depth', 'Crowd Depth', 50),
        ):
            root.addWidget(field_label(label))
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(default)
            self.sliders[key] = slider
            root.addWidget(slider)
        root.addStretch(1)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.preview_btn = QPushButton('Preview Crowd Clip')
        self.preview_btn.setObjectName("smallButton")
        self.apply_btn = LiteralButton('Apply & Generate')
        self.apply_btn.setObjectName("primaryButton")
        buttons.addWidget(self.preview_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.apply_btn)
        root.addLayout(buttons)
        self.status = QLabel('')
        self.status.setObjectName("fieldHint")
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.preview_btn.clicked.connect(self.preview)
        self.apply_btn.clicked.connect(self.apply_and_generate)

    def config(self):
        return CrowdConfig(
            voice_count=self.count.value(),
            spread=self.sliders['spread'].value() / 100,
            tightness=self.sliders['tightness'].value() / 100,
            depth=self.sliders['depth'].value() / 100,
        )

    def apply_config(self, generate=False):
        cfg = self.config()
        self.segment['crowd_config'] = {
            'voice_count': cfg.voice_count, 'spread': cfg.spread,
            'tightness': cfg.tightness, 'depth': cfg.depth, 'seed': cfg.seed,
        }
        self.segment['tts_path'] = str(Path(self.segment.get('tts_path', 'temp/seg_0001.mp3')).with_suffix('.wav'))
        self.parent_window.save_edits()
        self.parent_window.populate_table()
        if generate:
            self._generate()
        return cfg

    def preview(self):
        self._generate(Path('temp/crowd_preview.wav'))

    def apply_and_generate(self):
        self.apply_config(generate=True)

    def _generate(self, path=None):
        if self._thread:
            return
        output = str(path or self.segment['tts_path'])
        self._thread = QThread(self)
        self._worker = CrowdWorker(
            self.segment.get('target_text') or self.segment.get('source_text', ''),
            output, self.config(),
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(lambda p: self.status.setText(f'Crowd clip ready: {p}'))
        self._worker.error.connect(self.status.setText)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.cleanup)
        self.apply_btn.setEnabled(False)
        self._thread.start()

    def cleanup(self):
        self._worker = None
        self._thread = None
        self.apply_btn.setEnabled(True)
