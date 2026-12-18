from __future__ import annotations
from pathlib import Path
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QGridLayout,QComboBox,QPushButton,QTableWidget,QTableWidgetItem,QHeaderView,QLabel,QLineEdit,QMessageBox,QInputDialog)
from src.series_profile import list_series,load_series,save_series,delete_series
from .theme import section_label, field_label, card_meta

class SeriesDialog(QDialog):
 def __init__(self,parent=None,series_dir='series'):
  super().__init__(parent); self.setWindowTitle('Series Profiles & Glossary'); self.resize(900,640); self.series_dir=Path(series_dir)
  root=QVBoxLayout(self); root.setContentsMargins(20,18,20,18); root.setSpacing(10)
  title=QLabel('Series Glossary'); title.setObjectName('brandTitle')
  subtitle=card_meta('Keep character names, Khmer spellings and preferred voices consistent across every episode.'); subtitle.setWordWrap(True)
  root.addWidget(title); root.addWidget(subtitle)
  root.addWidget(section_label('SERIES'))
  row=QHBoxLayout(); row.setSpacing(6); self.selector=QComboBox(); self.refresh(); row.addWidget(self.selector,1); self.create_btn=QPushButton('Create'); self.create_btn.setObjectName('smallButton'); self.delete_btn=QPushButton('Delete'); self.delete_btn.setObjectName('smallButton'); row.addWidget(self.create_btn); row.addWidget(self.delete_btn); root.addLayout(row)
  self.name=QLineEdit(); self.output_folder=QLineEdit('output')
  form=QGridLayout(); form.setHorizontalSpacing(10); form.setVerticalSpacing(4); form.addWidget(field_label('Name'),0,0); form.addWidget(field_label('Output folder'),0,1)
  form.addWidget(self.name,1,0); form.addWidget(self.output_folder,1,1); form.setColumnStretch(0,1); form.setColumnStretch(1,1); root.addLayout(form)
  root.addWidget(section_label('GLOSSARY'))
  self.table=QTableWidget(0,4); self.table.setHorizontalHeaderLabels(['Source Term','Target Khmer','Forbidden Variants','Note']); self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); self.table.setAlternatingRowColors(True); self.table.setShowGrid(False); self.table.verticalHeader().setVisible(False); root.addWidget(self.table,1)
  buttons=QHBoxLayout(); buttons.setSpacing(6); self.add_btn=QPushButton('Add Row'); self.add_btn.setObjectName('smallButton'); self.delete_row_btn=QPushButton('Delete Row'); self.delete_row_btn.setObjectName('smallButton'); self.save_btn=QPushButton('Save Series'); self.save_btn.setObjectName('primaryButton'); buttons.addWidget(self.add_btn); buttons.addWidget(self.delete_row_btn); buttons.addStretch(1); buttons.addWidget(self.save_btn); root.addLayout(buttons)
  root.addWidget(section_label('VOICE OVERRIDES'))
  self.voice_fields={}
  voices=QGridLayout(); voices.setHorizontalSpacing(8); voices.setVerticalSpacing(4)
  for column,text in enumerate(('Voice','Pitch','Rate')): voices.addWidget(field_label(text),0,column+1)
  for row_index,(code,voice) in enumerate([('M','km-KH-PisethNeural'),('F','km-KH-SreymomNeural')],1):
   voices.addWidget(field_label('Male' if code=='M' else 'Female'),row_index,0); fields=[]
   for column,value in enumerate((voice,'+0Hz','+0%')):
    w=QLineEdit(value); voices.addWidget(w,row_index,column+1); fields.append(w)
   self.voice_fields[code]=fields
  voices.setColumnStretch(1,2); voices.setColumnStretch(2,1); voices.setColumnStretch(3,1); root.addLayout(voices)
  self.selector.currentTextChanged.connect(self.load_selected); self.create_btn.clicked.connect(self.create_series); self.delete_btn.clicked.connect(self.delete_selected); self.add_btn.clicked.connect(self.add_glossary_row); self.delete_row_btn.clicked.connect(self.delete_glossary_row); self.save_btn.clicked.connect(self.save_current)
  if self.selector.count():self.load_selected(self.selector.currentText())
 def refresh(self): self.selector.clear(); self.selector.addItems(list_series(self.series_dir))
 def add_glossary_row(self):
  row=self.table.rowCount(); self.table.insertRow(row)
  for col in range(4):self.table.setItem(row,col,QTableWidgetItem(''))
  return row
 def delete_glossary_row(self):
  row=self.table.currentRow()
  if row>=0:self.table.removeRow(row)
 def create_series(self):
  name,ok=QInputDialog.getText(self,'New Series','Series name')
  if ok and name.strip():
   save_series(name,{'name':name,'output_folder':'output','glossary':[],'voice_overrides':{}},self.series_dir); self.refresh(); self.selector.setCurrentText(name.lower().replace(' ','_'))
 def load_selected(self,name):
  if not name:return
  try:data=load_series(name,self.series_dir)
  except Exception:return
  self.name.setText(data.get('name',name)); self.output_folder.setText(data.get('output_folder','output')); self.table.setRowCount(0)
  for entry in data.get('glossary',[]):
   row=self.add_glossary_row()
   values=[entry.get('source_term',''),entry.get('target_khmer',''),', '.join(entry.get('forbidden_variants',[])),entry.get('note','')]
   for c,v in enumerate(values):self.table.item(row,c).setText(str(v))
  for code,fields in self.voice_fields.items():
   override=data.get('voice_overrides',{}).get(code,{})
   for w,key,default in zip(fields,('voice','pitch','rate'),('km-KH-PisethNeural' if code=='M' else 'km-KH-SreymomNeural','+0Hz','+0%')):w.setText(override.get(key,default))
 def save_current(self):
  data={'name':self.name.text().strip(),'preset_name':'default','output_folder':self.output_folder.text().strip(),'glossary':[],'voice_overrides':{}}
  for r in range(self.table.rowCount()):
   get=lambda c:self.table.item(r,c).text().strip() if self.table.item(r,c) else ''
   data['glossary'].append({'source_term':get(0),'target_khmer':get(1),'forbidden_variants':[v.strip() for v in get(2).split(',') if v.strip()],'note':get(3)})
  for code,fields in self.voice_fields.items():data['voice_overrides'][code]={'voice':fields[0].text().strip(),'pitch':fields[1].text().strip(),'rate':fields[2].text().strip()}
  if not data['name']:return False
  save_series(data['name'],data,self.series_dir); self.refresh(); self.selector.setCurrentText(data['name'].lower().replace(' ','_')); return data
 def delete_selected(self):
  name=self.selector.currentText()
  if name:delete_series(name,self.series_dir); self.refresh()
