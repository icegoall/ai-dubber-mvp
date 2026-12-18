"""Khmer TTS dispatch with optional profile/VoxCPM/crowd routes."""
from __future__ import annotations
import asyncio
import base64
import uuid
from pathlib import Path
from typing import Any
import edge_tts
import httpx
from edge_tts.exceptions import NoAudioReceived
VOICE_MAP={'M':'km-KH-PisethNeural','F':'km-KH-SreymomNeural'};DEFAULT_VOICE=VOICE_MAP['M'];MAX_ATTEMPTS=5;MAX_EDGE_CLOSE_ATTEMPTS=3
GEMINI_TTS_MODEL='gemini-3.8-flash-tts'
GEMINI_TTS_VOICES={'M':'Gacrux','F':'Kore'}
GEMINI_TTS_STYLE='Native Cambodian Khmer adult male voice, warm and grounded, medium-low pitch, relaxed conversational pace, clear Phnom Penh Khmer pronunciation. Speak naturally, not like a foreign-language narrator.'

def voice_for(speaker):return VOICE_MAP.get((speaker or 'M').upper(),DEFAULT_VOICE)

async def _generate_gemini_tts(text,voice,style,destination):
 from .app_settings import load_settings
 settings=load_settings()
 if not settings.gemini_api_key:raise RuntimeError('Gemini API key is not set for Gemini TTS.')
 url=f"{settings.gateway_url.rstrip('/')}/interactions"
 body={'model':GEMINI_TTS_MODEL,'input':[{'type':'user_input','content':[{'type':'text','text':text,'annotations':[{'type':'speech_metadata','style':style}]}]}],
       'response_format':{'type':'audio','mime_type':'audio/wav'},'generation_config':{'speech_config':[{'voice':voice}]}}
 async with httpx.AsyncClient(timeout=120.0) as client:
  for attempt in range(1,5):
   try:
    response=await client.post(url,headers={'x-goog-api-key':settings.gemini_api_key,'Content-Type':'application/json'},json=body)
    if response.status_code==200:break
    if response.status_code==429 and 'requests per day' in response.text.lower():
     raise RuntimeError(f'Gemini TTS daily quota reached; use Edge-TTS or retry after the quota resets: {response.text.replace(settings.gemini_api_key, "[redacted]")[:300]}')
    if response.status_code not in (429,500,502,503,504) or attempt==4:
     raise RuntimeError(f'Gemini TTS API HTTP {response.status_code}: {response.text.replace(settings.gemini_api_key, "[redacted]")[:300]}')
    wait=response.headers.get('Retry-After')
    try:delay=min(60.0,max(1.0,float(wait))) if wait else min(30.0,2.0**attempt)
    except ValueError:delay=min(30.0,2.0**attempt)
    print(f'[tts] Gemini TTS rate limit/transient error; retrying in {delay:g}s ({attempt+1}/4)')
    await asyncio.sleep(delay)
   except httpx.RequestError as exc:
    if attempt==4:raise RuntimeError(f'Gemini TTS network request failed: {type(exc).__name__}') from None
    delay=min(30.0,2.0**attempt);print(f'[tts] Gemini TTS network error; retrying in {delay:g}s ({attempt+1}/4)');await asyncio.sleep(delay)
 payload=response.json();encoded=(payload.get('output_audio') or {}).get('data')
 if not encoded:
  for step in payload.get('steps',[]):
   for block in step.get('content',[]):
    if block.get('type')=='audio' and block.get('data'):encoded=block['data']
 if not encoded:raise RuntimeError('Gemini TTS returned no audio data.')
 raw=base64.b64decode(encoded)
 if not raw.startswith(b'RIFF'):raise RuntimeError('Gemini TTS returned audio that is not a WAV file.')
 destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True);destination.write_bytes(raw)

