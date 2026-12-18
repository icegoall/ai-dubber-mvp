# AI Dubber Studio

AI Dubber Studio turns a video or subtitle file into a Khmer-dubbed video. Use
the PySide6 desktop app for editing and preview, or the Python CLI for scripted
and unattended runs. The same `src/` pipeline powers both entry points.

## Features

- Transcribe speech with `faster-whisper`, or import an existing SRT.
- Translate dialogue into Khmer through Google's Gemini `generateContent` API.
  Series Profiles provide consistent glossaries, forbidden spelling variants,
  output-folder defaults, and voice overrides.
- Synthesize Khmer speech with Edge TTS voices `km-KH-PisethNeural` and
  `km-KH-SreymomNeural`. Optional VoxCPM2 support adds reference-based voice
  cloning and style-prompt Voice Design.
- Mix layered multi-voice Crowd DSP clips with timing, pitch, panning, and depth
  controls.
- Remove source vocals with Demucs and place Khmer subtitles over blurred Chinese captions.
- Align starts to speech with VAD, find and repair missed dialogue gaps, and
  read hardcoded subtitles with optional RapidOCR.
- Process episode folders in unattended batch runs, reusing same-stem SRTs and
  optionally applying a saved series profile or preset.

## Requirements and installation

For source use, install on Windows 10 or 11 with Python 3.11 or newer. FFmpeg
and FFprobe must be available on `PATH`, or their executable paths can be set in
the app's Settings dialog. Translation needs a Google Gemini API key. The app does not
install optional ML engines or their model weights as part of the base setup.

In PowerShell, from the project folder:

```powershell
python -m venv .venv
\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Edit .env and replace the placeholder with your Gemini API key.
```

Start the desktop app or inspect the CLI options:

```powershell
python gui.py
python main.py --help
```

The first `faster-whisper` transcription may download its selected Whisper
model. Translation and Edge TTS require network access. SRT-based runs skip
speech transcription.

## Optional local AI engines

These packages are optional and are not installed by `requirements.txt`. Install
only the features you plan to use, preferably in a separate environment first.

| Feature | Install command | Notes |
| --- | --- | --- |
| Hardcoded-subtitle OCR | `python -m pip install rapidocr-onnxruntime` | The GUI and CLI report a clear message when RapidOCR is unavailable. OCR can use CPU; frame sampling and recognition time depend on video length and resolution. |
| Alternate RapidOCR + ONNX Runtime packages | `python -m pip install rapidocr onnxruntime` | Use this combination when using the standalone `rapidocr` distribution. |
| Neural speech activity detection | `python -m pip install silero-vad-lite` | The built-in energy VAD remains available when this package is absent. A CPU is sufficient for short clips. |
| Demucs vocal/BGM separation | `python -m pip install numpy demucs` | Demucs brings a heavier ML stack and may download model weights on first use. A compatible NVIDIA GPU is recommended; CPU separation can be slow. Required for background-only export. |
| VoxCPM2 cloning and Voice Design | `python -m pip install voxcpm soundfile` | A CUDA-enabled NVIDIA GPU with at least 8 GB VRAM is recommended. Model weights are fetched when the engine loads; the app falls back to Edge TTS if VoxCPM2 is unavailable. |

Installing these packages can add substantial dependencies, especially Demucs
and VoxCPM2. The standalone Windows release intentionally excludes optional ML
packages; use the source environment to run those integrations.

## Configuration and API keys

Open **Settings** in the desktop app to set the Gemini API key, Gemini base URL,
translation model, default Khmer font, FFmpeg/FFprobe locations, Low-Spec Smooth
Mode, and two-minute autosave. Available models include `gemini-3.8-flash` (default), `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, and `gemini-4-hydrogen`. Settings are
saved in `config/settings.json` beside the source project or installed
application.

If the saved API key is empty, the app checks the `GEMINI_API_KEY` environment
variable and then the root `.env` file. Keep `.env` and
`config/settings.json` private. The repository ignores both. You can also use
the **Test API Connection** button in Settings before translating.

The **Hardware & Engines (Smart GPU)** tab reports CPU, RAM, NVIDIA GPU/VRAM,
FFmpeg status, and whether optional engines are installed. Its tier guidance
suggests a Whisper size, separation mode, and Low-Spec setting. **Copy Report**
places a diagnostics summary on the clipboard.

FFmpeg lookup order is: configured executable path, app or bundled `bin/`
folder, then system `PATH`. The source tree needs FFmpeg/FFprobe on `PATH` unless
paths are configured. The Windows release build stages both executables by
default; pass `--skip-ffmpeg` to keep them external.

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

## Workflows

### Single-video dubbing and editing

1. In `python gui.py`, choose **Load Video** and optionally **Import SRT**.
2. Run **1. Transcribe** when no SRT is supplied, then **2. Translate** and
   **3. Generate TTS**. **Run All** runs the pipeline stages together.
3. Review the subtitle table. Edit start/end times, speaker, source text, and
   Khmer translation. Use **Merge Selected**, **Split Row**, Find & Replace,
   **Skip Dub**, and Undo/Redo to repair lines. **Ready to Render** runs the
   preflight checks and points out invalid timings or missing audio clips.
4. Adjust the Chinese caption blur area if needed, then choose **4. Render MP4**.

The default voices are **Male - Piseth** and **Female - Sreymom**. You can tune
background and voice levels, select export quality, and change playback speed in the GUI. Edits are saved to
`temp/timeline.json`; unsaved project edits can be autosaved every two minutes.

Equivalent CLI examples:

```powershell
# Transcribe, translate, synthesize, and render.
python main.py --video input\clip.mp4

