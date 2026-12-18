from __future__ import annotations
from pathlib import Path
from PySide6.QtCore import QObject,QThread,Signal,Qt
from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QTableWidget,QTableWidgetItem,QHeaderView,QPushButton,QCheckBox,QSpinBox,QLabel,QDoubleSpinBox
from src.vad_utils import ensure_16k_wav,vad_backend_name
from src.start_time_aligner import analyze_start_times,apply_start_time_adjustments
from src.missed_parts import find_missed_parts,fill_missed_parts
from .theme import card_meta

class AnalysisWorker(QObject):
 finished=Signal(object); error=Signal(str)
 def __init__(self,timeline,wav):super().__init__();self.timeline=timeline;self.wav=wav
 def run(self):
  try:self.finished.emit(analyze_start_times(self.timeline,self.wav))
  except Exception as e:self.error.emit(str(e))

class StartTimeDialog(QDialog):
 def __init__(self,parent, timeline,wav_path, seek_callback=None, adjustments=None):
  super().__init__(parent); self.setWindowTitle('Start Time Sync'); self.resize(780,520); self.timeline=timeline; self.seek_callback=seek_callback; self.adjustments=[]
  root=QVBoxLayout(self); root.setContentsMargins(20,18,20,18); root.setSpacing(10)
  title=QLabel('Start Time Sync'); title.setObjectName('brandTitle'); root.addWidget(title)
  subtitle=card_meta('VAD suggests start-time shifts toward detected speech onsets. Choose the rows you want to apply.'); subtitle.setWordWrap(True); root.addWidget(subtitle)
  self.table=QTableWidget(0,6); self.table.setHorizontalHeaderLabels(['Apply','Row ID','Old Start','New Start','Shift (+ms)','Text']); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.table.setAlternatingRowColors(True); self.table.setShowGrid(False); self.table.verticalHeader().setVisible(False); root.addWidget(self.table,1)
  row=QHBoxLayout(); row.setSpacing(6); self.all_btn=QPushButton('Select All'); self.none_btn=QPushButton('Deselect All'); self.none_btn.setObjectName('smallButton'); self.all_btn.setObjectName('smallButton'); self.apply_btn=QPushButton('Apply Selected'); self.apply_btn.setObjectName('primaryButton'); self.close_btn=QPushButton('Close');
  for b in (self.all_btn,self.none_btn,self.apply_btn,self.close_btn):row.addWidget(b)
  root.addLayout(row); self.all_btn.clicked.connect(lambda:self._check_all(True)); self.none_btn.clicked.connect(lambda:self._check_all(False)); self.apply_btn.clicked.connect(self.apply_selected); self.close_btn.clicked.connect(self.accept); self.table.cellClicked.connect(self.seek_row)
  if adjustments is not None:self.set_adjustments(adjustments)
  else:
   self.thread=QThread(self); self.worker=AnalysisWorker(timeline,wav_path); self.worker.moveToThread(self.thread); self.thread.started.connect(self.worker.run); self.worker.finished.connect(self.set_adjustments); self.worker.error.connect(lambda e:self.table.setToolTip(e)); self.worker.finished.connect(self.thread.quit); self.worker.error.connect(self.thread.quit); self.thread.start()
 def set_adjustments(self,items):
  self.adjustments=list(items); self.table.setRowCount(len(items))
  for r,a in enumerate(items):
   cb=QCheckBox(); cb.setChecked(True); self.table.setCellWidget(r,0,cb)
   vals=(a.row_id,a.old_start_ms,a.new_start_ms,a.shift_ms,a.text_preview)
   for c,v in enumerate(vals,1):self.table.setItem(r,c,QTableWidgetItem(str(v)))
 def _check_all(self,value):
  for r in range(self.table.rowCount()):self.table.cellWidget(r,0).setChecked(value)
 def seek_row(self,row,_col):
  if self.seek_callback and row<len(self.adjustments):self.seek_callback(self.adjustments[row].old_start_ms)
 def selected_adjustments(self):return [a for r,a in enumerate(self.adjustments) if self.table.cellWidget(r,0).isChecked()]
 def apply_selected(self):
  if not self.parent():return
  win=self.parent(); apply_start_time_adjustments(win.segments,self.selected_adjustments()); win.populate_table(); win.save_edits(); win.log_line(f'Applied {len(self.selected_adjustments())} start-time sync adjustment(s)'); self.accept()

class FillWorker(QObject):
 finished=Signal(object,int); error=Signal(str)
 def __init__(self,video,timeline,gaps,work_dir,series):super().__init__(); self.args=(video,timeline,gaps,work_dir);self.series=series
 def run(self):
  try:
   updated,count=fill_missed_parts(*self.args,series_profile=self.series); self.finished.emit(updated,count)
  except Exception as e:self.error.emit(str(e))

