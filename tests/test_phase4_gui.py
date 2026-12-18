import os,tempfile,unittest
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication
from src.ui.series_dialog import SeriesDialog
from src.ui.batch_dialog import BatchDialog
APP=QApplication.instance() or QApplication([])
class Phase4GuiTests(unittest.TestCase):
 def test_dialogs(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td); (root/'series').mkdir(); (root/'presets').mkdir(); inp=root/'episodes'; inp.mkdir(); (inp/'ep1.mp4').touch(); (inp/'ep1.srt').touch()
   series=SeriesDialog(series_dir=root/'series'); series.name.setText('Demo Series'); row=series.add_glossary_row(); series.table.item(row,0).setText('Name'); series.table.item(row,1).setText('ឈ្មោះ'); data=series.save_current(); self.assertTrue(data); self.assertEqual(series.table.rowCount(),1)
   batch=BatchDialog(presets_dir=root/'presets',series_dir=root/'series'); eps=batch.load_folder(inp); self.assertEqual(len(eps),1); self.assertEqual(batch.table.item(0,1).text(),'Yes')
   series.close(); batch.close()
if __name__=='__main__':unittest.main(verbosity=2)
