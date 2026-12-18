from __future__ import annotations
import gc,importlib.util,sys
from pathlib import Path

def voxcpm_available():return importlib.util.find_spec('voxcpm') is not None
def soundfile_available():return importlib.util.find_spec('soundfile') is not None
def voxcpm_status():return 'VoxCPM2 Ready' if voxcpm_available() else 'Not installed — pip install voxcpm'

class VoxCPMSynthesizer:
 _instance=None
 def __init__(self,synth_fn=None):self.synth_fn=synth_fn;self.model=None
 @classmethod
 def instance(cls):
  if cls._instance is None:cls._instance=cls()
  return cls._instance
 def _load(self):
  if self.model is None:
   if not voxcpm_available():raise RuntimeError(voxcpm_status())
   from voxcpm import VoxCPM
   self.model=VoxCPM.from_pretrained('openbmb/VoxCPM2')
  return self.model
 def synthesize(self,text,out_path,profile=None):
  profile=profile or {};path=Path(out_path);path.parent.mkdir(parents=True,exist_ok=True)
  ref=profile.get('reference_wav');style=(profile.get('style_prompt') or '').strip();styled=f"{style} {text}".strip() if not ref and style else text
  if self.synth_fn:return self.synth_fn(styled,str(path),profile)
  if not soundfile_available():raise RuntimeError('soundfile is required for VoxCPM output; install soundfile')
  model=self._load()
  kwargs={'text':styled,'cfg_value':2.0,'inference_timesteps':10}
  if ref:
   kwargs['reference_wav_path']=ref
   if profile.get('prompt_text'):
    kwargs['prompt_wav_path']=ref;kwargs['prompt_text']=profile['prompt_text']
  audio=model.generate(**kwargs)
  if isinstance(audio,tuple):audio=audio[0]
  if hasattr(audio,'cpu'):audio=audio.cpu().numpy()
  try:
   import soundfile as sf
   rate=getattr(getattr(model,'tts_model',None),'sample_rate',48000);sf.write(str(path),audio,rate)
  except ImportError as exc:raise RuntimeError('soundfile is required to write VoxCPM output; install soundfile') from exc
  return path
 def unload_model(self):
  if self.model is not None:del self.model;self.model=None
  gc.collect()
  # unload_model() also runs inside PipelineWorker, i.e. off the GUI thread. `import torch` there
  # loads a very large DLL set on a non-main thread, which aborted the interpreter intermittently
  # inside torch/_load_dll_libraries during the test suite ("Fatal Python error: Aborted").
  # There is no cache to clear unless torch is already loaded, and if it is, no import is needed.
  torch=sys.modules.get('torch')
  if torch is None:return
  try:
   if torch.cuda.is_available():torch.cuda.empty_cache()
  except Exception:pass

def unload_model():VoxCPMSynthesizer.instance().unload_model()