# Reuse an SRT, choose the female voice, and burn Khmer subtitles.
python main.py --video input\clip.mp4 --srt input\clip.srt --voice F

# Let OCR suggest the blur area.
python main.py --video input\clip.mp4 --auto-cover
```

### Read hardcoded subtitles and auto-cover

Use **Read Screen (OCR)** to preview frames, adjust the crop region, and read
the visible hardcoded text. If translation is enabled, the detected lines can
be translated and loaded into the timeline. **Auto-Cover Original Hardsubs**
uses the detected area for the cover box; adjust its position and size before
rendering. RapidOCR is optional.

CLI equivalent:

```powershell
python main.py --video input\clip.mp4 --read-screen --ocr-fps 2.0 `
  --ocr-roi 0.05,0.72,0.90,0.25 --auto-cover
```

### Start-time sync and missed-parts recovery

**Start Time Sync** uses VAD to suggest subtitle start shifts toward detected
speech onsets. **Missed Parts** finds uncovered speech regions and can add
recovered dialogue for review. You can preview and apply proposals in the GUI.
The CLI options are opt-in:

```powershell
python main.py --video input\clip.mp4 --align-start-times --fill-missed-parts
```

The built-in energy detector is the fallback; install `silero-vad-lite` to use
the optional neural VAD backend.

### Voice profiles, VoxCPM2, and Crowd Voice

Open **Capture / Manage Voices** to sample a short source-audio range and save a
voice profile. Profiles can store Edge voice, pitch, and rate settings or a WAV
reference for VoxCPM2. Select VoxCPM2 in **Audio & Voices** to use reference
cloning or style-prompt Voice Design when its optional dependencies and model
are available.

The **Crowd Voice** tool creates a layered group delivery from multiple takes.
It controls voice count, timing spread, pitch spread, panning, and depth. The
output can be assigned to a subtitle row and rendered with the rest of the
dialogue.

### Series glossaries and batch folders

Create a profile with **Series Glossary**. Add source terms, preferred Khmer
spellings, forbidden variants, notes, and per-speaker voice overrides. The
translator adds glossary guidance and applies deterministic spelling cleanup.
Series profiles live in `series/` and can be reused across episodes.

Open **Automate (Batch)**, select an input folder, output folder, optional
preset/series, and any OCR or recovery options. Episodes are naturally sorted;
matching same-stem SRT files are reused. Existing nonempty outputs are skipped
by default and an episode failure does not stop the rest of the batch.

CLI example:

```powershell
python main.py --batch-dir input\episodes --output-dir output\batch `
  --series my_series --skip-existing
```

## Windows standalone release and installer

The primary one-command release workflow is `release.ps1`. From the project
folder it runs compilation and the full offscreen test suite, builds the
PyInstaller onedir app, strips local working data, creates the portable ZIP,
compiles the Inno Setup installer when available, and prints artifact sizes and
SHA-256 checksums:

```powershell
.\release.ps1
```

Use `-Version` to name a versioned release, `-SkipTests` only when you have
already run the test gate, and `-DryRun` to validate the release stages and the
generated spec without compiling binaries. Dry run does not require PyInstaller
or Inno Setup:

```powershell
.\release.ps1 -Version 1.2.0
.\release.ps1 -SkipTests
.\release.ps1 -DryRun -SkipTests
```

The regular release run requires PyInstaller in the selected Python environment.
If it is missing, the script exits with an install instruction. If Inno Setup 6
is missing, it still creates the portable ZIP and reports how to install the
compiler. Both cases are reported explicitly.

For manual or lower-level builds, the release uses PyInstaller in onedir/windowed
mode and keeps build-only requirements separate from runtime requirements. In
PowerShell:

```powershell
python -m pip install -r requirements-build.txt
python build_windows.py --dry-run --skip-ffmpeg
python build_windows.py --clean
```

The dry run regenerates `AIDubberStudio.spec` and validates the package plan
without requiring PyInstaller. A real build writes
`dist\AIDubberStudio\AIDubberStudio.exe`; FFmpeg/FFprobe are staged in its
`bin\` folder unless `--skip-ffmpeg` is used. The build excludes optional heavy
ML engines, `.env`, `config/settings.json`, and working `temp/` and `output/`
files. The custom multi-size icon is generated by `scripts/generate_icon.py`
and stored as `assets/icon.ico` and `assets/icon.png`.

To compile `installer.iss` manually after the PyInstaller build, install
[Inno Setup 6](https://jrsoftware.org/isinfo.php) and run:

```powershell
$innoCompiler = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'
& $innoCompiler installer.iss
```

This produces `installer_out\Setup_AIDubberStudio_v1.0.0.exe`. The installer
installs per-user under `%LOCALAPPDATA%\Programs\AIDubberStudio`, creates a
Start Menu shortcut and an optional desktop shortcut, and offers to launch the
app when setup finishes.

## Project layout

```text
gui.py                    PySide6 desktop entry point
main.py                   CLI entry point
src/                      Shared transcription, translation, TTS and render pipeline
src/ui/                   Desktop UI, dialogs and workers
scripts/generate_icon.py  Custom PNG and Windows ICO generator
assets/                   Application icon assets
tests/                    Phase and release-packaging tests
build_windows.py          PyInstaller onedir build helper
installer.iss             Inno Setup 6 per-user installer
```

Run the full offscreen test suite from the project directory with:

```powershell
$env:QT_QPA_PLATFORM = 'offscreen'
python -m unittest discover -s tests -v
```
