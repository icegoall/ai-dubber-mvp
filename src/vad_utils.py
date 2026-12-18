from __future__ import annotations
from .proc import text_kwargs
import importlib.util, math, shutil, subprocess, wave
from array import array
from pathlib import Path
from .app_settings import resolve_ffmpeg_binaries

FFMPEG=resolve_ffmpeg_binaries()[0]
def vad_backend_name():return 'silero-vad-lite' if importlib.util.find_spec('silero_vad_lite') else 'builtin-energy-vad'
def ensure_16k_wav(video_or_audio_path,out_wav_path):
    source=Path(video_or_audio_path); dest=Path(out_wav_path); dest.parent.mkdir(parents=True,exist_ok=True)
    try:
        with wave.open(str(source),'rb') as f:
            if f.getframerate()==16000 and f.getnchannels()==1 and f.getsampwidth()==2 and f.getcomptype()=='NONE':
                if source.resolve()!=dest.resolve():dest.write_bytes(source.read_bytes())
                return dest
    except (wave.Error,EOFError):pass
    result=subprocess.run([FFMPEG,'-y','-i',str(source),'-vn','-ac','1','-ar','16000','-c:a','pcm_s16le',str(dest)],**text_kwargs())
    if result.returncode:raise RuntimeError(f'Could not convert audio to 16 kHz WAV: {result.stderr.strip()}')
    return dest

def _energy_regions(path,frame_ms,min_speech_ms,min_silence_ms,threshold_db):
    with wave.open(str(path),'rb') as f:
        if f.getnchannels()!=1 or f.getsampwidth()!=2 or f.getframerate()!=16000:raise ValueError('VAD requires 16 kHz mono 16-bit PCM WAV')
        total=f.getnframes(); samples=array('h',f.readframes(total))
    if not samples:return []
    if __import__('sys').byteorder!='little':samples.byteswap()
    size=16000*frame_ms//1000; energies=[]
    for i in range(0,len(samples),size):
        block=samples[i:i+size]
        if not block:continue
        rms=math.sqrt(sum(int(x)*int(x) for x in block)/len(block))/32768
        energies.append(20*math.log10(max(rms,1e-8)))
    # Adaptive floor helps quiet recordings while retaining the caller's dBFS ceiling.
    ordered=sorted(energies); floor=ordered[max(0,int(len(ordered)*.2)-1)]
    gate=max(float(threshold_db),floor+10)
    active=[e>=gate for e in energies]
    # Fill short holes (hangover) to avoid fragmenting continuous speech.
    max_hole=max(1,min_silence_ms//frame_ms)
    i=0
    while i<len(active):
        if active[i]:i+=1;continue
        j=i
        while j<len(active) and not active[j]:j+=1
        if i>0 and j<len(active) and j-i<=max_hole:active[i:j]=[True]*(j-i)
        i=j
    regions=[]; i=0
    while i<len(active):
        if not active[i]:i+=1;continue
        j=i
        while j<len(active) and active[j]:j+=1
        start=i*frame_ms; end=min(len(samples)*1000//16000,j*frame_ms)
        if end-start>=min_speech_ms:regions.append((start,end))
        i=j
    return regions

def detect_speech_regions(wav_path,min_speech_ms=300,min_silence_ms=350,energy_threshold_db=-32.0):
    path=Path(wav_path)
    if importlib.util.find_spec('silero_vad_lite'):
        try:
            import silero_vad_lite as silero
            detect=getattr(silero,'detect_speech_regions',None)
            if detect:return sorted((int(a),int(b)) for a,b in detect(str(path),min_speech_ms=min_speech_ms,min_silence_ms=min_silence_ms))
        except Exception:pass
    return _energy_regions(path,20,min_speech_ms,min_silence_ms,energy_threshold_db)
