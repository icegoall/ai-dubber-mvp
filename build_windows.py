"""Build a lightweight Windows onedir release with optional FFmpeg staging.

The dry-run validates the spec and data inputs without importing PyInstaller.
"""
from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

from src.app_settings import resolve_ffmpeg_binaries


ROOT = Path(__file__).resolve().parent
SPEC_PATH = ROOT / "AIDubberStudio.spec"
TEMPLATE_DIRS = ("presets", "series", "voices", "config")
EXCLUDED_MODULES = (
    "torch", "torchaudio", "torchvision", "demucs", "voxcpm",
    "onnxruntime", "rapidocr", "scipy", "matplotlib", "IPython",
    "jupyter", "ctranslate2.converters",
)
# Packages proven absent from every standalone entry point (gui, main, and all src
# pipeline modules were imported individually and none of these appeared). Excluding them
# stops PyInstaller's analysis from dragging in cv2/llvmlite/pyarrow/pandas and the
# transformers metadata chain that copy_metadata() pulls in for torch.
EXCLUDED_MODULES += (
    "cv2", "pandas", "pyarrow", "numba", "llvmlite", "sklearn",
    "transformers", "datasets", "librosa", "sympy", "networkx",
    "tensorflow", "tensorboard", "torchvision.extension",
)
EXCLUDED_PARTS = {"__pycache__", "temp", "output"}


def ensure_template_dirs() -> None:
    for relative in TEMPLATE_DIRS:
        folder = ROOT / relative
        folder.mkdir(parents=True, exist_ok=True)
        if not any(folder.iterdir()):
            (folder / ".keep").touch()


def ensure_icons() -> None:
    ico = ROOT / "assets" / "icon.ico"
    png = ROOT / "assets" / "icon.png"
    if not ico.is_file() or not png.is_file():
        from scripts.generate_icon import generate_app_icons
        generate_app_icons(ROOT / "assets")


def collect_data_manifest() -> list[tuple[Path, str]]:
    """Collect bundled package sources and starter templates, excluding secrets."""
    manifest: list[tuple[Path, str]] = []
    for relative in ("src", *TEMPLATE_DIRS, "assets"):
        base = ROOT / relative
        if not base.is_dir():
            raise FileNotFoundError(f"Required bundle folder is missing: {base}")
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(ROOT)
            if any(part in EXCLUDED_PARTS for part in rel.parts):
                continue
            if path.suffix == ".pyc" or path.name == ".env" or path.name == "settings.json":
                continue
            if path.name.endswith(".env") or path.name.startswith(".env."):
                continue
            manifest.append((path, str(rel.parent)))
    return manifest


