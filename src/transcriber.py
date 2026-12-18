"""Stage 1 - turn a source video into a timestamped dialogue timeline.

Two input paths are supported:

* ``--srt``  : parse an existing SubRip file with pysrt (fast, deterministic).
* default   : extract 16 kHz mono audio with FFmpeg and transcribe it locally
               with faster-whisper (``base`` / ``int8``).

Both paths write the same segment list to ``temp/timeline.json``.
"""

from __future__ import annotations
from .proc import text_kwargs

import shutil
import subprocess
from collections import Counter
from pathlib import Path

from .timeline import new_segment, save_timeline
from .app_settings import resolve_ffmpeg_binaries

FFMPEG = resolve_ffmpeg_binaries()[0]
SOURCE_WAV = "temp/source_16k.wav"


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    """Run a subprocess, raising a descriptive error on failure."""
    result = subprocess.run(cmd, **text_kwargs())
    if result.returncode != 0:
        command = " ".join(str(part) for part in cmd)
        raise RuntimeError(
            f"Command failed (exit {result.returncode}): {command}\n"
            f"{result.stderr.strip()}"
        )
    return result


def extract_audio(video_path: str | Path, out_wav: str | Path = SOURCE_WAV) -> Path:
    """Extract a 16 kHz mono WAV track from ``video_path`` for Whisper."""
    out = Path(out_wav)
    out.parent.mkdir(parents=True, exist_ok=True)
    run(
        [
            FFMPEG,
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "wav",
            str(out),
        ]
    )
    return out


def parse_srt(srt_path: str | Path, speaker: str = "M") -> list[dict]:
    """Parse a ``.srt`` file into timeline segments using pysrt."""
    import pysrt

    subs = pysrt.open(str(srt_path), encoding="utf-8-sig")
    segments: list[dict] = []
    for index, sub in enumerate(subs, start=1):
        text = (sub.text or "").strip()
        if not text:
            continue
        start_ms = int(sub.start.ordinal)
        end_ms = int(sub.end.ordinal)
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        segments.append(new_segment(index, start_ms, end_ms, speaker, text))
    return segments


def transcribe_whisper(
    wav_path: str | Path,
    speaker: str = "M",
    model_size: str = "base",
    compute_type: str = "int8",
) -> list[dict]:
    """Transcribe a 16 kHz WAV file with faster-whisper into timeline segments."""
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type=compute_type)
    raw_segments, _info = model.transcribe(str(wav_path), beam_size=5)

    segments: list[dict] = []
    index = 0
    for seg in raw_segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        start_ms = int(round(seg.start * 1000))
        end_ms = int(round((seg.end if seg.end is not None else seg.start) * 1000))
        if end_ms <= start_ms:
            end_ms = start_ms + 1
        index += 1
        segments.append(new_segment(index, start_ms, end_ms, speaker, text))
    return segments


MIN_CAPTION_SEGMENTS = 3

# A Whisper segment counts as already covered by a caption when at least this much of
# its duration falls inside an OCR caption: the burned-in text is then the better source.
ASR_COVERED_RATIO = 0.5


def _span(segment: dict) -> tuple[int, int]:
    return int(segment.get("start_ms", 0)), int(segment.get("end_ms", 0))


def _overlap_ms(first: tuple[int, int], second: tuple[int, int]) -> int:
    return max(0, min(first[1], second[1]) - max(first[0], second[0]))


def _is_plausible_dialogue(text: str) -> bool:
    """Chinese speech worth dubbing: real Han text, not a bare filler or ASR hallucination."""
    from .screen_reader import _looks_like_caption
    from .translator import is_standalone_interjection

    return _looks_like_caption(text) and not is_standalone_interjection(text)


