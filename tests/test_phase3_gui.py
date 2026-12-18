import os, tempfile, unittest
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication, QCheckBox
import src.ui.main_window as ui

APP=QApplication.instance() or QApplication([])

class GuiStudioTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory(); self.d=Path(self.temp.name)
  self.old_timeline,self.old_root=ui.TIMELINE,ui.ROOT
  ui.TIMELINE=self.d/'timeline.json'; ui.ROOT=self.d; (self.d/'output').mkdir(); (self.d/'presets').mkdir()
  ui.save_timeline([{'id':1,'start_ms':0,'end_ms':1000,'speaker':'M','source_text':'hello there','target_text':'សួស្តី there','tts_path':'missing1.mp3'}, {'id':2,'start_ms':1100,'end_ms':2000,'speaker':'F','source_text':'good morning','target_text':'អរុណសួស្តី','tts_path':'missing2.mp3'}],ui.TIMELINE)
  self.w=ui.MainWindow()
 def tearDown(self):
  self.w.close(); ui.TIMELINE=self.old_timeline; ui.ROOT=self.old_root; self.temp.cleanup()
 def test_tabs_merge_split_find_keep_undo_redo(self):
  self.assertEqual(self.w.tabs.count(),4)
  self.w.table.selectRow(0); self.w.table.selectionModel().select(self.w.table.model().index(1,0), __import__('PySide6.QtCore',fromlist=['QItemSelectionModel']).QItemSelectionModel.Select | __import__('PySide6.QtCore',fromlist=['QItemSelectionModel']).QItemSelectionModel.Rows); self.assertTrue(self.w.merge_selected()); self.assertEqual(len(self.w.segments),1); self.assertEqual(self.w.segments[0]['end_ms'],2000)
  self.w.table.selectRow(0); self.assertTrue(self.w.split_selected()); self.assertEqual(len(self.w.segments),2)
  self.assertEqual(self.w.replace_target_text('សួស','HI',True),2)
  self.w.table.cellWidget(0,6).findChild(QCheckBox).setChecked(True); self.assertTrue(self.w.segments[0]['keep_original'])
  self.w.undo(); self.assertFalse(self.w.segments[0].get('keep_original',False)); self.w.redo(); self.assertTrue(self.w.segments[0]['keep_original'])
  disk=ui.load_timeline(ui.TIMELINE); self.assertEqual(disk,self.w.segments)
 def test_preflight_highlight_project_and_preset(self):
  issues=self.w.run_preflight(); self.assertTrue(issues); self.assertIsNotNone(self.w.table.item(0,0).background().color())
  data=self.w._project_data(); save_path=self.d/'p.dubproj.json'; ui.save_project(save_path,data); self.w.load_project_data(ui.load_project(save_path)); self.assertEqual(self.w.tabs.count(),4)
  ui.save_preset('episode',data,self.d/'presets'); self.w.refresh_presets(); self.w.presets.setCurrentText('episode'); self.w.apply_selected_preset(); self.assertEqual(self.w._project_data()['separation_mode'],'background_only')

if __name__=='__main__':unittest.main(verbosity=2)