def _profile_for(segment,voice_overrides,voice_profile_id=None):
 from .voice_profiles import list_voice_profiles
 profiles={p['id']:p for p in list_voice_profiles()}
 speaker=segment.get('speaker','M')
 profile_id=segment.get('voice_profile') or (speaker if speaker in profiles else None) or voice_profile_id
 override=(voice_overrides or {}).get(speaker,{}) or (voice_overrides or {}).get(str(speaker).upper(),{})
 if isinstance(override,str):profile_id=profile_id or override
 elif isinstance(override,dict):profile_id=profile_id or override.get('voice_profile')
 return profiles.get(profile_id),override
async def _synthesize_one(segment,semaphore,voice_overrides=None,tts_engine='edge-tts',voice_profile_id=None):
 if segment.get('keep_original'):return False
 from .translator import is_standalone_interjection, is_numeric_noise
 source=segment.get('source_text') or ''
 if is_standalone_interjection(source) or is_numeric_noise(source):
  segment.update(keep_original=True,target_text='')
  return False
 text=(segment.get('target_text') or '').strip()
 if not text:return False
 profile,override=_profile_for(segment,voice_overrides,voice_profile_id)
 out_path=Path(segment['tts_path']);out_path.parent.mkdir(parents=True,exist_ok=True)
 if segment.get('crowd_config'):
  from .crowd_voice import CrowdConfig,generate_crowd_clip
  destination=out_path.with_suffix('.wav');config=CrowdConfig(**segment['crowd_config'])
  generate_crowd_clip(text,destination,config);segment['tts_path']=str(destination);return True
 selected=segment.get('tts_engine') or (profile or {}).get('engine') or tts_engine
 if selected in ('gemini-tts',GEMINI_TTS_MODEL):
  destination=out_path.with_suffix('.wav')
  part=destination.with_name(f'{destination.stem}.{uuid.uuid4().hex}.part')
  voice=(override.get('gemini_voice') if isinstance(override,dict) else None) or (profile or {}).get('gemini_voice') or GEMINI_TTS_VOICES.get((segment.get('speaker') or 'M').upper(),'Gacrux')
  style=(override.get('gemini_style') if isinstance(override,dict) else None) or (profile or {}).get('gemini_style') or (profile or {}).get('style_prompt') or GEMINI_TTS_STYLE
  try:
   async with semaphore:
    await _generate_gemini_tts(text,voice,style,part)
   part.replace(destination)
  except Exception:
   part.unlink(missing_ok=True);raise
  segment['tts_path']=str(destination);return True
 if selected=='voxcpm2':
  from .voxcpm_engine import VoxCPMSynthesizer,voxcpm_available
  if voxcpm_available():
   destination=out_path.with_suffix('.wav');VoxCPMSynthesizer.instance().synthesize(text,destination,profile);segment['tts_path']=str(destination);return True
  print('[tts] WARNING: VoxCPM2 unavailable; falling back to edge-tts')
 edge_profile=profile if profile and profile.get('engine')=='edge-tts' else {}
 voice=override.get('voice') if isinstance(override,dict) else None
 voice=voice or edge_profile.get('edge_voice') or voice_for(segment.get('speaker','M'))
 pitch=(override.get('pitch') if isinstance(override,dict) else None) or edge_profile.get('edge_pitch','-2Hz')
 rate=(override.get('rate') if isinstance(override,dict) else None) or edge_profile.get('edge_rate','-5%')
 # Each attempt writes to a unique staging file. This prevents a retried batch and a
 # row-level regeneration from racing on the old shared ``seg_XXXX.part`` name.
 part=out_path.with_name(f'{out_path.stem}.{uuid.uuid4().hex}.part')
 async with semaphore:
  for attempt in range(1,MAX_ATTEMPTS+1):
   try:
    await edge_tts.Communicate(text,voice,pitch=pitch,rate=rate).save(str(part));break
   except Exception as exc:
    part.unlink(missing_ok=True)
    # Edge TTS uses NoAudioReceived for both truly unsupported text and transient
    # websocket closes. A close code 1006 is explicitly reported as a temporary
    # service/rate-limit condition, so retry that case while keeping empty audio
    # for unsupported text non-retryable.
    transient_close = isinstance(exc, NoAudioReceived) and "close code 1006" in str(exc).lower()
    if isinstance(exc, NoAudioReceived):
     if not transient_close or attempt >= MAX_EDGE_CLOSE_ATTEMPTS:raise
    elif attempt==MAX_ATTEMPTS:raise
    delay=min(12.0,1.5*(2**(attempt-1)))
    print(f"[tts] Temporary Edge-TTS error for row {segment.get('id')}; retrying in {delay:g}s ({attempt+1}/{MAX_ATTEMPTS}): {exc}")
    await asyncio.sleep(delay)
 if not part.exists() or part.stat().st_size==0:part.unlink(missing_ok=True);raise RuntimeError(f"edge-tts produced no audio for segment {segment['id']}")
 try:
  part.replace(out_path)
 except PermissionError:
  # Windows may keep a clip locked briefly while QMediaPlayer releases it. Publish
  # the regenerated clip under a fresh filename instead of failing the whole job.
  replacement=out_path.with_name(f'{out_path.stem}_{uuid.uuid4().hex[:8]}{out_path.suffix}')
  part.replace(replacement);segment['tts_path']=str(replacement)
  print(f"[tts] Existing clip was locked; saved regenerated row {segment.get('id')} as {replacement.name}")
 return True
