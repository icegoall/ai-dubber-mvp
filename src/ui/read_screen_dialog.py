from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import Qt, QRect, QThread
from PySide6.QtGui import QPixmap, QPainter, QPen, QColor
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSlider, QDoubleSpinBox, QCheckBox,
    QPushButton, QProgressBar, QTableWidget, QTableWidgetItem, QHeaderView, QWidget,
    QGridLayout, QAbstractItemView,
)

from src.proc import text_kwargs
from src.screen_reader import ocr_backend_name, extract_preview_frame, detect_subtitle_region, DEFAULT_ROI
from src.series_profile import load_series
from .workers import ReadScreenWorker
from .theme import card_meta, field_label, section_label


class RoiPreview(QWidget):
    def __init__(self):
        super().__init__()
        self.image = QPixmap()
        self.roi = DEFAULT_ROI
        self.setMinimumSize(360, 200)

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor('#080C13'))
        if not self.image.isNull():
            scaled = self.image.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            x = (self.width() - scaled.width()) // 2
            y = (self.height() - scaled.height()) // 2
            p.drawPixmap(x, y, scaled)
            rx, ry, rw, rh = self.roi
            rect = QRect(
                x + int(rx * scaled.width()), y + int(ry * scaled.height()),
                int(rw * scaled.width()), int(rh * scaled.height()),
            )
            p.setPen(QPen(QColor(255, 190, 60), 2, Qt.PenStyle.DashLine))
            p.fillRect(rect, QColor(255, 180, 30, 45))
            p.drawRect(rect)


def _duration_ms(video):
    ffprobe = shutil.which('ffprobe') or 'ffprobe'
    result = subprocess.run(
        [ffprobe, '-v', 'error', '-show_entries', 'format=duration',
         '-of', 'default=noprint_wrappers=1:nokey=1', str(video)],
        **text_kwargs(),
    )
    return int(float(result.stdout.strip()) * 1000) if result.returncode == 0 else 0


class RegionWorker(ReadScreenWorker):
    def run(self):
        try:
            self.finished.emit({'detected_roi': detect_subtitle_region(self.video, self.work_dir, ocr_fn=self.kwargs.get('ocr_fn'))})
        except Exception as e:
            self.error.emit(str(e))


