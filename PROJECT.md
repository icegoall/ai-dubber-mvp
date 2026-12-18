# AI Video Dubbing CLI (v1 MVP) - Khmer

A Windows (PowerShell) Python CLI that dubs an input video into Khmer:

```
input/*.mp4 -> transcribe/parse -> translate -> TTS -> mix -> output/dubbed.mp4
```

## Strict v1 dependency rule

**Do NOT install PyTorch, Demucs, or any other heavy local ML package in v1.**
Local speech recognition is handled by `faster-whisper` (CTranslate2/ONNX
runtime, int8 CPU inference). Voice separation/source isolation is explicitly
handled by Demucs before export.

## Setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env   # then edit .env and paste your GEMINI_API_KEY
```

Requires `ffmpeg` / `ffprobe` on `PATH`.

## Usage

```powershell
# Full automatic run (optional OCR and Whisper)
python main.py --video input/clip.mp4

# Reuse an existing transcript
python main.py --video input/clip.mp4 --srt input/clip.srt

# Female default voice and resume a partial run
python main.py --video input/clip.mp4 --voice F --resume
```

Arguments:

| Flag | Default | Meaning |
| --- | --- | --- |
| `--video` | required | Input `.mp4` path |
| `--srt` | - | Existing `.srt` file; skips Whisper |
| `--voice` | `M` | Default speaker (`M`/`F`) for SRT/Whisper segments |
| `--output` | `output/dubbed.mp4` | Destination path |
| `--resume` | off | Skip stages already completed in `temp/timeline.json` |

## Architecture

```
main.py                 CLI orchestration, resume logic, verification
src/timeline.py         Shared JSON data contract (load/save/validate)
src/transcriber.py      FFmpeg audio extraction + pysrt / faster-whisper
src/translator.py       Google Gemini generateContent batch translation
src/tts_engine.py       edge-tts Khmer speech synthesis (async)
src/audio_mixer.py      ffprobe timing, atempo, adelay/amix/sidechaincompress
```

### Data flow

```
video -> temp/source_16k.wav -> timeline.json -> Khmer target_text
      -> temp/seg_NNNN.mp3 -> filter graph -> output/dubbed.mp4
```

### Translation

`src/translator.py` calls Google's Gemini Interactions or `generateContent` endpoint
with `httpx`, using the `x-goog-api-key` header. The default base URL is
`https://generativelanguage.googleapis.com/v1beta` and the default model is
`gemini-3.8-flash`. Available settings include `gemini-3.5-flash-lite`,
`gemini-3.1-flash-lite`, and `gemini-4-hydrogen`. Lines are sent in batches of
8; each line carries its slot duration in ms so Gemini keeps Khmer dialogue
concise enough to fit. Transient API errors (429/5xx, connection faults) are
retried with exponential backoff (up to six attempts for quota errors). Legacy `longcat-2.5` and
`deepseek-v4.1-flash` settings are migrated to the Gemini default when loaded.

## Fixed dubbing export

The app separates source vocals with Demucs and mixes the resulting background at 0.28
under Khmer speech at 1.8, with strong ducking. Background Volume can still be adjusted.
Install Demucs in the same Python environment as the source app with
`python -m pip install numpy demucs`. For a standalone installation, install Demucs separately
and make the `demucs` command available on PATH. The first render may download model
weights and take several minutes. If separation fails, export stops with an error.

The app blurs the Chinese caption area and centers the Khmer captions inside the blur.
Adjust the four values under **Visuals & Subtitles → Chinese Subtitle Blur Area** until
the outline covers the embedded text in your source preview. The initial area covers
the lower part of the frame. Caption placement varies by video. Older projects and presets
automatically use the fixed export style. Their timeline and supported settings still load.
The default output stays H.264/AAC at 1.0× speed.

SRT takes priority. Otherwise the app tries optional RapidOCR, uses readable Chinese
captions with Whisper context, and keeps uncovered speech. Without reliable OCR it
uses Whisper. Nearby phrases are grouped before translation. Standalone fillers keep
only the separated background. The configured Gemini model (default
`gemini-3.8-flash` where available) receives the series glossary. On quota exhaustion,
retry translation in the same workspace or use `--resume` to reuse completed rows.

Use **Ready to Render** for source counts, review flags and row errors. After TTS,
select a row and choose **Preview selected row** under Audio & Voices. The preview
includes half a second of context on each side where available. Missing or invalid
Khmer, missing speech, conflicts and lines over 1.5× block full export. Shorten
the Khmer and regenerate speech. Check speaker choices manually. Existing exports
stay in place. New versions use a separate timestamped candidate name.

