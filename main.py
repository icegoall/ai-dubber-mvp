"""AI Video Dubbing CLI - dub a video into Khmer.

Pipeline:
    video -> transcribe/parse SRT -> translate -> TTS -> mix -> output/dubbed.mp4

Run ``python main.py --video input/clip.mp4`` for a full run, or
``python main.py --video input/clip.mp4 --srt input/clip.srt`` to reuse an
existing transcript.  ``--resume`` skips stages whose artefacts already exist
in ``temp/timeline.json``.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

from src.audio_mixer import extract_original_audio, mix
from src.timeline import all_have_files, all_have_text, load_timeline, save_timeline
from src.transcriber import build_timeline
from src.translator import translate_segments
from src.tts_engine import synthesize, synthesize_missing

SOURCE_WAV = "temp/source_16k.wav"
ORIGINAL_WAV = "temp/original_audio.wav"
TIMELINE = "temp/timeline.json"

MODULES = [
    "src/timeline.py",
    "src/transcriber.py",
    "src/translator.py",
    "src/tts_engine.py",
    "src/audio_mixer.py",
    "main.py",
]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Dub a video into Khmer (transcribe -> translate -> TTS -> mix)."
    )
    parser.add_argument("--video", default=None, help="Path to the input .mp4 file")
    parser.add_argument(
        "--srt", default=None, help="Optional existing .srt file (skips Whisper)"
    )
    parser.add_argument(
        "--voice",
        default="M",
        choices=["M", "F"],
        help="Default speaker voice used for SRT/Whisper segments (default: M)",
    )
    parser.add_argument(
        "--output",
        default="output/dubbed.mp4",
        help="Destination video path (default: output/dubbed.mp4)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="Skip stages whose artefacts already exist",
    )
    parser.add_argument(
        "--keep-original-vocals",
        action="store_true", default=None,
        help="Do not attenuate the original centre-channel vocals",
    )
    parser.add_argument("--separation", choices=["center_cancel", "demucs_bgm", "demucs_sfx_only"], default=None)
    parser.add_argument("--burn-subs", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--bgm-volume", type=float, help="Original volume (default 0.28, zero mutes)")
    parser.add_argument("--cover-mode", choices=["none", "blur", "pixelate", "solid"], default=None)
    parser.add_argument("--quality", choices=["best", "balanced", "small"], default=None)
    parser.add_argument("--final-speed", type=float, choices=[1.0, 1.05, 1.1, 1.15, 1.2, 1.25], default=None)
    parser.add_argument("--original-in-gaps", action="store_true", default=None)
    parser.add_argument("--align-start-times", action="store_true", help="Align subtitle starts to detected speech onsets")
    parser.add_argument("--fill-missed-parts", action="store_true", help="Recover uncovered speech gaps")
    parser.add_argument("--read-screen", action="store_true", help="Read burned-in subtitles with OCR with Whisper context")
    parser.add_argument("--ocr-fps", type=float, default=2.0)
    parser.add_argument("--ocr-roi", default=None, help="Normalized OCR crop x,y,w,h")
    parser.add_argument("--auto-cover", action="store_true", help="Cover the OCR-detected subtitle region")
    parser.add_argument("--tts-engine",choices=["edge-tts","voxcpm2"],default="edge-tts")
    parser.add_argument("--voice-profile",default=None,help="Default saved Voice Profile ID")
    parser.add_argument("--batch-dir", default=None, help="Process all video episodes in this folder")
    parser.add_argument("--output-dir", default="output/batch")
    parser.add_argument("--preset", default=None, help="Saved preset name")
    parser.add_argument("--series", default=None, help="Series profile slug or name")
    skip=parser.add_mutually_exclusive_group()
    skip.add_argument("--skip-existing", dest="skip_existing", action="store_true")
    skip.add_argument("--no-skip-existing", dest="skip_existing", action="store_false")
    parser.set_defaults(skip_existing=True)
    return parser.parse_args(argv)


def verify(output_path: str) -> None:
    """Syntax/import check every module and ffprobe the generated artefacts."""
    print("\n[verify] Compiling all modules")
    for module in MODULES:
        subprocess.run([sys.executable, "-m", "py_compile", module], check=True)
        print(f"  ok  {module}")

    print("[verify] Importing all modules")
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import src.timeline, src.transcriber, src.translator, "
            "src.tts_engine, src.audio_mixer",
        ],
        check=True,
    )
    print("  ok  imports")

    ffprobe = shutil.which("ffprobe") or "ffprobe"
    print("[verify] ffprobe on generated audio")
    for artefact in (SOURCE_WAV, ORIGINAL_WAV):
        path = Path(artefact)
        if path.exists():
            subprocess.run(
                [ffprobe, "-v", "error", "-show_entries", "format=duration", "-of",
                 "default=noprint_wrappers=1:nokey=1", str(path)],
                check=True,
            )
            print(f"  ok  {artefact}")

    print("[verify] ffprobe on output video")
    subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name",
            "-of",
            "default=noprint_wrappers=1",
            output_path,
        ],
        check=True,
    )
    print("  ok  output streams")


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = parse_args(argv)

    from src.project_store import load_preset
    from src.app_settings import load_settings, render_options
    preset = load_preset(args.preset) if args.preset else {}
    for key, value in dict(bgm_volume=args.bgm_volume, final_speed=args.final_speed,
                           export_quality=args.quality, original_in_gaps=args.original_in_gaps).items():
        if value is not None:
            preset.setdefault("mix_config", {})[key] = value
    if args.burn_subs is not None:
        preset.setdefault("subtitle_style", {})["burn_subs"] = args.burn_subs
    if args.separation:
        preset["separation_mode"] = args.separation
    if args.keep_original_vocals:
        preset["keep_original_vocals"] = True
    if args.cover_mode:
        preset.setdefault("cover_box", {}).update(enabled=args.cover_mode!="none", mode=args.cover_mode,
                                                  x=0, y=.75, w=1, h=.25)
    if args.batch_dir:
        from src.batch_runner import run_batch
        results=run_batch(args.batch_dir,args.output_dir,preset=preset,series_profile=args.series,skip_existing=args.skip_existing,align_start_times=args.align_start_times,fill_missed_parts=args.fill_missed_parts,use_read_screen=args.read_screen,ocr_fps=args.ocr_fps,ocr_roi=tuple(map(float,args.ocr_roi.split(','))) if args.ocr_roi else None,auto_cover_from_ocr=args.auto_cover,tts_engine=args.tts_engine,voice_profile_id=args.voice_profile)
        failures=[r for r in results if r['status']=='Failed']
        print(f"Batch complete: {len(results)-len(failures)} succeeded/skipped, {len(failures)} failed")
        return 1 if failures else 0
    if not args.video:
        print("ERROR: --video is required unless --batch-dir is used",file=sys.stderr)
        return 2
    series_profile=None
    if args.series:
        from src.series_profile import load_series
        series_profile=load_series(args.series)

    video = Path(args.video)
    if not video.exists():
        print(f"ERROR: input video not found: {video}", file=sys.stderr)
        return 2

    for folder in ("input", "output", "temp"):
        Path(folder).mkdir(parents=True, exist_ok=True)

    segments = load_timeline(TIMELINE) if args.resume else []
    if args.resume and segments:
        print(f"[resume] Loaded {len(segments)} segment(s) from {TIMELINE}")

    detected_roi=None
    # Step 1+2: build the timeline (audio extraction happens inside when needed).
    need_timeline = not args.resume or not all_have_text(segments, "source_text")
    if need_timeline:
        from src.voxcpm_engine import unload_model
        unload_model()
        print("\n[1/5] Building timeline")
        if args.srt: segments=build_timeline(video,srt_path=args.srt,speaker=args.voice,timeline_path=TIMELINE)
        elif args.read_screen:
            from src.screen_reader import read_screen_subtitles
            result=read_screen_subtitles(video,'temp/ocr',fps=args.ocr_fps,roi=tuple(map(float,args.ocr_roi.split(','))) if args.ocr_roi else (0.05,0.72,0.90,0.25),default_speaker=args.voice,series_profile=series_profile)
            segments=result['segments']
            detected_roi=result['detected_roi']
            from src.transcriber import with_speech_context
            segments=with_speech_context(video, segments, 'temp/source_16k.wav', args.voice)
        else: segments=build_timeline(video,speaker=args.voice,timeline_path=TIMELINE)
        from src.translator import group_dialogue_segments
        segments=group_dialogue_segments(segments)
        save_timeline(segments,TIMELINE)
    else:
        print("\n[1/5] Timeline already present - skipping transcription")

    # Step 3: translate.
    if args.resume and all_have_text(segments, "target_text"):
        print("\n[2/5] Translations already present - skipping translator")
    else:
        print("\n[2/5] Translating to Khmer")
        translate_segments(segments,series_profile=series_profile)
        save_timeline(segments, TIMELINE)

    # Step 4: speech synthesis.
    if args.fill_missed_parts or args.align_start_times:
        from src.vad_utils import ensure_16k_wav
        source_vad=ensure_16k_wav(video,"temp/source_16k.wav")
        if args.fill_missed_parts:
            from src.missed_parts import find_missed_parts,fill_missed_parts
            gaps=find_missed_parts(segments,source_vad)
            if gaps:
                print(f"[repair] Recovering {len(gaps)} missed dialogue gap(s)")
                segments,_=fill_missed_parts(video,segments,gaps,"temp/missed_parts",series_profile=series_profile)
                save_timeline(segments,TIMELINE)
        if args.align_start_times:
            from src.start_time_aligner import analyze_start_times,apply_start_time_adjustments
            adjustments=analyze_start_times(segments,source_vad)
            apply_start_time_adjustments(segments,adjustments)
            print(f"[align] Applied {len(adjustments)} start-time adjustment(s)")
            save_timeline(segments,TIMELINE)

    if args.resume and all_have_files(segments, "tts_path"):
        print("\n[3/5] Speech clips already present - skipping TTS")
    else:
        print("\n[3/5] Synthesising Khmer speech")
        if args.resume:
            synthesize_missing(segments,strict=True,voice_overrides=(series_profile or {}).get('voice_overrides'),tts_engine=args.tts_engine,voice_profile_id=args.voice_profile)
        else:
            synthesize(segments,strict=True,voice_overrides=(series_profile or {}).get('voice_overrides'),tts_engine=args.tts_engine,voice_profile_id=args.voice_profile)
        save_timeline(segments, TIMELINE)

    # Step 5: mix.
    if args.auto_cover and detected_roi is None:
        from src.screen_reader import detect_subtitle_region
        detected_roi=detect_subtitle_region(video,'temp/ocr_region')
    output = Path(args.output)
    if args.resume and output.exists():
        print(f"\n[4/5] Output already exists - skipping mix: {output}")
    else:
        print("\n[4/5] Extracting original audio")
        if args.resume and Path(ORIGINAL_WAV).exists():
            print(f"  reused {ORIGINAL_WAV}")
        else:
            extract_original_audio(video, ORIGINAL_WAV)
        print("\n[5/5] Mixing dubbed audio")
        from src.voxcpm_engine import unload_model
        unload_model()
        if args.auto_cover:
            x,y,w,h=detected_roi
            preset.setdefault("cover_box", {}).update(enabled=True, mode=args.cover_mode or "solid", x=x,y=y,w=w,h=h)
        output=mix(video, segments, output_path=output, original_wav=ORIGINAL_WAV,
                   **render_options(load_settings(),preset))

    verify(str(output))
    print(f"\nDone. Dubbed video: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