class ReadScreenDialog(QDialog):
    def __init__(self, parent, video_path, work_dir='temp/ocr', series_profile=None, ocr_fn=None):
        super().__init__(parent)
        self.setWindowTitle('Read Screen (OCR)')
        self.resize(960, 800)
        self.video_path = video_path
        self.work_dir = Path(work_dir)
        self.series_profile = series_profile
        self.ocr_fn = ocr_fn
        self.result = None
        self._thread = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(8)
        title = QLabel("Read Hardcoded Subtitles")
        title.setObjectName("brandTitle")
        subtitle = card_meta("Preview a frame, position the OCR region, then extract recognized dialogue into the timeline.")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)
        ready = ocr_backend_name() == 'rapidocr'
        self.backend = QLabel('RapidOCR ready' if ready else 'Not installed — run: pip install rapidocr-onnxruntime')
        self.backend.setObjectName("voxBadge")
        self.backend.setWordWrap(True)
        root.addWidget(self.backend)

        self.preview = RoiPreview()
        root.addWidget(self.preview, 1)
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, _duration_ms(video_path))
        root.addWidget(self.seek)
        self.seek.sliderReleased.connect(self.show_frame)

        root.addWidget(section_label("OCR REGION"))
        roi_row = QGridLayout()
        roi_row.setHorizontalSpacing(10)
        roi_row.setVerticalSpacing(4)
        self.roi_sliders = {}
        for column, (key, value) in enumerate(zip(('x', 'y', 'w', 'h'), (5, 72, 90, 25))):
            roi_row.addWidget(field_label(key.upper()), 0, column)
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setRange(0, 100)
            slider.setValue(value)
            slider.valueChanged.connect(self.update_roi)
            self.roi_sliders[key] = slider
            roi_row.addWidget(slider, 1, column)
        root.addLayout(roi_row)
        self.detect_btn = QPushButton('Auto-Detect Region')
        self.detect_btn.setObjectName("smallButton")
        root.addWidget(self.detect_btn)
        self.detect_btn.clicked.connect(self.auto_detect)

        opts = QHBoxLayout()
        opts.setSpacing(10)
        self.fps = QDoubleSpinBox()
        self.fps.setRange(.5, 5)
        self.fps.setValue(2)
        self.translate = QCheckBox('Translate Immediately')
        self.auto_cover = QCheckBox('Auto-Cover Original Hardsubs')
        self.auto_cover.setChecked(False)
        opts.addWidget(field_label('FPS'))
        opts.addWidget(self.fps)
        opts.addWidget(self.translate)
        opts.addWidget(self.auto_cover)
        opts.addStretch(1)
        root.addLayout(opts)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['ID', 'Start (ms)', 'End (ms)', 'Detected Text', 'Khmer Translation'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        root.addWidget(self.table, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        root.addWidget(self.progress)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.read_btn = QPushButton('Read Subtitles')
        self.read_btn.setObjectName("primaryButton")
        self.use_btn = QPushButton('Use This Timeline')
        self.close_btn = QPushButton('Close')
        buttons.addWidget(self.read_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.use_btn)
        buttons.addWidget(self.close_btn)
        root.addLayout(buttons)

        self.read_btn.clicked.connect(self.read_subtitles)
        self.use_btn.clicked.connect(self.apply_result)
        self.close_btn.clicked.connect(self.accept)
        self.update_roi()
        self.show_frame()

    def roi(self):
        return tuple(self.roi_sliders[k].value() / 100 for k in ('x', 'y', 'w', 'h'))

    def update_roi(self, *_):
        self.preview.roi = self.roi()
        self.preview.update()

    def show_frame(self):
        try:
            path = extract_preview_frame(self.video_path, self.seek.value(), self.work_dir / 'preview.png')
            self.preview.image = QPixmap(str(path))
            self.preview.update()
        except Exception as e:
            self.backend.setText(str(e))

    def auto_detect(self):
        if self._thread:
            return
        self._thread = QThread(self)
        self._worker = RegionWorker(self.video_path, self.work_dir, ocr_fn=self.ocr_fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(self.region_done)
        self._worker.error.connect(self.backend.setText)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.cleanup)
        self.detect_btn.setEnabled(False)
        self._thread.start()

    def region_done(self, result):
        x, y, w, h = result['detected_roi']
        for k, v in zip(('x', 'y', 'w', 'h'), (x, y, w, h)):
            self.roi_sliders[k].setValue(max(0, min(100, round(v * 100))))

    def read_subtitles(self):
        if self._thread:
            return
        kwargs = {
            'fps': self.fps.value(), 'roi': self.roi(), 'translate': self.translate.isChecked(),
            'series_profile': self.series_profile, 'ocr_fn': self.ocr_fn,
        }
        self._thread = QThread(self)
        self._worker = ReadScreenWorker(self.video_path, self.work_dir, **kwargs)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.finished.connect(self.set_result)
        self._worker.error.connect(self.backend.setText)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.cleanup)
        self.read_btn.setEnabled(False)
        self._thread.start()

    def set_result(self, result):
        self.result = result
        segments = result.get('segments', [])
        self.table.setRowCount(len(segments))
        for r, s in enumerate(segments):
            for c, v in enumerate((s.get('id'), s.get('start_ms'), s.get('end_ms'), s.get('source_text', ''), s.get('target_text', ''))):
                self.table.setItem(r, c, QTableWidgetItem(str(v)))

    def apply_result(self):
        if not self.result:
            return False
        parent = self.parent()
        if parent and hasattr(parent, 'apply_screen_result'):
            parent.apply_screen_result(self.result, self.roi(), self.auto_cover.isChecked())
        self.accept()
        return True

    def cleanup(self):
        self._worker = None
        self._thread = None
        self.read_btn.setEnabled(True)
        self.detect_btn.setEnabled(True)
