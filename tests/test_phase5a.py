from __future__ import annotations
import math,os,struct,tempfile,unittest,wave
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication
from src.vad_utils import detect_speech_regions,ensure_16k_wav
from src.start_time_aligner import analyze_start_times,apply_start_time_adjustments
from src.missed_parts import find_missed_parts,fill_missed_parts
from src.timeline import new_segment
from src.ui.main_window import MainWindow
from src.ui.sync_dialog import StartTimeDialog,MissedPartsDialog
import src.ui.main_window as ui
APP=QApplication.instance() or QApplication([])

def make_wav(path,duration,bursts):
 rate=16000; n=int(rate*duration)
 with wave.open(str(path),'wb') as w:
  w.setnchannels(1);w.setsampwidth(2);w.setframerate(rate); chunks=[]
  for i in range(n):
   t=i/rate; active=any(a<=t<b for a,b in bursts); val=int(15000*math.sin(2*math.pi*440*t)) if active else 0; chunks.append(struct.pack('<h',val))
  w.writeframes(b''.join(chunks))
 return path

class Phase5ATests(unittest.TestCase):
 def test_synthetic_vad_alignment(self):
  with tempfile.TemporaryDirectory() as td:
   wav=make_wav(Path(td)/'tone.wav',2.3,[(.8,2.2)]); regions=detect_speech_regions(wav); self.assertTrue(regions); self.assertAlmostEqual(regions[0][0],800,delta=40)
   timeline=[new_segment(1,0,2300,'M','hello')]; adj=analyze_start_times(timeline,wav); self.assertEqual(len(adj),1);self.assertAlmostEqual(adj[0].new_start_ms,740,delta=50)
   apply_start_time_adjustments(timeline,adj);self.assertEqual(timeline[0]['start_ms'],adj[0].new_start_ms)
 def test_missed_detection_and_fill(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td); wav=make_wav(root/'audio.wav',5,[(.5,1.8),(3,4.5)])
   existing=[new_segment(1,500,1800,'M','first')]; gaps=find_missed_parts(existing,wav,min_gap_ms=800)
   self.assertEqual(len(gaps),1);self.assertAlmostEqual(gaps[0].start_ms,3000,delta=50);self.assertAlmostEqual(gaps[0].end_ms,4500,delta=50)
   video=root/'source.wav'; video.write_bytes(wav.read_bytes())
   def transcribe(path,speaker='M'):return [{'start_ms':200,'end_ms':900,'source_text':'recovered','speaker':speaker}]
   def translate(rows,series_profile=None):
    for row in rows:row['target_text']='បានស្តារឡើងវិញ'
   updated,count=fill_missed_parts(video,existing,gaps,root/'work',transcribe_fn=transcribe,translate_fn=translate)
   self.assertEqual(count,1);self.assertEqual([s['id'] for s in updated],[1,2]);self.assertEqual(updated[1]['start_ms'],3200);self.assertEqual(updated[1]['end_ms'],3900);self.assertEqual(updated[1]['target_text'],'បានស្តារឡើងវិញ');self.assertTrue((root/'work'/'gap_0001.wav').exists())
 def test_dialogs_and_undo(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td); oldroot,oldtimeline,oldautosave=ui.ROOT,ui.TIMELINE,ui.AUTOSAVE;ui.ROOT=root;ui.TIMELINE=root/'timeline.json';ui.AUTOSAVE=root/'autosave.json'
   wav=make_wav(root/'input.wav',2.3,[(.8,2.2)]);ui.save_timeline([new_segment(1,0,2300,'M','line')],ui.TIMELINE)
   try:
    win=MainWindow();win.video_path=str(wav)
    adjust=analyze_start_times(win.segments,wav);dialog=StartTimeDialog(win,win.segments,wav,adjustments=adjust);dialog.apply_selected();self.assertEqual(win.segments[0]['start_ms'],740);win.undo();self.assertEqual(win.segments[0]['start_ms'],0)
    missed=MissedPartsDialog(win,str(wav),win.segments,root/'work');missed.start.setValue(100);missed.end.setValue(700);self.assertTrue(missed.add_custom_gap());self.assertEqual(missed.gaps[-1].source,'manual')
    missed.close();win.close()
   finally:ui.ROOT=oldroot;ui.TIMELINE=oldtimeline;ui.AUTOSAVE=oldautosave
if __name__=='__main__':unittest.main(verbosity=2)
