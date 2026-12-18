from __future__ import annotations
from .proc import text_kwargs
from dataclasses import dataclass
from pathlib import Path
import inspect,subprocess,shutil
from .vad_utils import detect_speech_regions
from .timeline import new_segment
from .app_settings import resolve_ffmpeg_binaries
@dataclass
class MissedPart:
 start_ms:int
 end_ms:int
 duration_ms:int
 source:str='auto'

def find_missed_parts(timeline,wav_path,min_gap_ms=800,merge_within_ms=400):
 uncovered=[]
 for start,end in detect_speech_regions(wav_path):
  pieces=[(start,end)]
  for seg in sorted(timeline,key=lambda s:int(s['start_ms'])):
   left=max(0,int(seg['start_ms'])-150); right=int(seg['end_ms'])+150; next_p=[]
   for a,b in pieces:
    if right<=a or left>=b:next_p.append((a,b));continue
    if a<left:next_p.append((a,left))
    if right<b:next_p.append((right,b))
   pieces=next_p
  uncovered.extend((a,b) for a,b in pieces if b-a>=min_gap_ms)
 uncovered.sort(); merged=[]
 for a,b in uncovered:
  if merged and a-merged[-1][1]<=merge_within_ms:merged[-1]=(merged[-1][0],b)
  else:merged.append((a,b))
 return [MissedPart(a,b,b-a) for a,b in merged if b-a>=min_gap_ms]

def fill_missed_parts(video_path,timeline,gaps,work_dir,series_profile=None,transcribe_fn=None,translate_fn=None,default_speaker='M'):
 root=Path(work_dir); root.mkdir(parents=True,exist_ok=True)
 if transcribe_fn is None:
  from .transcriber import transcribe_whisper
  transcribe_fn=transcribe_whisper
 new=[]
 for idx,gap in enumerate(gaps,1):
  a=int(gap.start_ms if hasattr(gap,'start_ms') else gap['start_ms']); b=int(gap.end_ms if hasattr(gap,'end_ms') else gap['end_ms']); clip=root/f'gap_{idx:04d}.wav'
  result=subprocess.run([resolve_ffmpeg_binaries()[0],'-y','-ss',f'{a/1000:.3f}','-i',str(video_path),'-t',f'{(b-a)/1000:.3f}','-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',str(clip)],**text_kwargs())
  if result.returncode:raise RuntimeError(f'Could not slice missed gap: {result.stderr.strip()}')
  try:segments=transcribe_fn(clip,speaker=default_speaker)
  except TypeError:segments=transcribe_fn(clip)
  for raw in segments or []:
   text=str(raw.get('source_text',raw.get('text',''))).strip()
   if not text:continue
   start=int(raw.get('start_ms',round(float(raw.get('start',0))*1000)))+a
   end=int(raw.get('end_ms',round(float(raw.get('end',0))*1000)))+a
   if end<=start:continue
   seg=dict(raw); seg.update({'start_ms':start,'end_ms':end,'speaker':raw.get('speaker',default_speaker),'source_text':text,'target_text':'','tts_path':''})
   new.append(seg)
 if new:
  if translate_fn is None:
   from .translator import translate_segments
   translate_fn=translate_segments
  try:params=inspect.signature(translate_fn).parameters
  except (TypeError,ValueError):params={}
  if 'series_profile' in params:translate_fn(new,series_profile=series_profile)
  else:translate_fn(new)
 combined=sorted(list(timeline)+new,key=lambda s:int(s['start_ms']))
 for i,seg in enumerate(combined,1):
  seg['id']=i
  if not seg.get('tts_path'):seg['tts_path']=f'temp/seg_{i:04d}.mp3'
 return combined,len(new)
