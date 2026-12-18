from __future__ import annotations

import contextlib
import io
import inspect
import time
import traceback
import threading
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QThread, Signal


def accepts_keyword(func: Callable[..., Any], name: str) -> bool | None:
    """Whether ``func`` can take keyword ``name``; None when its signature is unreadable."""
    try:
        parameters = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return None
    if name in parameters:
        return True
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return True
    return False


def call_with_optional_kwargs(func: Callable[..., Any], *args: Any,
                              optional: dict[str, Any] | None = None, **kwargs: Any):
    """Call ``func`` with optional keywords only when its signature can accept them.

    ``src.translator`` and ``src.transcriber`` are edited by separate lanes, so a stage that
    has not gained a new keyword yet must still run. When the signature cannot be inspected
    (a C wrapper or a decorator hiding ``__wrapped__``) the keywords are tried once and then
    dropped on TypeError, which is the only way to stay compatible.
    """
    extra = dict(optional or {})
    unreadable = False
    for name in list(extra):
        support = accepts_keyword(func, name)
        if support is False:
            extra.pop(name)
        elif support is None:
            unreadable = True
    try:
        return func(*args, **kwargs, **extra)
    except TypeError:
        if not (unreadable and extra):
            raise
        print(f"[pipeline] {getattr(func, '__name__', func)} does not accept "
              f"{sorted(extra)}; retrying without it")
        return func(*args, **kwargs)


class _Stream(io.TextIOBase):
    def __init__(self, emit: Callable[[str], None]):
        self.emit = emit
        self.buffer = ""

    def write(self, value: str) -> int:
        self.buffer += value
        while "\n" in self.buffer:
            line, self.buffer = self.buffer.split("\n", 1)
            if line.strip():
                self.emit(line.rstrip())
        return len(value)

    def flush(self) -> None:
        if self.buffer.strip():
            self.emit(self.buffer.rstrip())
        self.buffer = ""


