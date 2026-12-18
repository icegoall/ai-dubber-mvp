from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QLineEdit, QPushButton,
    QFileDialog, QComboBox, QCheckBox, QSpinBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QProgressBar, QPlainTextEdit, QLabel, QAbstractItemView,
)

from src.batch_runner import scan_episodes
from src.series_profile import list_series
from src.project_store import list_presets
from .workers import BatchWorker
from .theme import section_label, field_label, card_title, card_meta


class BatchDialog(QDialog):
    def __init__(self, parent=None, *, presets_dir='presets', series_dir='series'):
        super().__init__(parent)
        self.setWindowTitle('Automate Batch')
        self.resize(980, 720)
        self._thread = None
        self._worker = None

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 18)
        root.setSpacing(10)
        title = QLabel("Batch Automate")
        title.setObjectName("brandTitle")
        subtitle = card_meta("Dub a folder of episodes unattended, with optional presets, series glossaries and OCR.")
        subtitle.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(subtitle)

        root.addWidget(section_label("SOURCE & DESTINATION"))
        source = QGridLayout()
        source.setHorizontalSpacing(12)
        source.setVerticalSpacing(5)
        self.input = QLineEdit()
        self.input.setPlaceholderText("Folder containing episode videos")
        self.input_btn = QPushButton("Browse…")
        self.input_btn.setObjectName("smallButton")
        input_row = QHBoxLayout()
        input_row.setSpacing(6)
        input_row.addWidget(self.input, 1)
        input_row.addWidget(self.input_btn)
        source.addWidget(field_label("Input folder"), 0, 0)
        source.addWidget(field_label("Output folder"), 0, 1)
        source.addLayout(input_row, 1, 0)
        self.output = QLineEdit('output/batch')
        self.output.setPlaceholderText("Where dubbed episodes are written")
        self.output_btn = QPushButton("Browse…")
        self.output_btn.setObjectName("smallButton")
        output_row = QHBoxLayout()
        output_row.setSpacing(6)
        output_row.addWidget(self.output, 1)
        output_row.addWidget(self.output_btn)
        source.addLayout(output_row, 1, 1)
        source.setColumnStretch(0, 1)
        source.setColumnStretch(1, 1)
        root.addLayout(source)

        root.addWidget(section_label("OPTIONS"))
        options = QGridLayout()
        options.setHorizontalSpacing(12)
        options.setVerticalSpacing(6)
        self.preset = QComboBox()
        self.preset.addItem('None', '')
        for name in list_presets(presets_dir):
            self.preset.addItem(name, name)
        self.series = QComboBox()
        self.series.addItem('None', '')
        for name in list_series(series_dir):
            self.series.addItem(name, name)
        self.retries = QSpinBox()
        self.retries.setRange(0, 3)
        self.retries.setValue(2)
        self.skip = QCheckBox('Skip Existing')
        self.skip.setChecked(True)
        self.align = QCheckBox('Auto-Align Start Times')
        self.fill_gaps = QCheckBox('Auto-Fill Missed Parts')
        self.read_screen = QCheckBox('Use Read Screen (OCR)')
        self.auto_cover_ocr = QCheckBox('Auto-Cover Hardsubs from OCR')

        options.addWidget(field_label("Preset"), 0, 0)
        options.addWidget(field_label("Series"), 0, 1)
        options.addWidget(field_label("Retry attempts"), 0, 2)
        options.addWidget(self.preset, 1, 0)
        options.addWidget(self.series, 1, 1)
        options.addWidget(self.retries, 1, 2)
        options.addWidget(self.skip, 1, 3)
        options.addWidget(self.align, 2, 0)
        options.addWidget(self.fill_gaps, 2, 1)
        options.addWidget(self.read_screen, 2, 2)
        options.addWidget(self.auto_cover_ocr, 2, 3)
        options.setColumnStretch(0, 1)
        options.setColumnStretch(1, 1)
        options.setColumnStretch(2, 1)
        options.setColumnStretch(3, 1)
        root.addLayout(options)

        root.addWidget(section_label("EPISODES"))
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(['Episode', 'SRT Found', 'Status', 'Details'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMinimumHeight(150)
        root.addWidget(self.table, 2)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setTextVisible(False)
        root.addWidget(self.progress)
        self.progress_label = QLabel('0 / 0 episodes completed')
        self.progress_label.setObjectName("fieldHint")
        root.addWidget(self.progress_label)

        root.addWidget(section_label("ACTIVITY"))
        self.log = QPlainTextEdit()
        self.log.setObjectName("logView")
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setMinimumHeight(120)
        root.addWidget(self.log, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.start_btn = QPushButton('Start Batch')
        self.start_btn.setObjectName("primaryButton")
        self.stop_btn = QPushButton('Stop')
        self.stop_btn.setEnabled(False)
        self.open_btn = QPushButton('Open Output Folder')
        buttons.addWidget(self.start_btn)
        buttons.addWidget(self.stop_btn)
        buttons.addStretch(1)
        buttons.addWidget(self.open_btn)
        root.addLayout(buttons)

        self.input_btn.clicked.connect(self.choose_input)
        self.output_btn.clicked.connect(self.choose_output)
        self.start_btn.clicked.connect(self.start_batch)
        self.stop_btn.clicked.connect(self.stop_batch)
        self.open_btn.clicked.connect(self.open_output)

    def load_folder(self, folder):
        self.input.setText(str(folder))
        episodes = scan_episodes(folder)
        self.table.setRowCount(len(episodes))
        for row, ep in enumerate(episodes):
            self.table.setItem(row, 0, QTableWidgetItem(ep['stem']))
            self.table.setItem(row, 1, QTableWidgetItem('Yes' if ep['srt'] else 'No'))
            self.table.setItem(row, 2, QTableWidgetItem('Queued'))
            self.table.setItem(row, 3, QTableWidgetItem(''))
        self.progress.setValue(0)
        self.progress_label.setText(f'0 / {len(episodes)} episodes completed')
        return episodes

    def choose_input(self):
        folder = QFileDialog.getExistingDirectory(self, 'Input Folder')
        if folder:
            self.load_folder(folder)

    def choose_output(self):
        folder = QFileDialog.getExistingDirectory(self, 'Output Folder')
        if folder:
            self.output.setText(folder)

    def start_batch(self):
        if self._thread:
            return
        episodes = self.load_folder(self.input.text())
        count = len(episodes)
        if not count:
            return
        self._thread = QThread(self)
        self._worker = BatchWorker(
            input_dir=self.input.text(), output_dir=self.output.text(),
            preset=self.preset.currentData() or None,
            series_profile=self.series.currentData() or None,
            skip_existing=self.skip.isChecked(), max_retries=self.retries.value(),
            align_start_times=self.align.isChecked(), fill_missed_parts=self.fill_gaps.isChecked(),
            use_read_screen=self.read_screen.isChecked(), auto_cover_from_ocr=self.auto_cover_ocr.isChecked(),
        )
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.status.connect(self.update_status)
        self._worker.log.connect(self.log.appendPlainText)
        self._worker.finished.connect(self.batch_finished)
        self._worker.error.connect(self.log.appendPlainText)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self.cleanup)
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self._thread.start()

    def update_status(self, stem, state, detail):
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).text() == stem:
                self.table.item(row, 2).setText(state)
                self.table.item(row, 3).setText(detail)
                break
        done = sum(
            self.table.item(row, 2).text() in ('Completed', 'Skipped', 'Failed', 'Cancelled')
            for row in range(self.table.rowCount())
        )
        total = self.table.rowCount()
        self.progress_label.setText(f'{done} / {total} episodes completed')
        self.progress.setValue(int(done * 100 / total) if total else 0)

    def batch_finished(self, result):
        self.log.appendPlainText(f'Batch complete: {len(result)} result(s)')

    def stop_batch(self):
        if self._worker:
            self._worker.cancel()
            self.log.appendPlainText('Cancellation requested; stopping at the next stage boundary…')

    def open_output(self):
        path = Path(self.output.text())
        path.mkdir(parents=True, exist_ok=True)
        if sys.platform == 'win32':
            os.startfile(str(path))
        else:
            subprocess.Popen(['xdg-open', str(path)])

    def cleanup(self):
        self._worker = None
        self._thread = None
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
