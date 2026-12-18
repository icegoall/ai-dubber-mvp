"""One timing and validation pass for the checklist and every export."""
from collections import Counter
from pathlib import Path

from .audio_mixer import plan_render_slots, probe_duration
from .khmer_normalizer import khmer_problems
from .translator import is_standalone_interjection, is_numeric_noise


def source_counts(rows):
    counts = Counter(kind for row in rows for kind in
                     str(row.get("source_kind", "unknown")).upper().split("+"))
    return " · ".join(f"{key} {counts[key]}" for key in ("OCR", "ASR", "SRT", "UNKNOWN"))


def prepare_render(timeline, duration, max_speed=1.5, final_speed=1.0):
    rows = [dict(row) for row in timeline]
    issues = []
    lengths = {}

    def add(rid, message, severity="error"):
        issues.append(dict(severity=severity, row_id=rid, message=message))

    if not rows:
        add(None, "Timeline is empty")
    previous = None
    for row in sorted(rows, key=lambda r: int(r.get("start_ms", 0))):
        rid = row.get("id")
        source = str(row.get("source_text") or "")
        if is_standalone_interjection(source) or is_numeric_noise(source):
            row.update(keep_original=True, target_text="")
        if row.get("needs_review") or row.get("manual_review") or row.get("speaker_uncertain"):
            add(rid, "Manual review requested", "warning")
        if row.get("keep_original"):
            continue
        start, end = int(row.get("start_ms", 0)), int(row.get("end_ms", 0))
        if start < 0 or end <= start or (duration and start >= duration * 1000):
            add(rid, "Invalid timing")
        if previous and start < int(previous["end_ms"]):
            add(rid, f"Overlaps row {previous.get('id')}")
        previous = row
        problems = khmer_problems(row.get("target_text"))
        if problems:
            add(rid, "Empty or invalid Khmer: " + ", ".join(problems))
        if row.get("tts_error"):
            add(rid, "Previous synthesis failed. Regenerate the clip.")
        clip = row.get("tts_path")
        try:
            if not clip or not Path(clip).is_file() or not Path(clip).stat().st_size:
                add(rid, "TTS clip is missing or empty")
            elif clip not in lengths:
                lengths[clip] = probe_duration(clip)
                if not 0 < lengths[clip] < float("inf"):
                    raise ValueError()
        except (ValueError, RuntimeError, OSError):
            add(rid, "Unreadable TTS clip")
            lengths[clip] = 0

    limit = min(float(max_speed), 1.5) / float(final_speed)
    for rid in plan_render_slots(rows, duration, lambda p: lengths.get(p, 0), limit):
        add(rid, f"TTS exceeds {limit:g}x speed before final playback. Shorten the Khmer text.")
    report = ["Render check · " + source_counts(rows)]
    report.extend(f"Row {i['row_id']} ({i['severity']}): {i['message']}" for i in issues)
    return rows, issues, "\n".join(report)


def check_ready_to_render(timeline, video_path, max_tts_speed=1.5, final_speed=1.0):
    duration = None
    try:
        if Path(video_path).is_file():
            duration = probe_duration(video_path)
    except (RuntimeError, OSError, ValueError):
        pass
    _, issues, _ = prepare_render(timeline, duration, max_tts_speed, final_speed)
    if not duration:
        issues.insert(0, dict(severity="error", row_id=None, message="Video file is missing" if not Path(video_path).is_file() else "Unreadable video"))
    return issues
