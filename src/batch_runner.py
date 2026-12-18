from __future__ import annotations
import re, shutil, threading
from pathlib import Path
from typing import Callable

VIDEO_EXTENSIONS={'.mp4','.mkv','.mov'}
def natural_key(path):
    return [int(piece) if piece.isdigit() else piece.lower() for piece in re.split(r'(\d+)',Path(path).stem)]
def scan_episodes(folder):
    root=Path(folder)
    videos=sorted((p for p in root.iterdir() if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS),key=natural_key)
    return [{'video':p,'srt':next((s for s in root.glob(p.stem+'.srt') if s.is_file()),None),'stem':p.stem} for p in videos]

def _load_optional(value,kind):
    if not value:return None
    if isinstance(value,dict):return value
    if kind=='series':
        from .series_profile import load_series
        return load_series(value)
    from .project_store import load_preset
    return load_preset(value)

def _default_episode(ep,output_path,workspace,preset,series,cancel_event=None,align_start_times=False,fill_missed_parts=False,use_read_screen=False,ocr_fps=2.0,ocr_roi=None,auto_cover_from_ocr=False,tts_engine='edge-tts',voice_profile_id=None):
    from .timeline import save_timeline
    from .transcriber import build_timeline, with_speech_context
    from .translator import translate_segments
    from .tts_engine import synthesize
    from .audio_mixer import MixConfig,extract_original_audio,mix
    from .voxcpm_engine import unload_model
    timeline=workspace/'timeline.json'; wav=workspace/'source_16k.wav'
    detected_roi=None
    unload_model()
    if not ep['srt'] and use_read_screen:
        from .screen_reader import read_screen_subtitles,DEFAULT_ROI
        result=read_screen_subtitles(ep['video'],workspace/'ocr',fps=ocr_fps,roi=ocr_roi or DEFAULT_ROI,default_speaker='M')
        segments=result['segments'];detected_roi=result['detected_roi']
        segments=with_speech_context(ep['video'],segments,wav)
    else:
        segments=build_timeline(ep['video'],srt_path=ep['srt'],timeline_path=timeline,work_dir=workspace)
    from .translator import group_dialogue_segments
    segments=group_dialogue_segments(segments)
    if align_start_times or fill_missed_parts:
        from .vad_utils import ensure_16k_wav
        ensure_16k_wav(ep['video'],wav)
    if cancel_event and cancel_event.is_set():raise InterruptedError('Batch cancelled after transcription')
    for seg in segments:seg['tts_path']=str(workspace/f"seg_{int(seg['id']):04d}.mp3")
    save_timeline(segments,timeline)
    # Per-episode checkpoint: a retry resumes instead of re-translating finished batches.
    # An older translate_segments without the keyword still works.
    from .ui.workers import call_with_optional_kwargs
    call_with_optional_kwargs(translate_segments,segments,series_profile=series,
        optional={'checkpoint_path':str(workspace/'translation_checkpoint.json')})
    save_timeline(segments,timeline)
    if fill_missed_parts:
        from .missed_parts import find_missed_parts,fill_missed_parts as fill_gaps
        gaps=find_missed_parts(segments,wav)
        if gaps:
            segments,_=fill_gaps(ep['video'],segments,gaps,workspace,series_profile=series)
            for seg in segments:seg['tts_path']=str(workspace/f"seg_{int(seg['id']):04d}.mp3")
        save_timeline(segments,timeline)
    if align_start_times:
        from .start_time_aligner import analyze_start_times,apply_start_time_adjustments
        apply_start_time_adjustments(segments,analyze_start_times(segments,wav)); save_timeline(segments,timeline)
    if cancel_event and cancel_event.is_set():raise InterruptedError('Batch cancelled after translation')
    overrides=(series or {}).get('voice_overrides')
    synthesize(segments,strict=True,voice_overrides=overrides,tts_engine=tts_engine,voice_profile_id=voice_profile_id)
    save_timeline(segments,timeline)
    if cancel_event and cancel_event.is_set():raise InterruptedError('Batch cancelled after TTS')
    from .app_settings import load_settings, render_options
    options=render_options(load_settings(),preset)
    if series and 'separation_mode' in series and 'separation_mode' not in (preset or {}):
        options['separation_mode']=series['separation_mode']
    if auto_cover_from_ocr:
        cover=options['cover_box']=dict(options['cover_box'])
        if options['cover_mode']=='none':
            options['cover_mode']='solid'
        if detected_roi is None:
            from .screen_reader import detect_subtitle_region,DEFAULT_ROI
            detected_roi=detect_subtitle_region(ep['video'],workspace/'ocr_region')
        cover.update({'enabled':True,'x':detected_roi[0],'y':detected_roi[1],'w':detected_roi[2],'h':detected_roi[3]})
    original=workspace/'original_audio.wav'; extract_original_audio(ep['video'],original)
    unload_model()
    return mix(ep['video'],segments,output_path,original_wav=original,work_dir=workspace,
               subtitle_path=workspace/'subtitles.ass',**options)