class PipelineWorker(QObject):
    log = Signal(str)
    progress = Signal(int)
    finished = Signal(object)
    error = Signal(str)

    def __init__(self, action: str, *, video: str = "", srt: str = "", voice: str = "M",
                 segments: list[dict[str, Any]] | None = None, keep_original: bool = True,
                 mix_config: Any = None, separation_mode: str = "center_cancel",
                 burn_subs: bool = True, subtitle_style: dict | None = None,
                 cover_box: dict | None = None, cover_mode: str = "solid",
                 output_path: str = "output/dubbed.mp4", cover_color: str = "black",
                 cover_opacity: float = 1.0, series_profile: dict | None = None,
                 tts_engine: str = "edge-tts", voice_profile_id: str | None = None,
                 preview_id=None, max_tts_speed=1.5, work_dir: str = "temp", timeline_path: str = "temp/timeline.json"):
        super().__init__()
        self.preview_id = preview_id
        self.max_tts_speed = max_tts_speed
        # Cooperative cancellation: the UI thread sets this, the worker checks it between stages.
        self._cancel = threading.Event()
        self.action, self.video, self.srt = action, video, srt
        self.voice, self.segments = voice, segments or []
        self.keep_original = keep_original
        self.mix_config, self.separation_mode = mix_config, separation_mode
        self.burn_subs, self.subtitle_style = burn_subs, subtitle_style or {}
        self.cover_box, self.cover_mode, self.output_path = cover_box or {}, cover_mode, output_path
        self.cover_color, self.cover_opacity = cover_color, cover_opacity
        self.series_profile=series_profile
        self.tts_engine,self.voice_profile_id=tts_engine,voice_profile_id
        self.work_dir,self.timeline_path=work_dir,timeline_path

    @property
    def translation_checkpoint(self) -> str:
        """Per-workspace translation resume file, so a retry does not redo finished batches."""
        return str(Path(self.work_dir) / "translation_checkpoint.json")

    @property
    def subtitle_path(self) -> str:
        """The ASS written by the render lands in this tab's workspace, next to its timeline."""
        return str(Path(self.work_dir) / "subtitles.ass")

    # ---- cooperative cancellation ---------------------------------------------------------------
    def cancel(self) -> None:
        """Ask the job to stop at the next stage boundary. Never blocks and never kills the thread."""
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def _raise_if_cancelled(self, stage: str) -> None:
        if self._cancel.is_set():
            raise InterruptedError(f"Cancelled before {stage}")

    @staticmethod
    def _require_khmer_targets(segments: list[dict[str, Any]], stage: str) -> None:
        from src.khmer_normalizer import khmer_problems

        invalid = []
        for segment in segments:
            if segment.get("keep_original"):
                continue
            problems = khmer_problems(segment.get("target_text", ""))
            if problems:
                invalid.append((segment.get("id", "?"), "; ".join(problems[:2])))
        if invalid:
            sample = ", ".join(f"{row_id} ({reason})" for row_id, reason in invalid[:12])
            suffix = "…" if len(invalid) > 12 else ""
            raise RuntimeError(
                f"Auto-Dub stopped during {stage}: {len(invalid)} row(s) do not have valid Khmer text "
                f"(IDs: {sample}{suffix}). Review or translate those rows, then run Auto-Dub All again."
            )

    def _require_speech_files(self) -> None:
        missing = []
        for segment in self.segments:
            if segment.get("keep_original"):
                continue
            clip = Path(segment.get("tts_path") or "")
            if not clip.is_absolute():
                clip = Path.cwd() / clip
            if not clip.is_file() or clip.stat().st_size == 0:
                missing.append(segment.get("id", "?"))
        if missing:
            preview = ", ".join(str(row_id) for row_id in missing[:20])
            suffix = "…" if len(missing) > 20 else ""
            raise RuntimeError(
                f"Auto-Dub stopped before rendering: Khmer speech clips are missing for {len(missing)} row(s) "
                f"(IDs: {preview}{suffix}). Retry Generate TTS after the voice service is available."
            )

    def run(self) -> None:
        stream = _Stream(self.log.emit)
        try:
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                result = self._execute()
            stream.flush()
            self.progress.emit(100)
            self._settled = True
            self.finished.emit(result)
        except Exception as exc:
            stream.flush()
            # Full traceback goes to the Logs tab; the dialog shows only the reason.
            self.log.emit(traceback.format_exc())
            self._settled = True
            self.error.emit(str(exc) or type(exc).__name__)
        finally:
            # Slots may be bound to objects owned by the UI thread. Drop them before this worker
            # thread finishes, so no signal is emitted into a half-torn-down receiver.
            try:
                self.disconnect()
            except Exception:
                pass

    def _execute(self) -> Any:
        from src.timeline import load_timeline, save_timeline
        if self.action == "check":
            from src.preflight import check_ready_to_render
            return {"issues": check_ready_to_render(self.segments, self.video,
                    max_tts_speed=self.max_tts_speed, final_speed=getattr(self.mix_config,"final_speed",1.0))}
        if self.action in ("transcribe", "run_all"):
            self._raise_if_cancelled("transcription")
            from src.voxcpm_engine import unload_model
            unload_model()
            from src.transcriber import build_timeline
            if not self.video:
                raise RuntimeError("Load a video before transcribing")
            # OCR captions stay preferred over ASR, and work_dir lets the caption pass keep its
            # cache next to this tab's timeline. The merge behaviour is still landing in
            # src.transcriber, so prefer_captions is only passed when it is accepted.
            segments = call_with_optional_kwargs(
                build_timeline, self.video, srt_path=self.srt or None, speaker=self.voice,
                timeline_path=self.timeline_path, work_dir=self.work_dir,
                optional={"prefer_captions": True})
            from src.translator import group_dialogue_segments
            segments = group_dialogue_segments(segments)
            from src.workspace import Workspace
            Workspace(Path.cwd(), self.work_dir).retarget(segments)
            save_timeline(segments, self.timeline_path)
            self.progress.emit(25 if self.action == "run_all" else 100)
            if self.action == "transcribe": return segments
            self.segments = segments
        if self.action in ("translate", "run_all"):
            self._raise_if_cancelled("translation")
            from src.translator import translate_segments
            self.segments = self.segments or load_timeline(self.timeline_path)
            # The checkpoint makes a re-run resume instead of paying for every batch again.
            # An older translate_segments without the keyword still gets called.
            call_with_optional_kwargs(
                translate_segments, self.segments, series_profile=self.series_profile,
                optional={"checkpoint_path": self.translation_checkpoint})
            save_timeline(self.segments, self.timeline_path)
            if self.action == "run_all":
                self._require_khmer_targets(self.segments, "translation")
            self.progress.emit(55 if self.action == "run_all" else 100)
            if self.action == "translate": return self.segments
        if self.action in ("tts", "run_all"):
            self._raise_if_cancelled("speech synthesis")
            from src.tts_engine import synthesize
            self.segments = self.segments or load_timeline(self.timeline_path)
            if self.action == "tts":
                self._require_khmer_targets(self.segments, "speech synthesis")
            synthesize(self.segments,concurrency=1,voice_overrides=(self.series_profile or {}).get('voice_overrides'),tts_engine=self.tts_engine,voice_profile_id=self.voice_profile_id,strict=True)
            self._require_speech_files()
            save_timeline(self.segments, self.timeline_path)
            self.progress.emit(80 if self.action == "run_all" else 100)
            if self.action == "tts": return self.segments
        if self.action == "regen":
            self._raise_if_cancelled("speech synthesis")
            self._require_khmer_targets(self.segments, "single-row speech synthesis")
            from src.tts_engine import generate_single_segment
            return generate_single_segment(self.segments[0],(self.series_profile or {}).get('voice_overrides'),self.tts_engine,self.voice_profile_id)
        if self.action in ("render", "run_all"):
            self._raise_if_cancelled("rendering")
            from src.voxcpm_engine import unload_model
            unload_model()
            from src.audio_mixer import extract_original_audio, mix
            from src.timeline import load_timeline
            self.segments = self.segments or load_timeline(self.timeline_path)
            if not self.video: raise RuntimeError("Load a video before rendering")
            original = (self.video if self.preview_id is not None or self.separation_mode == 'background_only' else
                        extract_original_audio(self.video, Path(self.work_dir) / "original_audio.wav"))
            from src.audio_mixer import MixConfig
            result = mix(self.video, self.segments, output_path=self.output_path,
                         keep_original_vocals=self.keep_original, original_wav=original,
                         config=self.mix_config or MixConfig(), separation_mode=self.separation_mode,
                         burn_subs=self.burn_subs, subtitle_style=self.subtitle_style,
                         cover_box=self.cover_box, cover_mode=self.cover_mode,
                         cover_color=self.cover_color, cover_opacity=self.cover_opacity,
                         work_dir=self.work_dir, subtitle_path=self.subtitle_path, **({"preview_id":self.preview_id} if self.preview_id is not None else {}))
            return str(result)
        return self.segments


