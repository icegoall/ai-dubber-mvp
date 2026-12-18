from __future__ import annotations
import math,os,shutil,struct,subprocess,tempfile,unittest
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication
from src.screen_reader import sample_roi_frames,read_screen_subtitles,detect_subtitle_region,ocr_backend_name
from src.ui.read_screen_dialog import ReadScreenDialog
from src.ui.main_window import MainWindow
import src.ui.main_window as ui
APP=QApplication.instance() or QApplication([])
FFMPEG=shutil.which('ffmpeg') or 'ffmpeg'
def make_video(path):
 r=subprocess.run([FFMPEG,'-y','-f','lavfi','-i','testsrc2=size=320x180:rate=10:duration=3','-c:v','libx264','-pix_fmt','yuv420p',str(path)],capture_output=True,text=True)
 if r.returncode:raise RuntimeError(r.stderr)
class Phase5BTests(unittest.TestCase):
 def test_sampling_dedup_and_translate(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);video=root/'tiny.mp4';make_video(video);frames=sample_roi_frames(video,root/'samples',fps=4);self.assertGreaterEqual(len(frames),10);self.assertTrue(all(Path(p).exists() for _,p in frames))
   texts={2:'你好世界',3:'你好世界',4:'你好 世界',5:'再见朋友',6:'再见朋友',7:'再见朋友',8:'X'}
   def ocr(path):
    n=int(Path(path).stem.split('_')[-1]);return texts.get(n,''),[[(50,120),(260,120),(260,160),(50,160)]] if texts.get(n) else []
   def trans(rows,series_profile=None):
    for row in rows:row['target_text']='ខ្មែរ'
   result=read_screen_subtitles(video,root/'read',fps=4,ocr_fn=ocr,translate=True,translate_fn=trans)
   self.assertEqual(len(result['segments']),2);self.assertEqual(result['segments'][0]['source_text'],'你好世界');self.assertEqual(result['segments'][1]['source_text'],'再见朋友')
   self.assertEqual(result['segments'][0]['start_ms'],250);self.assertEqual(result['segments'][0]['end_ms'],1000);self.assertEqual(result['segments'][0]['target_text'],'ខ្មែរ');self.assertEqual(result['frames_processed'],12)
   roi=detect_subtitle_region(video,root/'region',sample_count=2,ocr_fn=lambda p:('subtitle',[[(60,130),(250,130),(250,155),(60,155)]]));self.assertEqual(len(roi),4);self.assertTrue(all(0<=v<=1 for v in roi));self.assertIn(ocr_backend_name(),('rapidocr','unavailable'))
 def test_dialog_apply_cover_and_undo(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);video=root/'video.mp4';make_video(video); old=(ui.ROOT,ui.TIMELINE,ui.AUTOSAVE);ui.ROOT=root;ui.TIMELINE=root/'timeline.json';ui.AUTOSAVE=root/'autosave.json'
   try:
    win=MainWindow();win.video_path=str(video);dialog=ReadScreenDialog(win,video,root/'ocr',ocr_fn=lambda p:('',[]));self.assertEqual(set(dialog.roi_sliders),{'x','y','w','h'});dialog.roi_sliders['x'].setValue(12);dialog.roi_sliders['y'].setValue(70);dialog.roi_sliders['w'].setValue(75);dialog.roi_sliders['h'].setValue(22)
    dialog.set_result({'segments':[{'id':1,'start_ms':100,'end_ms':900,'speaker':'M','source_text':'screen text','target_text':'','tts_path':'temp/seg_0001.mp3'}],'detected_roi':(.12,.70,.75,.22),'frames_processed':4});self.assertFalse(dialog.auto_cover.isChecked());dialog.auto_cover.setChecked(True);dialog.apply_result();self.assertEqual(len(win.segments),1);self.assertTrue(win._project_data()["cover_box"]["enabled"]);self.assertEqual([s.value() for s in win.box_sliders.values()],[12,70,75,22]);win.undo();self.assertEqual(win.segments,[]);dialog.close();win.close()
   finally:ui.ROOT,ui.TIMELINE,ui.AUTOSAVE=old
if __name__=='__main__':unittest.main(verbosity=2)
