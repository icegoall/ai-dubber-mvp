from __future__ import annotations
import functools, os, shutil, subprocess, tempfile, time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from .app_settings import AppSettings, resolve_ffmpeg_binaries
from .proc import text_kwargs
FFMPEG,FFPROBE=resolve_ffmpeg_binaries()
STDERR_TAIL_LINES=25
SAMPLE_RATE=48000; SLOT_BUFFER_SEC=.15; ATEMPO_MAX=1.5; ATEMPO_MAX_STEPS=6; ORIGINAL_WAV='temp/original_audio.wav'
# Timing for the known-good dub. A Khmer clip gets a short tail, may borrow the free pause
# before the next phrase, and is never spoken faster than ATEMPO_MAX.
RENDER_PAD_SEC=.10; RENDER_GUARD_SEC=.05
@dataclass
class MixConfig:
    bgm_volume: float=AppSettings.render_bgm_volume
    voice_volume: float=1.8
    ducking_enabled: bool=True
    ducking_strength: str='strong'
    original_in_gaps: bool=False
    min_gap_sec: float=1.5
    export_quality: str='balanced'
    final_speed: float=1.0
    # Destructive centre-channel vocal cancellation is opt-in only. It removes the original
    # speech, so the default render (and the GUI's 'center_cancel' separation choice) keeps the
    # whole soundtrack instead.
    center_cancel: bool=False

    @property
    def original_muted(self) -> bool:
        """True when the original soundtrack must be silenced entirely.

        ``bgm_volume=0`` is a full mute, not just a quiet bed: the original music, effects and
        Chinese speech must not leak back in through the per-row ``keep_original`` restore path,
        which mixes the untouched track at unity gain.
        """
        return float(self.bgm_volume) <= 0.0

def run(cmd,cwd=None):
    try: r=subprocess.run(cmd,cwd=cwd,**text_kwargs())
    except FileNotFoundError as exc:
        raise RuntimeError(f"Could not start '{cmd[0]}'. Install FFmpeg and add it to PATH, or set the ffmpeg/ffprobe paths in Settings.") from exc
    except OSError as exc:
        raise RuntimeError(f"Could not start '{cmd[0]}': {exc}. The command line may be too long; render fewer rows or update FFmpeg.") from exc
    if r.returncode:
        full=' '.join(map(str,cmd)); tail='\n'.join((r.stderr or '').strip().splitlines()[-STDERR_TAIL_LINES:])
        print(f"[ffmpeg] command: {full}")
        shown=full if len(full)<=1500 else f"{full[:1500]} ... [{len(full)} characters in total]"
        raise RuntimeError(f"FFmpeg/ffprobe failed (exit {r.returncode}).\nCommand: {shown}\nLast {STDERR_TAIL_LINES} lines of stderr:\n{tail}")
    return r
@functools.lru_cache(maxsize=None)
def graph_file_flag(ffmpeg):
    """Flag that makes FFmpeg read the filtergraph from a file, or None.

    Long dubs have hundreds of clips; an inline graph can pass the 32,767
    character Windows command-line limit. Old builds use -filter_complex_script,
    FFmpeg 7+ uses -/filter_complex, and some builds support neither.
    """
    r=subprocess.run([ffmpeg,'-hide_banner','-h','full'],**text_kwargs())
    if 'filter_complex_script' in (r.stdout or '')+(r.stderr or ''): return '-filter_complex_script'
    with tempfile.TemporaryDirectory() as d:
        g=Path(d)/'g.txt'; g.write_text('[0:a]anull[o]',encoding='utf-8')
        p=subprocess.run([ffmpeg,'-hide_banner','-v','error','-f','lavfi','-i','anullsrc=r=8000:cl=mono','-t','0.05','-/filter_complex',str(g),'-map','[o]','-f','null','-'],**text_kwargs())
    return '-/filter_complex' if p.returncode==0 else None
def probe_duration(path):
    return float(run([FFPROBE,'-v','error','-show_entries','format=duration','-of','default=noprint_wrappers=1:nokey=1',str(path)]).stdout.strip())
def probe_video_size(path):
    """Width and height of the first video stream, or 1920x1080 if unknown."""
    try:
        w,h=run([FFPROBE,'-v','error','-select_streams','v:0','-show_entries','stream=width,height','-of','csv=p=0:s=x',str(path)]).stdout.strip().split('x')
        return int(w),int(h)
    except (RuntimeError,ValueError): return 1920,1080
def extract_original_audio(video_path,out_wav=ORIGINAL_WAV):
    out=Path(out_wav); out.parent.mkdir(parents=True,exist_ok=True); run([FFMPEG,'-y','-i',str(video_path),'-vn','-ac','2','-ar',str(SAMPLE_RATE),'-f','wav',str(out)]); return out
