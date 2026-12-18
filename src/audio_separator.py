from __future__ import annotations
import importlib.util, shutil, subprocess, sys
from pathlib import Path
from .app_settings import resolve_ffmpeg_binaries
from .proc import text_kwargs

def _demucs_command():
    """Command that starts Demucs, or None. `python -m demucs` works without PATH."""
    exe=shutil.which('demucs')
    if exe: return [exe]
    if not getattr(sys,'frozen',False) and importlib.util.find_spec('demucs') is not None: return [sys.executable,'-m','demucs']
    return None

def demucs_available() -> bool:
    return _demucs_command() is not None

def _run_demucs(command, video_path, mode, cache, output):
    args=command+(['--two-stems=vocals'] if mode=='demucs_bgm' else [])+['-n','htdemucs','-o',str(cache/'demucs'),str(video_path)]
    result=subprocess.run(args,**text_kwargs())
    if result.returncode:
        raise RuntimeError('\n'.join((result.stderr or '').strip().splitlines()[-5:]) or f'exit code {result.returncode}')
    stem=cache/'demucs'/'htdemucs'/Path(video_path).stem
    if mode=='demucs_bgm': shutil.copy2(stem/'no_vocals.wav',output)
    else:
        # Experimental SFX bed: retain transient drums and miscellaneous stems.
        run=subprocess.run([resolve_ffmpeg_binaries()[0],'-y','-hide_banner','-v','error','-i',str(stem/'drums.wav'),'-i',str(stem/'other.wav'),'-filter_complex','[0:a][1:a]amix=inputs=2:normalize=0[out]','-map','[out]',str(output)],**text_kwargs())
        if run.returncode: raise RuntimeError(f"Could not build SFX bed: {run.stderr}")

def separate_background(video_path: str | Path, mode='keep_original', cache_dir='temp', log=print) -> Path | None:
    """Return a separated background track, or None to keep the original soundtrack.

    'keep_original' and the legacy 'center_cancel' label both mean "render the full original
    track": separation returns None and the mixer keeps the original speech, music and effects
    under the Khmer voice. Any Demucs failure (missing install, out of memory, bad media) is
    logged and falls back to that same non-destructive path instead of aborting the render.
    """
    if mode in ('keep_original','center_cancel'):
        log('Keeping the full original soundtrack')
        return None
    if mode not in ('demucs_bgm','demucs_sfx_only'): raise ValueError(f'Unknown separation mode: {mode}')
    command=_demucs_command()
    if command is None:
        log('Demucs unavailable; falling back to keeping the full original soundtrack')
        return None
    cache=Path(cache_dir); cache.mkdir(parents=True,exist_ok=True)
    output=cache/('bgm_separated.wav' if mode=='demucs_bgm' else 'sfx_only.wav')
    if output.exists(): log(f'Reusing separated background: {output}'); return output
    log(f'Demucs separation started: {mode}')
    try: _run_demucs(command,video_path,mode,cache,output)
    except Exception as exc:
        output.unlink(missing_ok=True)
        log(f'WARNING: Demucs failed ({type(exc).__name__}: {str(exc)[-400:]}); falling back to keeping the full original soundtrack')
        return None
    log(f'Separated audio cached: {output}'); return output