The mixer borrows nearby silence, delays clips to planned starts and limits peaks
at 4× sample rate without automatic gain. FFprobe checks staged streams and duration
before publishing. Without captions or speed changes the video stream can be copied.

Implementation notes:

- `apad` (infinite) keeps the voice track alive for the whole background
  duration; without it `sidechaincompress` stops at the last clip.
- `asplit` duplicates the voice and the original audio because some FFmpeg
  builds (including the one tested here) mis-bind a fanned-out label to a
  physical input stream.

## Deviations from the original spec

1. **Translation API**: translations use Google's native Gemini REST
   `generateContent` endpoint and `GEMINI_API_KEY`; no additional SDK is
   required because the existing `httpx` dependency is used.
2. **`av` pin**: `faster-whisper 1.2.1` calls `av.open(..., metadata_errors=...)`,
   which PyAV 17+ removed. `av>=15.0.0,<17` is pinned.
3. **Final voice mix**: the spec's step 3 only ducks the background; the voice
   track must also be mixed back in, otherwise the dub is silent.

## Timeline JSON schema (`temp/timeline.json`)

A JSON array of segment objects, written atomically after each stage:

```json
[
  {
    "id": 1,
    "start_ms": 1200,
    "end_ms": 4500,
    "speaker": "M",
    "source_text": "Original dialogue line",
    "target_text": "Concise translated Khmer dialogue",
    "tts_path": "temp/seg_0001.mp3"
  }
]
```

| Field | Written by | Notes |
| --- | --- | --- |
| `id` | transcriber | 1-based, contiguous |
| `start_ms` / `end_ms` | transcriber | Source-video timeline, milliseconds |
| `speaker` | transcriber | `M` (Piseth) or `F` (Sreymom) |
| `source_text` | transcriber | Original dialogue |
| `target_text` | translator | Khmer translation (empty until translated) |
| `tts_path` | transcriber (path), tts_engine (file) | `temp/seg_{id:04d}.mp3` |

## Verification

`main.py` ends every run by compiling all modules (`py_compile`), importing
them, and running `ffprobe` over the generated audio and the output video.

## Troubleshooting

- **Whisper model download fails with HTTP 401 / "OAuth token signature
  verification failed"**: a stale token is cached in
  `%USERPROFILE%\.cache\huggingface\token`. Either delete that file or run with
  `HF_HUB_DISABLE_IMPLICIT_TOKEN=1`. The first run downloads
  `Systran/faster-whisper-base` (~140 MB) into the HuggingFace cache.
- **edge-tts `ConnectionClosedBeforeAudio`**: transient service/rate-limit
  fault; the TTS stage retries each clip up to 3 times.
- **`ffmpeg ... Unrecognized option 'filter_complex_script'`**: some Windows
  static builds lack it; the mixer detects this and falls back to
  `-filter_complex`.

## Phase 2 desktop GUI

Launch the Windows desktop application with:

```powershell
python gui.py
```

The PySide6 GUI wraps the same `src/` pipeline used by `main.py`. It provides
video and optional SRT selection, the four individual pipeline actions plus
Run All, a Qt Multimedia video preview with original/dubbed source switching,
voice and original-vocal settings, a live log, and an editable subtitle table.
Timeline edits are saved atomically to `temp/timeline.json`; Add Row, Delete
Row, and Reload from Disk provide basic recovery for edits. Per-row controls
play the generated clip and regenerate only that row's TTS.

### Desktop architecture

```
gui.py                    QApplication entrypoint and dark theme
src/ui/main_window.py      MainWindow, preview, settings, editable timeline
src/ui/workers.py         QThread worker wrapper and log/progress/error signals
src/tts_engine.py         Existing batch synthesis + single-segment GUI hook
src/transcriber.py        Existing SRT/Whisper timeline creation
src/translator.py         Gemini API batch translation integration
src/audio_mixer.py        Existing FFmpeg extraction and render/mix behavior
```

Heavy pipeline functions run on a `QThread`, and their stdout/stderr is relayed
to the GUI log. Before rendering, the preview player is stopped and its source
is cleared to release Windows file handles for `output/dubbed.mp4`.

Install the GUI dependency with `pip install -r requirements.txt`. The GUI
still requires FFmpeg/ffprobe on PATH; Whisper transcription requires the
existing faster-whisper dependency, and translation requires `GEMINI_API_KEY`.

## Phase 3 modules