def atempo_chain(factor):
    if factor<=1.0001:return None
    steps=[]; rem=factor
    for _ in range(ATEMPO_MAX_STEPS):
        if rem<=1.0001:break
        step=min(ATEMPO_MAX,rem); steps.append(f'atempo={step:.4f}'); rem/=step
    return ','.join(steps)
def compute_speed_factor(seg):
    slot=(int(seg['end_ms'])-int(seg['start_ms']))/1000
    return max(1.0,probe_duration(seg['tts_path'])/slot) if slot>0 else 1.0
def plan_render_slots(segments,total_duration=None,probe=None,max_speed=ATEMPO_MAX):
    """Decide when each Khmer clip plays so it can be spoken at a natural pace.

    A row keeps at least its original Chinese slot so it stays aligned with the dialogue it
    translates. It may grow into the free pause before the next phrase, minus a small guard so
    two clips never collide. Only when the clip still cannot fit inside ``max_speed`` does the
    row start earlier, borrowing the silence in front of it, because exceeding the cap would make
    the Khmer sound unnaturally fast.

    Results are written to ``_planned_start_ms``/``_planned_end_ms``/``_speed_factor`` on the
    segment copies the caller owns; the saved timeline keeps its own times untouched.

    Returns the ids whose clip cannot fit even at ``max_speed``, so the caller can report them
    instead of silently shipping rushed speech.
    """
    probe=probe or probe_duration
    ordered=sorted((s for s in segments if not s.get('keep_original')),key=lambda s:int(s.get('start_ms',0)))
    total_ms=int(round(float(total_duration)*1000)) if total_duration else None
    planned=[]; too_fast=[]
    for index,seg in enumerate(ordered):
        start=int(seg.get('start_ms',0)); end=int(seg.get('end_ms',start))
        floor=max(1,end-start)/1000.0; clip=0.0
        if seg.get('tts_path') and Path(seg['tts_path']).is_file():
            try: clip=float(probe(seg['tts_path']))
            except (RuntimeError,ValueError,OSError): clip=0.0
        if clip<=0:
            seg['_planned_start_ms']=start; seg['_planned_end_ms']=end
            seg['_speed_factor']=1.0; planned.append(seg); continue
        if index+1<len(ordered): nxt=int(ordered[index+1]['start_ms'])
        elif total_ms is not None: nxt=total_ms
        else: nxt=end
        if total_ms is not None:
            nxt=min(nxt,total_ms)
        floor=min(floor,max(0,(nxt-start)/1000))
        want=max(floor,clip+RENDER_PAD_SEC)
        available=max(0.0,(nxt-start)/1000.0-RENDER_GUARD_SEC)
        slot=min(want,max(floor,available))
        if slot>0 and clip/slot>max_speed+1e-6:
            # Borrow the pause in front of this row, but never past the previous clip's end.
            prev_end=int(planned[-1]['_planned_end_ms']) if planned else 0
            room_back=max(0.0,(start-prev_end)/1000.0)
            needed=clip/max_speed-slot
            shift=min(needed,room_back)
            if shift>1e-9:
                import math
                earlier=max(prev_end,math.floor(start-shift*1000))
                slot=min(want,slot+(start-earlier)/1000)
                start=earlier
        if slot<=0 or clip/slot>max_speed+1e-6:
            # The clip cannot be spoken at the cap inside this window even after borrowing.
            # Keep the slot inside the free pause so two lines never overlap, cap the speed so
            # the speech is never unnaturally fast, and report the row for a shorter text.
            too_fast.append(seg.get('id'))
        seg['_planned_start_ms']=max(0,start)
        seg['_planned_end_ms']=max(0,start)+int(round(slot*1000))
        seg['_speed_factor']=min(max_speed,max(1.0,clip/slot)) if slot>0 else 1.0
        planned.append(seg)
    return too_fast