class MissedPartsDialog(QDialog):
 def __init__(self,parent,video_path,timeline,work_dir='temp',series_profile=None):
  super().__init__(parent); self.setWindowTitle('Missed Parts'); self.resize(800,560); self.video_path=video_path; self.timeline=timeline; self.work_dir=Path(work_dir); self.series=series_profile; self.gaps=[]; self._thread=None
  root=QVBoxLayout(self); root.setContentsMargins(20,18,20,18); root.setSpacing(10)
  title=QLabel('Missed Parts'); title.setObjectName('brandTitle'); root.addWidget(title)
  subtitle=card_meta('Find dialogue that is not covered by a subtitle row and recover it for review.'); subtitle.setWordWrap(True); root.addWidget(subtitle)
  top=QHBoxLayout(); self.backend=QLabel(f'VAD: {vad_backend_name()}'); self.backend.setObjectName('fieldHint'); self.check_btn=QPushButton('Check Again'); self.check_btn.setObjectName('smallButton'); top.addWidget(self.backend); top.addStretch(1); top.addWidget(self.check_btn); root.addLayout(top)
  self.table=QTableWidget(0,5); self.table.setHorizontalHeaderLabels(['Check','Start (ms)','End (ms)','Duration (ms)','Source']); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.table.setAlternatingRowColors(True); self.table.setShowGrid(False); self.table.verticalHeader().setVisible(False); root.addWidget(self.table,1)
  form=QHBoxLayout(); form.setSpacing(6); self.start=QSpinBox(); self.start.setRange(0,99999999); self.end=QSpinBox(); self.end.setRange(0,99999999); self.current_btn=QPushButton('Use Current Video Time'); self.current_btn.setObjectName('smallButton'); form.addWidget(QLabel('Start (ms)'));form.addWidget(self.start);form.addWidget(QLabel('End (ms)'));form.addWidget(self.end);form.addWidget(self.current_btn);root.addLayout(form)
  buttons=QHBoxLayout(); buttons.setSpacing(6); self.add_btn=QPushButton('Add Custom Gap'); self.add_btn.setObjectName('smallButton'); self.remove_btn=QPushButton('Remove Selected'); self.remove_btn.setObjectName('smallButton'); self.fill_btn=QPushButton('Fill Selected Gaps'); self.fill_btn.setObjectName('primaryButton'); buttons.addWidget(self.add_btn);buttons.addWidget(self.remove_btn);buttons.addStretch(1);buttons.addWidget(self.fill_btn);root.addLayout(buttons)
  self.check_btn.clicked.connect(self.check_again);self.add_btn.clicked.connect(self.add_custom_gap);self.remove_btn.clicked.connect(self.remove_selected);self.current_btn.clicked.connect(self.use_current);self.fill_btn.clicked.connect(self.fill_selected)
  self.check_again()
 def _render_gaps(self):
  self.table.setRowCount(len(self.gaps))
  for r,g in enumerate(self.gaps):
   cb=QCheckBox();cb.setChecked(True);self.table.setCellWidget(r,0,cb)
   vals=(g.start_ms,g.end_ms,g.duration_ms,g.source.title())
   for c,v in enumerate(vals,1):self.table.setItem(r,c,QTableWidgetItem(str(v)))
 def check_again(self):
  wav=ensure_16k_wav(self.video_path,self.work_dir/'source_16k.wav'); self.gaps=find_missed_parts(self.timeline,wav); self._render_gaps()
 def add_custom_gap(self):
  a,b=self.start.value(),self.end.value()
  if b<=a:return False
  from src.missed_parts import MissedPart
  self.gaps.append(MissedPart(a,b,b-a,'manual'));self._render_gaps();return True
 def remove_selected(self):
  rows=sorted({i.row() for i in self.table.selectedIndexes()},reverse=True)
  for r in rows:self.gaps.pop(r)
  self._render_gaps()
 def use_current(self):
  pos=self.parent().player.position();self.start.setValue(pos);self.end.setValue(pos+1000)
 def fill_selected(self):
  selected=[g for r,g in enumerate(self.gaps) if self.table.cellWidget(r,0).isChecked()]
  if not selected or self._thread:return
  self._thread=QThread(self);self._worker=FillWorker(self.video_path,self.timeline,selected,self.work_dir,self.series);self._worker.moveToThread(self._thread);self._thread.started.connect(self._worker.run);self._worker.finished.connect(self.fill_finished);self._worker.error.connect(lambda e:self.backend.setText(e));self._worker.finished.connect(self._thread.quit);self._worker.error.connect(self._thread.quit);self._thread.finished.connect(self._worker.deleteLater);self._thread.finished.connect(self.cleanup);self.fill_btn.setEnabled(False);self._thread.start()
 def fill_finished(self,timeline,count):
  win=self.parent();win.segments=timeline;win.populate_table();win.save_edits();win.log_line(f'Recovered {count} dialogue line(s) from missed parts');self.accept()
 def cleanup(self):self._worker=None;self._thread=None;self.fill_btn.setEnabled(True)