`src/audio_separator.py` uses Demucs for vocal separation and caches the background
for each source file. App exports stop if separation is unavailable.
`src/video_styler.py` writes UTF-8 BOM ASS subtitles and builds cover/subtitle
video filters. `src/preflight.py` reports render readiness issues, while
`src/project_store.py` reads and writes `.dubproj.json` projects and named JSON
presets. Project data contains `video_path`, `timeline`, `separation_mode`,
`mix_config`, `subtitle_style`, and `cover_box`. Presets contain `cover_box`,
`subtitle_style`, `mix_config`, and `default_voice`. Autosave path is
`temp/autosave.dubproj.json`.

## Phase 3B audio/export options

The CLI accepts `--quality best|balanced|small`, `--bgm-volume`, `--auto-cover`,
and `--final-speed` (1.0–1.25). Exports require Demucs. The background comes from the
`no_vocals.wav` stem and the source vocal track is excluded from the mix. The internal
`keep_original` row field remains readable in saved projects and skips Khmer for that row.
The app plays the separated background throughout the video.

## Phase 3C desktop studio

The desktop right panel is organized into **Audio & Voices**, **Visuals &
Subtitles**, **Export**, and **Logs** tabs. The subtitle power bar supports
contiguous merge, midpoint split, target-text find/replace, Skip Dub, and
snapshot undo/redo. Ready to Render shows row-level preflight findings and
highlights affected rows. Project files persist pipeline settings and timeline;
reusable presets persist mix, subtitle, cover, and voice defaults.

Keyboard shortcuts: `Ctrl+S` saves the current project, `Ctrl+F` opens Find &
Replace, `Ctrl+Z` undoes, and `Ctrl+Y` redoes. When unsaved edits exist, the
GUI writes `temp/autosave.dubproj.json` every two minutes. At startup the user
can recover that snapshot; offscreen runs skip the recovery prompt.

## Phase 4 series and batch workflows

Series profiles live in `series/<slug>.series.json` and store the series name,
default preset/output folder, glossary entries, and speaker voice overrides.
The translator appends glossary instructions to its Gemini system/user prompts,
then deterministically replaces forbidden Khmer variants after translation.
Edge TTS uses per-speaker voice, pitch, and rate overrides when present.

Folder automation is available in the desktop **Automate (Batch)** dialog and
via `python main.py --batch-dir input/episodes --output-dir output/batch
[--preset NAME] [--series SLUG] [--no-skip-existing]`. Supported inputs are
MP4, MKV, and MOV. Episodes are naturally sorted and matching same-stem SRTs
are reused. Intermediate timelines, extracted audio, TTS clips, and ASS files
are isolated under `temp/batch/<episode_stem>/`; an episode failure does not
stop later episodes. Existing nonempty outputs are skipped by default.

## Phase 5A dialogue alignment and recovery

`src/vad_utils.py` converts source media to 16 kHz mono PCM and detects speech
with optional `silero_vad_lite`; the built-in PCM RMS energy detector is the
zero-dependency fallback. `src/start_time_aligner.py` proposes speech-onset
start shifts while preserving each line's existing TTS clip. `src/missed_parts.py`
finds uncovered speech regions and can slice, transcribe, translate, and merge
recovered dialogue.

The single-video CLI can opt in with `--align-start-times` and
`--fill-missed-parts`; batch mode exposes the same options. In the desktop
subtitle toolbar, **Start Time Sync** previews/apply selected timing proposals
and **Missed Parts** scans gaps, supports manual ranges, and fills checked gaps.
Both features are off by default in automated pipeline runs.

## Phase 5B screen subtitle OCR

`src/screen_reader.py` samples and crops video frames with FFmpeg, merges
consecutive OCR text into subtitle timeline segments, and can estimate a
normalized hardsub cover region. OCR is optional and runs through RapidOCR when
installed; to enable it, install `rapidocr-onnxruntime`. Without it, the GUI
reports the install command, automatic cover detection uses the default lower
subtitle band, and OCR reading reports a clear error. OCR functions can be
injected for deterministic tests and offline integrations.

Use `python main.py --read-screen --ocr-fps 2.0 --ocr-roi 0.05,0.72,0.90,0.25`
to read burned-in subtitles with Whisper context (unless an SRT was supplied).
`--auto-cover` uses the detected subtitle band for the hardsub cover box.
Batch automation exposes matching OCR and auto-cover options. The desktop
**Read Screen (OCR)** dialog previews frames, adjusts a normalized ROI, reads
and previews extracted lines, and can load them into the editable timeline.

## Phase 6 voice library and crowd voices

