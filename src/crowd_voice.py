from __future__ import annotations
from .proc import text_kwargs
import asyncio,random,shutil,subprocess,tempfile
from dataclasses import dataclass
from pathlib import Path
import edge_tts
from .app_settings import resolve_ffmpeg_binaries

@dataclass(frozen=True)
class CrowdConfig:
 voice_count:int=5
 spread:float=.7
 tightness:float=.5
 depth:float=.5
 seed:int=42
 def __post_init__(self):
  if not 2<=self.voice_count<=16:raise ValueError('voice_count must be 2–16')
  for name,val in [('spread',self.spread),('tightness',self.tightness),('depth',self.depth)]:
   if not 0<=val<=1:raise ValueError(f'{name} must be 0–1')

async def _edge_take(text,path,voice,rate,pitch):
 await edge_tts.Communicate(text,voice,rate=rate,pitch=pitch).save(str(path))
def _default_base_takes(text,root):
 takes=[]
 for i,(voice,rate,pitch) in enumerate((('km-KH-PisethNeural','-5%','-2Hz'),('km-KH-SreymomNeural','+3%','+2Hz'))):
  path=root/f'base_{i+1}.mp3';asyncio.run(_edge_take(text,path,voice,rate,pitch));takes.append(path)
 return takes
def generate_crowd_clip(text,out_wav_path,config=CrowdConfig(),base_takes=None,base_synth_fn=None):
 cfg=config if isinstance(config,CrowdConfig) else CrowdConfig(**config)
 out=Path(out_wav_path);out.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(prefix='crowd_') as temp:
  root=Path(temp)
  if base_takes is None:
   if base_synth_fn:
    takes=[]
    for i in range(2):
     p=root/f'base_{i}.wav';base_synth_fn(text,p,{'speaker':'M' if i==0 else 'F'});takes.append(p)
   else:takes=_default_base_takes(text,root)
  else:takes=[Path(p) for p in base_takes]
  if not 2<=len(takes)<=4:raise ValueError('Provide 2–4 base voice takes')
  rng=random.Random(cfg.seed);inputs=[resolve_ffmpeg_binaries()[0],'-y']
  for p in takes:inputs += ['-i',str(p)]
  pieces=[];labels=[];rate=48000
  for i in range(cfg.voice_count):
   src=i%len(takes);pitch=rng.uniform(-.018,.018);delay=rng.uniform(0,380)*(1-cfg.tightness)+rng.uniform(0,50)*cfg.tightness
   pan=max(-1,min(1,((i/(cfg.voice_count-1))*2-1)*cfg.spread));gain=max(.12,1-cfg.depth*.55*i/max(1,cfg.voice_count-1));cutoff=max(3500,12000-cfg.depth*7000*i/max(1,cfg.voice_count-1))
   left=max(0,min(1,(1-pan)/2));right=1-left
   shifted=int(rate*(1+pitch))
   chain=f'[{src}:a]aresample={rate},asetrate={shifted},aresample={rate},adelay={int(delay)}|{int(delay)},pan=stereo|c0={left:.4f}*c0|c1={right:.4f}*c0,lowpass=f={cutoff:.1f},volume={gain:.4f}[v{i}]'
   pieces.append(chain);labels.append(f'[v{i}]')
  pieces.append(''.join(labels)+f'amix=inputs={cfg.voice_count}:duration=longest:normalize=0,alimiter=limit=0.92[out]')
  graph=';'.join(pieces);cmd=inputs+['-filter_complex',graph,'-map','[out]','-ar',str(rate),'-ac','2','-c:a','pcm_s16le',str(out)]
  result=subprocess.run(cmd,**text_kwargs())
  if result.returncode:raise RuntimeError(f'Crowd synthesis FFmpeg failed: {result.stderr.strip()}')
 return out
