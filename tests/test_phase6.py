from __future__ import annotations
import asyncio,math,os,shutil,struct,subprocess,tempfile,unittest,wave
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
from PySide6.QtWidgets import QApplication
from src.voice_profiles import extract_voice_sample,save_voice_profile,list_voice_profiles,import_voice_samples
from src.voxcpm_engine import VoxCPMSynthesizer
from src.crowd_voice import CrowdConfig,generate_crowd_clip
import src.voxcpm_engine as vx
import src.tts_engine as tts
from src.ui.main_window import MainWindow
from src.ui.voice_sampler_dialog import VoiceSamplerDialog
from src.ui.crowd_dialog import CrowdDialog
import src.ui.main_window as ui
APP=QApplication.instance() or QApplication([])
FFMPEG=shutil.which('ffmpeg') or 'ffmpeg';FFPROBE=shutil.which('ffprobe') or 'ffprobe'
def run(cmd):
 r=subprocess.run(cmd,capture_output=True,text=True)
 if r.returncode:raise RuntimeError(r.stderr)
 return r
class Phase6Tests(unittest.TestCase):
 def test_sampler_and_profiles(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);src=root/'source.wav';run([FFMPEG,'-y','-f','lavfi','-i','aevalsrc=if(between(t\\,0.8\\,4.2)\\,0.5*sin(2*PI*440*t)\\,0):s=48000:d=5','-ac','1',str(src)])
   out=extract_voice_sample(src,0,5000,root/'voices'/'sample.wav',denoise=False,mono_center=True,trim_silence=True)
   probe=run([FFPROBE,'-v','error','-show_entries','stream=sample_rate,channels','-of','json',str(out)]).stdout
   import json;stream=json.loads(probe)['streams'][0];self.assertEqual(stream['sample_rate'],'24000');self.assertEqual(stream['channels'],1)
   self.assertLess(float(run([FFPROBE,'-v','error','-show_entries','format=duration','-of','csv=p=0',str(out)]).stdout),4.8)
   profile={'id':'lin_feng','name':'Lin Feng','gender':'M','engine':'voxcpm2','reference_wav':str(out)};save_voice_profile(profile,root/'voices');self.assertEqual(list_voice_profiles(root/'voices')[0]['id'],'lin_feng')
   female=root/'female_sample.wav';shutil.copy2(out,female);profiles=import_voice_samples([female],root/'voices');self.assertEqual(profiles[0]['gender'],'F')
 def test_voxcpm_hook_and_edge_fallback(self):
  with tempfile.TemporaryDirectory() as td:
   calls=[]
   def fake(text,path,profile):calls.append((text,profile));Path(path).write_bytes(b'test');return path
   engine=VoxCPMSynthesizer(synth_fn=fake);engine.synthesize('hello',Path(td)/'clone.wav',{'reference_wav':'ref.wav'});engine.synthesize('hello',Path(td)/'design.wav',{'style_prompt':'(calm voice)'})
   self.assertEqual(calls[0][0],'hello');self.assertTrue(calls[1][0].startswith('(calm voice)'))
   class FakeCommunicate:
    def __init__(self,text,voice,**kwargs):self.path=None
    async def save(self,path):Path(path).write_bytes(b'mp3');
   old_avail,old_comm=vx.voxcpm_available,tts.edge_tts.Communicate;vx.voxcpm_available=lambda:False;tts.edge_tts.Communicate=FakeCommunicate
   try:
    seg={'id':1,'target_text':'hi','speaker':'M','tts_path':str(Path(td)/'fallback.mp3')};self.assertTrue(tts.generate_single_segment(seg,tts_engine='voxcpm2'));self.assertTrue(Path(seg['tts_path']).exists())
   finally:vx.voxcpm_available=old_avail;tts.edge_tts.Communicate=old_comm
 def test_real_ffmpeg_crowd_dsp(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);bases=[]
   for i,freq in enumerate((440,550)):
    p=root/f'base{i}.wav';run([FFMPEG,'-y','-f','lavfi','-i',f'sine=frequency={freq}:sample_rate=48000:duration=0.5','-ac','1',str(p)]);bases.append(p)
   out=generate_crowd_clip('sample',root/'crowd.wav',CrowdConfig(voice_count=6,spread=.8,tightness=.4,depth=.6),base_takes=bases)
   probe=run([FFPROBE,'-v','error','-show_entries','stream=codec_type,channels,sample_rate:format=duration','-of','json',str(out)]).stdout
   import json;info=json.loads(probe);self.assertTrue(out.exists());self.assertEqual(info['streams'][0]['channels'],2);self.assertGreater(float(info['format']['duration']),0)
 def test_gui_voice_and_crowd_undo(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);old=(ui.ROOT,ui.TIMELINE,ui.AUTOSAVE);ui.ROOT=root;ui.TIMELINE=root/'timeline.json';ui.AUTOSAVE=root/'autosave.json';
   try:
    ui.save_timeline([{'id':1,'start_ms':0,'end_ms':1000,'speaker':'M','source_text':'hello','target_text':'សួស្តី','tts_path':'temp/seg_0001.mp3'}],ui.TIMELINE)
    win=MainWindow();dlg=VoiceSamplerDialog(win,voices_dir=root/'voices');dlg.profile_name.setText('Sample Voice');data=dlg.save_profile();self.assertTrue(data);dlg.close();win.refresh_voice_profiles()
    crowd=CrowdDialog(win,0,win.segments[0]);cfg=crowd.apply_config(False);self.assertEqual(win.segments[0]['crowd_config']['voice_count'],cfg.voice_count);self.assertTrue(ui.load_timeline(ui.TIMELINE)[0].get('crowd_config'));win.undo();self.assertNotIn('crowd_config',win.segments[0]);crowd.close();win.close()
   finally:ui.ROOT,ui.TIMELINE,ui.AUTOSAVE=old
if __name__=='__main__':unittest.main(verbosity=2)
