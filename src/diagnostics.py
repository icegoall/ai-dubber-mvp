from __future__ import annotations
from .proc import text_kwargs
import ctypes,importlib.util,os,platform,shutil,subprocess,sys
from pathlib import Path
from .app_settings import AppSettings,resolve_ffmpeg_binaries

_GPU_CACHE = None

def _ram_gb():
 try:
  if os.name=='nt':
   class Status(ctypes.Structure):_fields_=[('dwLength',ctypes.c_ulong),('dwMemoryLoad',ctypes.c_ulong),('ullTotalPhys',ctypes.c_ulonglong),('ullAvailPhys',ctypes.c_ulonglong),('ullTotalPageFile',ctypes.c_ulonglong),('ullAvailPageFile',ctypes.c_ulonglong),('ullTotalVirtual',ctypes.c_ulonglong),('ullAvailVirtual',ctypes.c_ulonglong),('ullAvailExtendedVirtual',ctypes.c_ulonglong)]
   s=Status();s.dwLength=ctypes.sizeof(s);ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s));return round(s.ullTotalPhys/(1024**3),1)
  p=Path('/proc/meminfo')
  if p.exists():
   for line in p.read_text().splitlines():
    if line.startswith('MemTotal:'):return round(int(line.split()[1])*1024/(1024**3),1)
 except Exception:pass
 return None

def _gpu():
 global _GPU_CACHE
 if _GPU_CACHE is not None:return _GPU_CACHE
 # Query the driver utility directly. Diagnostics must not import torch or
 # initialize CUDA while the application is starting or settings are opened.
 try:
  r=subprocess.run(['nvidia-smi','--query-gpu=name,memory.total','--format=csv,noheader,nounits'],**text_kwargs(),timeout=3)
  if r.returncode==0 and r.stdout.strip():
   name,mem=r.stdout.strip().splitlines()[0].split(',',1);_GPU_CACHE=(name.strip(),round(float(mem.strip())/1024,1));return _GPU_CACHE
 except Exception:pass
 _GPU_CACHE=('No NVIDIA GPU detected',0.0);return _GPU_CACHE

def collect_diagnostics(settings=None):
 settings=settings or AppSettings.load();cores=os.cpu_count() or 1;ram=_ram_gb();gpu,vram=_gpu();ffmpeg,ffprobe=resolve_ffmpeg_binaries(settings)
 try:
  r=subprocess.run([ffmpeg,'-version'],**text_kwargs(),timeout=5);version=(r.stdout or r.stderr).splitlines()[0] if r.returncode==0 else 'Unavailable'
 except Exception as e:version=f'Unavailable ({e})'
 specs={
  'faster-whisper':('faster_whisper','pip install faster-whisper','Local speech transcription'),
  'demucs':('demucs','pip install demucs','Optional vocal/background separation'),
  'rapidocr':(('rapidocr','rapidocr_onnxruntime'),'pip install rapidocr-onnxruntime','Read burned-in subtitles'),
  'onnxruntime':('onnxruntime','pip install onnxruntime','ONNX CPU inference runtime'),
  'silero_vad_lite':('silero_vad_lite','pip install silero-vad-lite','Speech activity detection'),
  'voxcpm':('voxcpm','pip install voxcpm','Optional local voice cloning/design'),
 }
 engines=[]
 for name,(modules,hint,purpose) in specs.items():
  modules=(modules,) if isinstance(modules,str) else modules
  installed=any(importlib.util.find_spec(m) is not None for m in modules)
  engines.append({'name':name,'installed':installed,'install_hint':hint,'purpose':purpose})
 tier='High-Speed GPU' if gpu!='No NVIDIA GPU detected' and vram>=6 else ('Balanced' if (ram or 0)>=8 and cores>=4 else 'Safe / Low-Spec PC')
 rec={'separation_mode':'demucs_bgm' if tier=='High-Speed GPU' and any(e['name']=='demucs' and e['installed'] for e in engines) else 'center_cancel','whisper_model':'small' if tier=='High-Speed GPU' else ('base' if tier=='Balanced' else 'tiny'),'low_spec_mode':tier=='Safe / Low-Spec PC','advice':{'High-Speed GPU':'GPU acceleration is available; optional Demucs separation can be enabled.','Balanced':'Use CPU Whisper base and center-channel separation for steady performance.','Safe / Low-Spec PC':'Enable Low-Spec mode, use Whisper tiny, and keep separation on Center-Channel.'}[tier]}
 return {'os':platform.platform(),'architecture':platform.machine(),'python':platform.python_version(),'runtime_mode':'Frozen' if getattr(sys,'frozen',False) else 'Source','cpu_cores':cores,'ram_gb':ram,'gpu':gpu,'vram_gb':vram,'ffmpeg':ffmpeg,'ffprobe':ffprobe,'ffmpeg_exists':Path(ffmpeg).is_file() or shutil.which(ffmpeg) is not None,'ffprobe_exists':Path(ffprobe).is_file() or shutil.which(ffprobe) is not None,'ffmpeg_version':version,'engines':engines,'smart_tier':tier,'recommendation':rec}

def format_diagnostics_report(diag):
 lines=['AI Video Dubber Hardware & Dependency Diagnostics',f"OS: {diag.get('os')}",f"Architecture: {diag.get('architecture')}",f"Python: {diag.get('python')} ({diag.get('runtime_mode')})",f"CPU cores: {diag.get('cpu_cores')}",f"RAM: {diag.get('ram_gb')} GB",f"GPU: {diag.get('gpu')} ({diag.get('vram_gb')} GB VRAM)",f"FFmpeg: {diag.get('ffmpeg')} — {diag.get('ffmpeg_version')}",f"FFprobe: {diag.get('ffprobe')}",f"Recommended tier: {diag.get('smart_tier')}",diag.get('recommendation',{}).get('advice',''),'Optional engines:']
 lines.extend(f"- {e['name']}: {'Installed' if e['installed'] else 'Not installed'} — {e['purpose']} ({e['install_hint']})" for e in diag.get('engines',[]));return '\n'.join(lines)