def build_filter_graph(segments,keep_original_vocals=True,original_input_index=1,config=None,background_path=None,voice_input_index=2,total_duration=None):
    """Build the mix graph; the original soundtrack is kept unless cancellation is opted into.

    ``keep_original_vocals`` defaults to True because the reference render keeps the original
    speech, music and effects under the Khmer voice. The destructive centre-cancel fallback only
    runs when ``config.center_cancel`` is explicitly enabled *and* the caller passed
    ``keep_original_vocals=False`` and no separated background was produced.
    """
    cfg=config or MixConfig(); pieces=[]; voice=[]
    for ix,seg in enumerate(s for s in segments if not s.get('keep_original')):
        inp=voice_input_index+ix; chain=[f'[{inp}:a]aresample={SAMPLE_RATE}',f'aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=mono']
        at=atempo_chain(seg.get('_speed_factor',1));
        if at: chain.append(at)
        if cfg.voice_volume!=1: chain.append(f'volume={cfg.voice_volume}')
        onset=max(0,int(seg.get('_planned_start_ms',seg['start_ms'])))
        if '_planned_end_ms' in seg:
            chain.append(f"atrim=duration={(seg['_planned_end_ms']-onset)/1000:.3f}")
        chain += [f"adelay={onset}",'pan=stereo|c0=c0|c1=c0']; pieces.append(','.join(chain)+f'[v{ix}]'); voice.append(f'[v{ix}]')
    # Equal audio packet sizes prevent sidechaincompress from dropping the final frames.
    if voice: pieces.append(''.join(voice)+f'amix=inputs={len(voice)}:duration=longest:normalize=0,aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo,apad,asetnsamples=n=1024,asplit=2[voice_sc][voice_mix]')
    else: pieces.append(f'anullsrc=r={SAMPLE_RATE}:cl=stereo,atrim=duration=86400,asetnsamples=n=1024,asplit=2[voice_sc][voice_mix]')
    orig=f'[{original_input_index}:a]aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo'
    if background_path: orig=f'[{original_input_index+1}:a]aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:sample_rates={SAMPLE_RATE}:channel_layouts=stereo'
    if cfg.center_cancel and not keep_original_vocals and not background_path: pieces.append(orig+',asplit=2[oa][ob]'); pieces.append('[oa]pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1[center]'); pieces.append('[ob][center]sidechaincompress=threshold=0.04:ratio=6:attack=100:release=300[bg]')
    else: pieces.append(orig+',asetnsamples=n=1024[bg]')
    bgvol=cfg.bgm_volume
    if cfg.ducking_enabled:
        ratio={'light':2,'medium':5,'strong':9}.get(cfg.ducking_strength,5); pieces.append(f'[bg]volume={bgvol}[bgv]'); pieces.append(f'[bgv][voice_sc]sidechaincompress=threshold=0.02:ratio={ratio}:attack=20:release=300[duck]'); bg='[duck]'
    else: pieces.append("[voice_sc]anullsink"); pieces.append(f'[bg]volume={bgvol}[bgv]'); bg='[bgv]'
    restore=[]
    ordered=sorted(segments,key=lambda s:int(s.get('start_ms',0))); cursor=0
    for seg in ordered:
        start=int(seg.get('_planned_start_ms',seg['start_ms']))/1000
        end=int(seg.get('_planned_end_ms',seg['end_ms']))/1000
        if cfg.original_in_gaps and start-cursor>=cfg.min_gap_sec: restore.append((cursor,start))
        if cfg.original_in_gaps and seg.get('keep_original'): restore.append((start,end))
        cursor=max(cursor,end)
    if cfg.original_in_gaps and total_duration and total_duration-cursor>=cfg.min_gap_sec:
        restore.append((cursor,float(total_duration)))
    # A muted original must stay muted: the restore gate would otherwise mix the untouched
    # track back in at unity gain for every keep_original row.
    if cfg.original_muted or background_path: restore=[]
    if restore:
        # Short ramps prevent clicks at restored-audio boundaries.
        expr='+'.join(f"if(between(t,{a+0.08:.3f},{max(a+0.08,b-0.08):.3f}),1,if(between(t,{a:.3f},{a+0.08:.3f}),(t-{a:.3f})/0.08,if(between(t,{max(a+0.08,b-0.08):.3f},{b:.3f}),({b:.3f}-t)/0.08,0)))" for a,b in restore)
        pieces.append(f"[1:a]aresample={SAMPLE_RATE},volume='{expr}':eval=frame[restore]")
        pieces.append(f'{bg}[voice_mix][restore]amix=inputs=3:duration=first:normalize=0[mix]')
    else:
        pieces.append(f'{bg}[voice_mix]amix=inputs=2:duration=first:normalize=0[mix]')
    # Oversample before limiting to catch inter-sample peaks. Disable automatic makeup gain.
    pieces[-1] = pieces[-1].removesuffix('[mix]') + (
        ',aresample=192000,alimiter=limit=0.84:level=0:latency=1,aresample=48000[mix]')
    return ';'.join(pieces)