def stage_templates_beside_exe() -> list[str]:
    """Copy the starter templates next to the executable after the build.

    When frozen, ``get_app_root()`` is ``Path(sys.executable).parent``, so the app reads
    presets/voices/series/config from beside the exe, not from ``_internal``. Packaging
    them only into ``_internal`` left the preset, voice and series libraries empty.
    ``settings.json`` is never copied so a fresh install starts unconfigured.
    """
    destination_root = ROOT / "dist" / "AIDubberStudio"
    staged: list[str] = []
    for relative in TEMPLATE_DIRS:
        source = ROOT / relative
        if not source.is_dir():
            continue
        target_dir = destination_root / relative
        target_dir.mkdir(parents=True, exist_ok=True)
        for path in sorted(source.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(source)
            if any(part in EXCLUDED_PARTS for part in rel.parts):
                continue
            if path.suffix == ".pyc" or path.name == "settings.json":
                continue
            if path.name.endswith(".env") or path.name.startswith(".env."):
                continue
            target = target_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            staged.append(str(target))
        # keep the folder present even when a template has no files yet
        if not any(target_dir.iterdir()):
            (target_dir / ".keep").touch()
    return staged


def generate_spec(manifest: list[tuple[Path, str]]) -> None:
    entry = ROOT / "gui.py"
    if not entry.is_file():
        raise FileNotFoundError(f"GUI entry point is missing: {entry}")
    missing = [str(source) for source, _ in manifest if not source.is_file()]
    if missing:
        raise FileNotFoundError("Missing bundle sources: " + ", ".join(missing))
    datas = [(str(source), destination) for source, destination in manifest]
    spec = f'''# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

ROOT = Path({str(ROOT)!r})
os.chdir(ROOT)
datas = {datas!r}
binaries = []
hiddenimports = [
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.QtSvg",
    "edge_tts",
    "httpx",
    "faster_whisper",
    "ctranslate2",
    # faster_whisper/utils.py imports huggingface_hub directly for snapshot_download,
    # so the frozen app cannot fetch Whisper models without it.
    "huggingface_hub",
]
try:
    from PyInstaller.utils.hooks import collect_all, collect_dynamic_libs

    # faster_whisper and edge_tts have no heavy dependencies, so full collection is safe
    # and keeps their assets/entry points intact.
    for package_name in ("faster_whisper", "edge_tts"):
        try:
            package_datas, package_binaries, package_hiddenimports = collect_all(package_name)
            datas += package_datas
            binaries += package_binaries
            hiddenimports += package_hiddenimports
        except Exception:
            pass

    # ctranslate2 must NOT be collected wholesale: collect_all() adds every submodule,
    # including ctranslate2.converters.*, which drags in transformers and therefore the
    # torch/torchaudio metadata chain. Real inference only touches the modules listed
    # below (measured with from ctranslate2.models import Whisper), plus the native DLLs.
    hiddenimports += [
        "ctranslate2._ext",
        "ctranslate2.extensions",
        "ctranslate2.logging",
        "ctranslate2.models",
        "ctranslate2.specs",
        "ctranslate2.version",
    ]
    try:
        binaries += collect_dynamic_libs("ctranslate2")
    except Exception:
        pass
except Exception:
    pass
excluded = {list(EXCLUDED_MODULES)!r}

a = Analysis(
    [str(ROOT / "gui.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=excluded,
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AIDubberStudio",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='assets/icon.ico',
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="AIDubberStudio",
)
'''
    SPEC_PATH.write_text(spec, encoding="utf-8")


def clean_outputs() -> None:
    for path in (ROOT / "build", ROOT / "dist" / "AIDubberStudio"):
        if path.exists():
            shutil.rmtree(path)


def stage_ffmpeg() -> list[str]:
    ffmpeg, ffprobe = resolve_ffmpeg_binaries()
    staged: list[str] = []
    destination = ROOT / "dist" / "AIDubberStudio" / "bin"
    for source, name in ((ffmpeg, "ffmpeg.exe"), (ffprobe, "ffprobe.exe")):
        path = Path(source)
        if path.is_file():
            destination.mkdir(parents=True, exist_ok=True)
            target = destination / name
            shutil.copy2(path, target)
            staged.append(str(target))
        else:
            print(f"FFmpeg tool not found as a file; skipped staging: {source}")
    return staged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Windows onedir GUI release.")
    parser.add_argument("--dry-run", action="store_true", help="Generate and validate the spec without PyInstaller.")
    parser.add_argument("--clean", action="store_true", help="Remove previous build and release outputs first.")
    parser.add_argument("--skip-ffmpeg", action="store_true", help="Do not stage FFmpeg/FFprobe beside the app.")
    args = parser.parse_args(argv)

    try:
        ensure_template_dirs()
        ensure_icons()
        manifest = collect_data_manifest()
        generate_spec(manifest)
    except (OSError, ValueError) as exc:
        print(f"Build preparation failed: {exc}", file=sys.stderr)
        return 1

    print(f"Generated: {SPEC_PATH}")
    print("Build mode: onedir, windowed; entrypoint gui.py; output dist/AIDubberStudio/")
    print(f"Bundle data files: {len(manifest)}")
    print("Excluded optional ML modules: " + ", ".join(EXCLUDED_MODULES))
    if args.dry_run:
        print("Dry run passed; PyInstaller was not required or invoked.")
        return 0

    if args.clean:
        clean_outputs()
    if importlib.util.find_spec("PyInstaller") is None:
        print("PyInstaller is not installed. Install the separate build requirements with: python -m pip install -r requirements-build.txt", file=sys.stderr)
        return 2
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm"]
    if args.clean:
        command.append("--clean")
    command.append(str(SPEC_PATH))
    result = subprocess.run(command, cwd=ROOT)
    if result.returncode:
        return result.returncode
    stage_templates_beside_exe()
    if not args.skip_ffmpeg:
        stage_ffmpeg()
    print(f"Release ready: {ROOT / 'dist' / 'AIDubberStudio'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
