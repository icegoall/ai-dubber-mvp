from __future__ import annotations
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src import audio_mixer
from src.audio_mixer import MixConfig
from src.preflight import check_ready_to_render
from src.project_store import save_project, load_project, save_preset, load_preset, delete_preset
from src.video_styler import make_ass, build_video_filters

FFMPEG=shutil.which('ffmpeg') or 'ffmpeg'
FFPROBE=shutil.which('ffprobe') or 'ffprobe'

def cmd(args):
    result=subprocess.run(args,capture_output=True,text=True)
    if result.returncode:
        raise AssertionError(f"command failed: {args}\n{result.stderr}")
    return result

class Phase3BackendTests(unittest.TestCase):
    def test_preflight_all_requested_conditions(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); missing_video=d/'absent.mp4'; wav=d/'long.wav'
            cmd([FFMPEG,'-y','-f','lavfi','-i','sine=frequency=440:duration=1','-ac','1',str(wav)])
            self.assertTrue(any(i['message']=='Video file is missing' for i in check_ready_to_render([],missing_video)))
            self.assertTrue(any('empty' in i['message'].lower() for i in check_ready_to_render([],d/'x.mp4')))
            rows=[{'id':1,'start_ms':0,'end_ms':400,'target_text':'line','tts_path':str(d/'missing.wav')},
                  {'id':2,'start_ms':300,'end_ms':900,'target_text':'line','tts_path':str(wav)}]
            issues=check_ready_to_render(rows,wav)
            self.assertTrue(any('TTS clip is missing' in i['message'] for i in issues))
            self.assertTrue(any('Overlaps' in i['message'] for i in issues))
            self.assertTrue(any(i['severity']=='warning' and 'speed' in i['message'] for i in issues))

    def test_ass_and_filter_graphs(self):
        with tempfile.TemporaryDirectory() as td:
            p=make_ass([{'id':1,'start_ms':0,'end_ms':1200,'target_text':'សួស្តី'}],Path(td)/'subs.ass')
            raw=Path(p).read_bytes(); self.assertTrue(raw.startswith(b'\xef\xbb\xbf'))
            self.assertIn('សួស្តី',raw.decode('utf-8-sig'))
            for mode in ('blur','pixelate','solid'):
                graph=build_video_filters(cover_box={'enabled':True,'x':.1,'y':.7,'w':.8,'h':.2},cover_mode=mode,subtitles_path=r'D:\subs.ass')
                self.assertIn('ass=',graph); self.assertIn(r'D\:/subs.ass',graph); self.assertIn('[vout]',graph)
                # blur uses gblur because boxblur rejects a radius of 24 on a small cropped
                # chroma plane; the cover patch must render for small videos too.
                self.assertIn({'blur':'gblur','pixelate':'neighbor','solid':'drawbox'}[mode],graph)
            self.assertIn('&H00FFFFFF','\n'.join(Path(p).read_text(encoding='utf-8-sig').splitlines()))

    def test_project_and_preset_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); project=d/'episode.dubproj.json'; payload={'video_path':'clip.mp4','timeline':[{'id':1}], 'separation_mode':'center_cancel','mix_config':{'bgm_volume':.8},'subtitle_style':{'font_size':32},'cover_box':{'enabled':True}}
            save_project(project,payload); self.assertEqual(load_project(project),payload)
            save_preset('series',payload,d); self.assertEqual(load_preset('series',d),payload); delete_preset('series',d)

    @unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'),'FFmpeg tools unavailable')
    def test_real_ffmpeg_e2e_render(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td); old=Path.cwd()
            try:
                # Keep mixer scratch artifacts isolated from the user's project.
                import os; os.chdir(d)
                video=d/'source.mp4'; original=d/'original.wav'; tts=d/'voice.wav'; tts2=d/'voice2.wav'; output=d/'dubbed.mp4'
                cmd([FFMPEG,'-y','-f','lavfi','-i','testsrc2=size=320x180:rate=24:duration=3','-f','lavfi','-i','sine=frequency=220:sample_rate=48000:duration=3','-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac','-shortest',str(video)])
                cmd([FFMPEG,'-y','-f','lavfi','-i','sine=frequency=880:sample_rate=48000:duration=0.45','-ac','1',str(tts)])
                cmd([FFMPEG,'-y','-f','lavfi','-i','sine=frequency=660:sample_rate=48000:duration=0.35','-ac','1',str(tts2)])
                audio_mixer.extract_original_audio(video,original)
                rows=[{'id':1,'start_ms':100,'end_ms':900,'target_text':'សួស្តី','tts_path':str(tts)},
                      {'id':2,'start_ms':1200,'end_ms':1700,'target_text':'','tts_path':'','keep_original':True},
                      {'id':3,'start_ms':2200,'end_ms':2900,'target_text':'អរគុណ','tts_path':str(tts2)}]
                # All requested integration branches: subtitles, blur, keep-original and gap restore.
                audio_mixer.mix(video,rows,output,original_wav=original,config=MixConfig(original_in_gaps=True,min_gap_sec=.3),burn_subs=True,cover_box={'enabled':True,'x':.1,'y':.72,'w':.8,'h':.2},cover_mode='blur',subtitle_style={'font_size':20})
                self.assertTrue(output.is_file() and output.stat().st_size>0)
                probe=json.loads(cmd([FFPROBE,'-v','error','-show_streams','-show_format','-of','json',str(output)]).stdout)
                streams={s['codec_type']:s['codec_name'] for s in probe['streams']}
                self.assertEqual(streams.get('video'),'h264'); self.assertEqual(streams.get('audio'),'aac')
                self.assertGreater(float(probe['format']['duration']),0)
            finally: os.chdir(old)

if __name__=='__main__': unittest.main(verbosity=2)