class WorkerHandle:
    """Owns a QThread and worker until the job completes."""

    # Cooperative stop is tried first; the thread is only terminated if it ignores the request.
    COOPERATIVE_WAIT_MS = 2000

    def __init__(self, action: str, **kwargs: Any):
        self.thread = QThread()
        self.worker = PipelineWorker(action, **kwargs)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.finished.connect(self.thread.quit)
        self.worker.error.connect(self.thread.quit)
        self.thread.finished.connect(self.worker.deleteLater)
        self.cancelled = False
        self.thread.start()

    def cancel(self) -> None:
        """Ask the worker to stop at its next stage boundary, then bound how long we wait."""
        self.cancelled = True
        self.worker.cancel()

    def stop_thread(self) -> None:
        """Ask the job to stop and give it a bounded chance to unwind.

        This is deliberately non-destructive. A cooperative stop ends the thread's event loop;
        ``QThread.wait()`` does not return for that case until the UI thread's event loop has
        processed the deferred deletion, and a blocking caller may have no event loop at all
        (offscreen tests, scripted close). Terminating here would kill a job that is already
        stopping, so we poll ``isRunning()`` for the budget and return.
        """
        thread = self.thread
        if thread is None:
            return
        if thread.isRunning():
            try:
                self.worker.cancel()
            except Exception:
                pass
            deadline = time.monotonic() + self.COOPERATIVE_WAIT_MS / 1000.0
            while time.monotonic() < deadline and thread.isRunning():
                time.sleep(0.02)

    def terminate(self) -> None:
        """Last-resort stop for a job that ignored the cooperative request.

        Non-blocking and never called implicitly: the caller has already given the job a bounded
        chance to stop cooperatively. It deliberately does not wait, because joining a thread
        that is being terminated is exactly the case that can crash the process.
        """
        thread = self.thread
        if thread is None or not thread.isRunning():
            return
        try:
            thread.terminate()
        except Exception:
            pass


class BatchWorker(QObject):
    status=Signal(str,str,str)
    log=Signal(str)
    progress=Signal(int,int)
    finished=Signal(object)
    error=Signal(str)
    def __init__(self,**kwargs):
        super().__init__(); self.kwargs=kwargs; self.cancel_event=threading.Event()
    def cancel(self): self.cancel_event.set()
    def run(self):
        try:
            from src.batch_runner import run_batch
            results=run_batch(**self.kwargs,cancel_event=self.cancel_event,
                on_episode_status=self.status.emit,on_log=self.log.emit)
            self.finished.emit(results)
        except Exception as exc:self.error.emit(str(exc))

class ReadScreenWorker(QObject):
    progress=Signal(int); finished=Signal(object); error=Signal(str)
    def __init__(self,video,work_dir,**kwargs):super().__init__();self.video=video;self.work_dir=work_dir;self.kwargs=kwargs
    def run(self):
        try:
            from src.screen_reader import read_screen_subtitles
            from src.transcriber import with_speech_context
            from src.translator import group_dialogue_segments, translate_segments
            options = dict(self.kwargs)
            translate = options.pop("translate", False)
            result = read_screen_subtitles(self.video, self.work_dir,
                on_progress=lambda done,total:self.progress.emit(int(done*100/max(1,total))), **options)
            rows = with_speech_context(self.video, result["segments"], Path(self.work_dir)/"source_16k.wav")
            result["segments"] = group_dialogue_segments(rows)
            if translate and result["segments"]:
                translate_segments(result["segments"], series_profile=options.get("series_profile"),
                                   checkpoint_path=Path(self.work_dir)/"translation_checkpoint.json")
            self.finished.emit(result)
        except Exception as exc:self.error.emit(str(exc))
