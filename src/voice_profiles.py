from __future__ import annotations
from .proc import text_kwargs
import json,re,shutil,subprocess,unicodedata
from pathlib import Path
from .app_settings import resolve_ffmpeg_binaries
from .atomic_io import atomic_write_json

VOICE_DIR=Path('voices')
def _slug(text):
 # Keep letters, digits and combining marks of any script so Khmer names survive (marks carry vowels and signs).
 kept=''.join(ch if (ch.isalnum() or unicodedata.category(ch)[0]=='M') else '_' for ch in unicodedata.normalize('NFC',str(text)).lower())
 slug=re.sub(r'_+','_',kept).strip('_')
 if not slug:raise ValueError('Voice profile needs an id or name')
 return slug
def detect_gender(name):
 """'F' or 'M' from a file or profile name (female/male, ស្រី/ប្រុស); defaults to 'M'."""
 low=str(name).lower()
 if 'female' in low or 'ស្រី' in low:return 'F'
 if 'ប្រុស' in low or re.search(r'(?<![a-z])male(?![a-z])',low):return 'M'
 return 'M'
def list_voice_profiles(voices_dir=VOICE_DIR):
 root=Path(voices_dir);out=[]
 if root.exists():
  for p in sorted(root.glob('*.voice.json')):
   try:out.append(json.loads(p.read_text(encoding='utf-8')))
   except (OSError,json.JSONDecodeError):continue
 return out
def save_voice_profile(profile,voices_dir=VOICE_DIR):
 data=dict(profile);data.setdefault('id',_slug(data.get('name','voice')));root=Path(voices_dir);root.mkdir(parents=True,exist_ok=True)
 if data.get('reference_wav') and not Path(data['reference_wav']).is_absolute():
  path=Path(data['reference_wav'])
  if path.exists() and path.parent.resolve()!=root.resolve():data['reference_wav']=str(path.resolve())
 path=root/f"{_slug(data['id'])}.voice.json";atomic_write_json(path,data);return path
def delete_voice_profile(profile_id,voices_dir=VOICE_DIR):
 root=Path(voices_dir);meta=root/f'{_slug(profile_id)}.voice.json';data=json.loads(meta.read_text(encoding='utf-8'));meta.unlink()
 ref=Path(data.get('reference_wav',''))
 if ref.name==f'{_slug(profile_id)}.wav' and ref.exists():ref.unlink()
def extract_voice_sample(source_path,start_ms,end_ms,out_wav_path,denoise=True,mono_center=True,trim_silence=True):
 out=Path(out_wav_path);out.parent.mkdir(parents=True,exist_ok=True)
 start=max(0,int(start_ms));end=max(start+1000,int(end_ms));duration=min(15.0,max(1.0,(end-start)/1000));source=Path(source_path)
 vocals=Path('temp/vocals.wav')
 if vocals.exists():source=vocals
 filters=[]
 if mono_center:
  probe=subprocess.run([resolve_ffmpeg_binaries()[1],'-v','error','-select_streams','a:0','-show_entries','stream=channels','-of','csv=p=0',str(source)],**text_kwargs())
  try:channels=int(probe.stdout.strip().splitlines()[0])
  except (ValueError,IndexError):channels=1
  if channels>1:filters.append('pan=mono|c0=0.5*c0+0.5*c1')
 if denoise:filters.extend(['highpass=f=85','lowpass=f=12000','afftdn=nf=-25'])
 if trim_silence:filters.extend(['silenceremove=start_periods=1:start_threshold=-40dB:stop_periods=-1:stop_threshold=-40dB','loudnorm=I=-18:TP=-2:LRA=11'])
 cmd=[resolve_ffmpeg_binaries()[0],'-y','-ss',f'{start/1000:.3f}','-i',str(source),'-t',f'{duration:.3f}']
 if filters:cmd+=['-af',','.join(filters)]
 cmd+=['-ac','1' if mono_center else '2','-ar','24000','-c:a','pcm_s16le',str(out)]
 result=subprocess.run(cmd,**text_kwargs())
 if result.returncode:raise RuntimeError(f'Voice sample extraction failed: {result.stderr.strip()}')
 return out
def import_voice_samples(file_paths,voices_dir=VOICE_DIR):
 root=Path(voices_dir);root.mkdir(parents=True,exist_ok=True);created=[]
 for file in file_paths:
  source=Path(file);slug=_slug(source.stem);dest=root/f'{slug}.wav'
  if source.resolve()!=dest.resolve():
   result=subprocess.run([resolve_ffmpeg_binaries()[0],'-y','-i',str(source),'-vn','-ac','1','-ar','24000','-c:a','pcm_s16le',str(dest)],**text_kwargs())
   if result.returncode:raise RuntimeError(f'Could not import {source}: {result.stderr.strip()}')
  gender=detect_gender(source.name)
  profile={'id':slug,'name':source.stem,'gender':gender,'engine':'edge-tts','reference_wav':str(dest),'prompt_text':'','style_prompt':'','edge_voice':'km-KH-SreymomNeural' if gender=='F' else 'km-KH-PisethNeural','edge_pitch':'+0Hz','edge_rate':'+0%'}
  save_voice_profile(profile,root);created.append(profile)
 return created