async def _run(segments,concurrency,voice_overrides=None,tts_engine='edge-tts',voice_profile_id=None,strict=False):
 semaphore=asyncio.Semaphore(max(1,concurrency))
 results=await asyncio.gather(*(_synthesize_one(s,semaphore,voice_overrides,tts_engine,voice_profile_id) for s in segments),return_exceptions=True)
 failed=[(s,r) for s,r in zip(segments,results) if isinstance(r,BaseException)]
 for s,r in failed:
  if isinstance(r,asyncio.CancelledError):raise r
  s['tts_error']=f'{type(r).__name__}: {r}'
 for s,r in zip(segments,results):
  if not isinstance(r,BaseException):s.pop('tts_error',None)
 if failed:
  ids=[s.get('id') for s,_ in failed]
  print(f'[tts] WARNING: {len(failed)} row(s) could not be spoken and need review: {ids}')
  print(f'[tts] First error: {failed[0][1]}')
  if strict:
   preview=', '.join(str(s.get('id')) for s,_ in failed[:20])
   suffix='…' if len(failed)>20 else ''
   raise RuntimeError(f'Khmer speech was not generated for {len(failed)} row(s) (IDs: {preview}{suffix}). The render was stopped so it cannot silently keep the original audio for those lines.') from failed[0][1]
  if len(failed)==len(segments):raise RuntimeError(f'Speech synthesis failed for every row. {failed[0][1]}') from failed[0][1]
 return [s.get('id') for s,_ in failed]
def synthesize(segments,concurrency=2,voice_overrides=None,tts_engine='edge-tts',voice_profile_id=None,strict=False):return asyncio.run(_run(segments,concurrency,voice_overrides,tts_engine,voice_profile_id,strict))
def generate_tts(segments,concurrency=2,voice_overrides=None,tts_engine='edge-tts',voice_profile_id=None,strict=False):return synthesize(segments,concurrency,voice_overrides,tts_engine,voice_profile_id,strict)
def generate_single_segment(segment,voice_overrides=None,tts_engine='edge-tts',voice_profile_id=None):return asyncio.run(_synthesize_one(segment,asyncio.Semaphore(1),voice_overrides,tts_engine,voice_profile_id))
def synthesize_missing(segments,concurrency=2,voice_overrides=None,tts_engine='edge-tts',voice_profile_id=None,strict=False):
 pending=[s for s in segments if not s.get('keep_original') and (s.get('target_text') or '').strip() and (not s.get('tts_path') or not Path(s['tts_path']).exists())]
 if not pending:return 0
 print(f'[tts] Generating {len(pending)} Khmer speech clip(s)');asyncio.run(_run(pending,concurrency,voice_overrides,tts_engine,voice_profile_id,strict));return len(pending)