def merge_caption_and_asr_sources(
    ocr_segments: list[dict],
    asr_segments: list[dict],
    *,
    speaker: str = "M",
    min_duration_ms: int = 200,
) -> list[dict]:
    """Combine OCR captions (primary) with Whisper speech (context + gap filler).

    * Every OCR caption becomes a row with ``source_kind='ocr'`` and, where Whisper heard
      the same span, ``asr_text`` so the translator can resolve unclear characters.
    * A Whisper span that no OCR caption covers (less than ``ASR_COVERED_RATIO`` of its
      duration inside captions) is kept as its own ``source_kind='asr'`` row instead of
      being silently dropped.
    * A Whisper span that merely repeats a caption is skipped as a duplicate.

    Pure function: no I/O, stable ordering, so the merge is unit-testable.
    """
    captions = []
    for segment in ocr_segments or []:
        text = str(segment.get("source_text") or "").strip()
        start, end = _span(segment)
        if not text or end <= start:
            continue
        row = dict(segment)
        row.update(source_text=text, source_kind="ocr", target_text=row.get("target_text", ""))
        captions.append(row)
    captions.sort(key=lambda row: (_span(row)[0], _span(row)[1]))

    speech = []
    for segment in asr_segments or []:
        text = str(segment.get("source_text") or "").strip()
        start, end = _span(segment)
        if not text or end <= start or end - start < min_duration_ms:
            continue
        row = dict(segment)
        row.update(source_text=text, source_kind="asr", target_text="")
        speech.append(row)
    speech.sort(key=lambda row: (_span(row)[0], _span(row)[1]))

    # Attach Whisper text to the caption it supports: the ASR span that overlaps it most.
    for caption in captions:
        caption_span = _span(caption)
        best, best_overlap = None, 0
        for segment in speech:
            overlap = _overlap_ms(caption_span, _span(segment))
            if overlap > best_overlap:
                best, best_overlap = segment, overlap
        if best is not None:
            caption["asr_text"] = str(best["source_text"])

    merged: list[dict] = list(captions)
    for segment in speech:
        span = _span(segment)
        duration = max(1, span[1] - span[0])
        covered = sum(_overlap_ms(span, _span(caption)) for caption in captions)
        if covered / duration >= ASR_COVERED_RATIO:
            continue  # the caption already carries this speech
        if not _is_plausible_dialogue(str(segment["source_text"])):
            continue  # hallucination, noise or a bare filler
        segment["speaker"] = segment.get("speaker") or speaker
        merged.append(segment)

    merged.sort(key=lambda row: (_span(row)[0], _span(row)[1]))
    result = []
    for new_id, row in enumerate(merged, start=1):
        row = dict(row)
        row.update(
            id=new_id,
            speaker=row.get("speaker") or speaker,
            tts_path=f"temp/seg_{new_id:04d}.mp3",
        )
        result.append(row)
    return result


def read_captions(video_path: str | Path, work_dir: str | Path | None = None,
                  speaker: str = "M") -> list[dict]:
    """Timeline from the Chinese hard captions in the frame, or [] when OCR is unavailable.

    The captions the uploader burned in are the most faithful transcript of what the viewers
    actually read, so they are preferred over ASR. RapidOCR is not bundled in the release
    build, and any OCR failure must degrade to Whisper instead of aborting the run.
    """
    try:
        from .screen_reader import ocr_backend_name, read_screen_subtitles
        if ocr_backend_name() == 'unavailable':
            return []
        result = read_screen_subtitles(video_path, work_dir or 'temp',
                                       default_speaker=speaker, min_duration_ms=300)
        segments = [dict(segment) for segment in (result.get('segments') or [])]
        for segment in segments:
            segment.setdefault('source_kind', 'ocr')
        return segments
    except Exception as exc:  # OCR is optional; it must never block the dub
        print(f"[transcriber] OCR captions unavailable ({type(exc).__name__}: {exc}); "
              f"falling back to Whisper")
        return []


def build_timeline(
    video_path: str | Path,
    srt_path: str | Path | None = None,
    speaker: str = "M",
    timeline_path: str = "temp/timeline.json",
    work_dir: str | Path | None = None,
    prefer_captions: bool = True,
) -> list[dict]:
    """Create the timeline, preferring Chinese OCR captions and falling back to Whisper."""
    if srt_path:
        print(f"[transcriber] Parsing SRT: {srt_path}")
        segments = parse_srt(srt_path, speaker=speaker)
        for segment in segments:
            segment['source_kind'] = 'srt'
    else:
        captions = read_captions(video_path, work_dir, speaker) if prefer_captions else []
        if len(captions) < MIN_CAPTION_SEGMENTS:
            if prefer_captions:
                print("[transcriber] No reliable OCR captions; using Whisper as the fallback")
            wav = extract_audio(video_path, Path(work_dir) / "source_16k.wav" if work_dir else SOURCE_WAV)
            print(f"[transcriber] Transcribing {wav} with faster-whisper (base/int8)")
            segments = transcribe_whisper(wav, speaker=speaker)
            for segment in segments:
                segment['source_kind'] = 'asr'
        else:
            # Captions are the source of truth, but Whisper still runs so the spoken spans the
            # OCR missed become rows instead of vanishing from the dub.
            speech: list[dict] = []
            try:
                wav = extract_audio(video_path, Path(work_dir) / "source_16k.wav" if work_dir else SOURCE_WAV)
                print(f"[transcriber] Transcribing {wav} with faster-whisper (base/int8) for context")
                speech = transcribe_whisper(wav, speaker=speaker)
            except Exception as exc:  # Whisper is supporting context; OCR alone must still dub
                print(f"[transcriber] Whisper context unavailable "
                      f"({type(exc).__name__}: {exc}); using OCR captions only")
            segments = merge_caption_and_asr_sources(captions, speech, speaker=speaker)
            kinds = Counter(str(segment.get('source_kind')) for segment in segments)
            print(f"[transcriber] Using {kinds.get('ocr', 0)} OCR caption segment(s) and "
                  f"{kinds.get('asr', 0)} ASR-only segment(s) as source text")

    if not segments:
        raise RuntimeError("No dialogue segments were produced from the input")

    save_timeline(segments, timeline_path)
    print(f"[transcriber] Wrote {len(segments)} segments to {timeline_path}")
    return segments