def run_batch(input_dir,output_dir='output/batch',preset=None,series_profile=None,skip_existing=True,max_retries=2,cancel_event:threading.Event|None=None,on_episode_status:Callable|None=None,on_log:Callable|None=None,*,temp_root='temp/batch',pipeline_runner=None,align_start_times=False,fill_missed_parts=False,use_read_screen=False,ocr_fps=2.0,ocr_roi=None,auto_cover_from_ocr=False,tts_engine='edge-tts',voice_profile_id=None):
    """Process folder episodes sequentially; returns structured per-file results."""
    log=on_log or (lambda message:None); status=on_episode_status or (lambda stem,state,detail:None)
    cancel_event=cancel_event or threading.Event(); retry=max(0,int(max_retries))
    preset_data=_load_optional(preset,'preset'); series=_load_optional(series_profile,'series')
    outroot=Path(output_dir); outroot.mkdir(parents=True,exist_ok=True); scratch=Path(temp_root); scratch.mkdir(parents=True,exist_ok=True)
    results=[]
    for ep in scan_episodes(input_dir):
        stem=ep['stem']; target=outroot/f'{stem}.mp4'
        if cancel_event.is_set():status(stem,'Cancelled','Batch cancelled');results.append({'stem':stem,'status':'Cancelled'});break
        if skip_existing and target.exists() and target.stat().st_size>0:
            status(stem,'Skipped','Output already exists'); results.append({'stem':stem,'status':'Skipped','output':str(target)});continue
        workspace=scratch/stem; workspace.mkdir(parents=True,exist_ok=True)
        status(stem,'Running','Starting episode pipeline'); log(f'[{stem}] Starting')
        try:
            for attempt in range(retry+1):
                if cancel_event.is_set():raise InterruptedError('Batch cancelled')
                try:
                    runner=pipeline_runner or _default_episode
                    output=(_default_episode(ep,target,workspace,preset_data,series,cancel_event,align_start_times,fill_missed_parts,use_read_screen,ocr_fps,ocr_roi,auto_cover_from_ocr,tts_engine,voice_profile_id) if pipeline_runner is None else runner(ep,target,workspace,preset_data,series))
                    status(stem,'Completed',str(output)); results.append({'stem':stem,'status':'Completed','output':str(output)}); log(f'[{stem}] Completed'); break
                except Exception as exc:
                    if isinstance(exc,InterruptedError) or cancel_event.is_set():
                        status(stem,'Cancelled',str(exc)); results.append({'stem':stem,'status':'Cancelled'}); return results
                    if attempt<retry and not cancel_event.is_set():
                        status(stem,'Retrying',f'Attempt {attempt+1} failed: {exc}'); log(f'[{stem}] Retry {attempt+1}: {exc}'); continue
                    status(stem,'Failed',str(exc)); results.append({'stem':stem,'status':'Failed','error':str(exc)}); log(f'[{stem}] Failed: {exc}')
        except InterruptedError as exc:
            status(stem,'Cancelled',str(exc)); results.append({'stem':stem,'status':'Cancelled'}); break
    return results