def _writable_output(path):
    """Absolute output path, or a timestamped sibling when the target is locked.

    Windows refuses to overwrite a file another program (Explorer preview, a
    media player) holds open, so render to <stem>_khmer_<time>.mp4 instead.
    """
    out=Path(os.path.abspath(path)); out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():
        try:
            with open(out,'ab'): pass
        except OSError:
            alt=out.with_name(f"{out.stem}_khmer_{time.strftime('%Y%m%d_%H%M%S')}{out.suffix}")
            print(f"[render] {out.name} is open in another program; writing {alt.name} instead")
            return alt
    return out
def _voiced(seg):
    """True when the row has a non-empty speech clip that can be mixed in."""
    clip=seg.get('tts_path')
    try: return bool(clip) and Path(clip).is_file() and Path(clip).stat().st_size>0
    except OSError: return False
def mix(video_path,segments,output_path='output/dubbed.mp4',keep_original_vocals=True,original_wav=ORIGINAL_WAV,config=None,separation_mode='keep_original',burn_subs=True,cover_box=None,cover_mode='solid',cover_color='black',cover_opacity=1.0,subtitle_style=None,subtitle_path='temp/subtitles.ass',work_dir='temp',preview_id=None):
    """Render the dubbed video: the Khmer voice over the original soundtrack at ``bgm_volume``.

    ``separation_mode='keep_original'`` (the default) and the legacy ``'center_cancel'`` label
    both keep the full original track in the graph: the original speech, music and effects are
    attenuated to ``bgm_volume`` and ducked, never removed. Zero explicitly mutes the original.
    Vocal cancellation only happens for ``'center_cancel'`` when ``config.center_cancel`` is
    explicitly enabled.
    """
    from .audio_separator import separate_background
    from .video_styler import make_ass,build_video_filters
    cfg=config or MixConfig()
    if not 0<=cfg.bgm_volume<=1.5 or not 0<=cfg.voice_volume<=2: raise ValueError('Mix volumes are outside supported ranges')
    if cfg.export_quality not in {'best','balanced','small'} or cfg.ducking_strength not in {'light','medium','strong'}: raise ValueError('Invalid mix quality or ducking strength')
    if not 1<=float(cfg.final_speed)<=1.25: raise ValueError('final_speed must be between 1.0 and 1.25')
    video=os.path.abspath(video_path)
    if not Path(video).is_file(): raise RuntimeError(f"Video file not found: {video_path}")
    from .preflight import prepare_render
    video_seconds=probe_duration(video)
    rows, issues, report = prepare_render(segments, video_seconds, final_speed=cfg.final_speed)
    begin, stop = 0.0, video_seconds
    if preview_id is not None:
        selected = next((row for row in rows if row['id']==preview_id), None)
        if selected is None:
            raise ValueError(f"Unknown preview row {preview_id}")
        begin = max(0, selected.get('_planned_start_ms',selected['start_ms'])/1000-.5)
        stop = min(video_seconds,selected.get('_planned_end_ms',selected['end_ms'])/1000+.5)
        rows = [row for row in rows if row['id']==preview_id or (
            row.get('_planned_start_ms',row['start_ms']) < stop*1000 and
            row.get('_planned_end_ms',row['end_ms']) > (begin-.5)*1000)]
        ids = {row['id'] for row in rows}
        issues = [issue for issue in issues if issue['row_id'] in ids]
    print(report)
    if any(issue['severity']=='error' for issue in issues):
        raise RuntimeError(report)
    active=[s for s in rows if not s.get('keep_original')]
    # 'center_cancel' is a legacy label from the GUI; it now keeps the full original track unless
    # the destructive cancellation was explicitly opted into through MixConfig.
    mode='keep_original' if separation_mode=='center_cancel' and not cfg.center_cancel else separation_mode
    if separation_mode=='center_cancel' and not cfg.center_cancel:
        print('[render] Keeping the full original soundtrack (center-channel vocal cancellation is opt-in)')
    separated=separate_background(video,mode,cache_dir=work_dir)
    # Only the separated stem is an audio input in background-only mode.
    background_only = mode == 'background_only'
    if background_only and separated is None:
        raise RuntimeError("Cannot export without the separated background track.")
    if not background_only and not Path(original_wav).exists():
        extract_original_audio(video,original_wav)
    graph=build_filter_graph(rows,keep_original_vocals,config=cfg,
        background_path=separated, original_input_index=0 if background_only else 1,
        voice_input_index=3 if separated and not background_only else 2,total_duration=video_seconds)
    out=_writable_output(output_path)
    with tempfile.TemporaryDirectory(prefix='aidub_') as scratch_dir:
        work=Path(scratch_dir); video_graph=''
        if burn_subs or (cover_box and cover_box.get('enabled')):
            subs=None
            if burn_subs:
                # libass distorts text when PlayRes has a different aspect ratio than the video.
                w,h=probe_video_size(video); allowed={'font','font_size','color','outline','shadow','margin_v'}
                # Subtitles follow the same planned slots as the voice, so text and speech
                # stay together even when a row borrows the pause before the next phrase.
                timed=[dict(s,start_ms=s.get('_planned_start_ms',s['start_ms']),
                             end_ms=s.get('_planned_end_ms',s['end_ms'])) for s in rows]
                if preview_id is not None:
                    for row in timed:
                        for field in ('start_ms','end_ms'):
                            row[field] -= round(begin*1000)
                    subtitle_path=work/'preview.ass'
                ass=make_ass(timed,path=subtitle_path,play_res=(round(1080*w/h),1080),
                             caption_box=cover_box if cover_mode=='blur' else None,
                             **{k:v for k,v in (subtitle_style or {}).items() if k in allowed})
                # FFmpeg runs inside work_dir, so the filter only needs a plain file name:
                # no drive colon, quote or comma to escape, whatever the project path is.
                shutil.copyfile(ass,work/'subs.ass'); subs='subs.ass'
            video_graph=build_video_filters(cover_box=cover_box,subtitles_path=subs,cover_mode=cover_mode,color=cover_color,opacity=cover_opacity)
        speed=float(cfg.final_speed); vmap='[vout]' if video_graph else '0:v'; amap='[mix]'; tail=[]
        if speed!=1:
            # Output filters (-vf/-af) cannot follow a complex filtergraph, so speed up inside it.
            video_graph+=(';' if video_graph else '')+f"{'[vout]' if video_graph else '[0:v]'}setpts=PTS/{speed}[vspeed]"; vmap='[vspeed]'
            tail.append(f"[mix]{atempo_chain(speed) or 'anull'}[aout]"); amap='[aout]'
        duration=(stop-begin)/speed
        tail.append(f"{amap}atrim=start={begin/speed}:end={stop/speed},asetpts=PTS-STARTPTS[bounded]")
        amap='[bounded]'
        full=';'.join([graph]+([video_graph] if video_graph else [])+tail)
        try: Path(work_dir).mkdir(parents=True,exist_ok=True); (Path(work_dir)/'filter_complex.txt').write_text(full,encoding='utf-8')
        except OSError: pass
        graph_file=work/'graph.txt'; graph_file.write_text(full,encoding='utf-8'); flag=graph_file_flag(FFMPEG)
        cmd=[FFMPEG,'-y','-hide_banner','-nostdin','-v','error']
        if preview_id is not None:
            # Seek the picture before decoding. Audio retains its original ducking timeline.
            cmd+=['-ss',str(begin),'-t',str(stop-begin)]
        cmd+=['-i',video]
        if not background_only: cmd+=['-i',os.path.abspath(original_wav)]
        if separated: cmd+=['-i',os.path.abspath(separated)]
        for s in active: cmd+=['-i',os.path.abspath(s['tts_path'])]
        cmd+=[flag,str(graph_file)] if flag else ['-filter_complex',full]
        cmd+=['-map',vmap,'-map',amap]
        crf=str({'best':18,'balanced':23,'small':28}.get(cfg.export_quality,23))
        cmd+=['-c:v','libx264','-crf',crf] if (video_graph or speed!=1 or preview_id is not None) else ['-c:v','copy']
        with tempfile.TemporaryDirectory(dir=out.parent,prefix='candidate_') as staging:
            candidate=Path(staging)/out.name
            cmd+=['-c:a','aac','-b:a','192k',str(candidate)]
            run(cmd,cwd=work)
            verify_candidate(candidate,duration, bool(video_graph or speed!=1 or preview_id is not None))
            if out.exists():
                # Preserve earlier exports and any existing backups.
                out=out.with_name(f'{out.stem}_candidate_{time.time_ns()}{out.suffix}')
            os.replace(candidate,out)
    return out

def verify_candidate(path, duration, encoded):
    import json
    info=json.loads(run([FFPROBE,'-v','error','-show_entries',
        'stream=codec_type,codec_name,duration:format=duration','-of','json',str(path)]).stdout)
    streams={s['codec_type']:s for s in info['streams']}
    for kind,codec in [('audio','aac'),('video','h264' if encoded else None)]:
        stream=streams.get(kind)
        if not stream or (codec and stream['codec_name']!=codec):
            raise RuntimeError(f'Candidate failed {kind} codec check')
        if abs(float(stream.get('duration',info['format']['duration']))-duration)>.15:
            raise RuntimeError(f"Candidate {kind} duration {stream.get('duration')}s, expected {duration}s")