Reusable voice metadata and captured WAV references live in `voices/` as
`<slug>.voice.json` and `<slug>.wav`. The Audio & Voices tab offers saved
profiles, Edge-TTS/VoxCPM2 engine selection, and the Capture / Manage Voices
dialog. The sampler extracts 1–15 second, mono 24 kHz references with optional
denoise and silence trimming. Per-segment `voice_profile` and `crowd_config`
fields route synthesis independently.

VoxCPM2 is optional: install the `voxcpm` package and `soundfile` to enable local
reference-only cloning, transcript-conditioned continuation, and style-prompt
Voice Design. When it is absent the engine logs a warning and falls back to
Edge-TTS; no model weights are downloaded by setup or tests. The Voice Profile
Sampler also supports Edge voice, pitch, and rate values.

The Subtitle Power-Tools **Crowd Voice** dialog creates layered stereo crowd
clips using FFmpeg DSP (deterministic timing/pitch spread, panning, depth, mix,
and limiting). CLI controls are `--tts-engine edge-tts|voxcpm2` and
`--voice-profile PROFILE_ID`.

## Phase 7 settings and diagnostics

The desktop **Settings** dialog stores writable app preferences in
`config/settings.json`: Gemini API key, Gemini base URL, translation model,
Khmer font, optional FFmpeg/FFprobe paths, Low-Spec Smooth Mode, and the
two-minute autosave toggle. An empty saved API key falls back to
`GEMINI_API_KEY` in the environment or the project `.env` file. Keep `.env` and
`config/settings.json` private; neither is included in the release bundle.

The **Hardware & Engines** tab reports operating system, CPU/RAM, available
NVIDIA GPU/VRAM, FFmpeg/FFprobe status, and optional engine availability. Its
Smart Tier suggestion recommends a separation mode, Whisper size, and whether
to enable Low-Spec Smooth Mode. It copies a plain text diagnostics report to
the clipboard. The GUI applies saved autosave, font, and low-spec preferences
on startup; settings changes are applied immediately.

## Windows `--onedir` release packaging

Build dependencies are intentionally separate from runtime dependencies. On a
Windows build machine, install them only when preparing a release:

```powershell
python -m pip install -r requirements-build.txt
python build_windows.py --dry-run --skip-ffmpeg
python build_windows.py --clean
```

The dry run writes and validates `AIDubberStudio.spec` without importing or
installing PyInstaller. A release uses PyInstaller `--onedir` with a windowed
GUI entrypoint (`gui.py`), bundles the Python package and starter template
folders, and excludes optional heavyweight ML engines such as PyTorch, Demucs,
ONNX Runtime, and VoxCPM. It never bundles `.env`, `config/settings.json`,
`temp/`, or `output/`. By default, detected FFmpeg and FFprobe executables are
copied to `dist/AIDubberStudio/bin/`; `--skip-ffmpeg` leaves them external and
the app then checks configured paths and system `PATH`. Frozen builds keep
writable settings/projects under the executable folder and read bundled
resources from PyInstaller's resource directory. Optional ML engines are
excluded from the frozen release; use a source checkout with those packages
installed when local ML features are needed. They are not needed for the core
GUI or Gemini/Edge-TTS workflow.

`scripts/generate_icon.py` draws the studio badge with PySide6 and creates
`assets/icon.png` plus a PNG-compressed multi-size Windows `assets/icon.ico`
(16, 32, 48, 64, 128, and 256 pixels). The GUI window and taskbar, PyInstaller
executable, and installer all use this icon. The build script regenerates the
assets if either icon file is missing.

After building the onedir distribution, install Inno Setup 6 and compile
`installer.iss` to create `installer_out/Setup_AIDubberStudio_v1.0.0.exe`.
The installer is per-user under `%LOCALAPPDATA%\Programs\AIDubberStudio`,
creates Start Menu and optional desktop shortcuts, preserves user project and
settings data on uninstall, and removes the temporary working directory.

### One-command release automation

Use `release.ps1` as the primary release workflow from PowerShell:

```powershell
.\release.ps1
```

By default it compiles the Python sources, runs the offscreen test suite, builds
the PyInstaller onedir distribution, removes accidental working data, creates
a versioned portable ZIP, compiles the Inno Setup installer when `ISCC.exe` is
available, and prints artifact sizes and SHA-256 checksums. `-Version`,
`-SkipTests`, and `-DryRun` control version naming, the test gate, and build-plan
validation. Dry run needs neither PyInstaller nor Inno Setup. A regular release
requires PyInstaller; missing Inno Setup only skips the installer, leaving the
portable ZIP available.
