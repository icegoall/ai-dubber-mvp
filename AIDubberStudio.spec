# -*- mode: python ; coding: utf-8 -*-
import os
from pathlib import Path

ROOT = Path('D:\\Downloads\\ai-dubber-mvp')
os.chdir(ROOT)
datas = [('D:\\Downloads\\ai-dubber-mvp\\src\\__init__.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\app_settings.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\atomic_io.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\audio_mixer.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\audio_separator.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\batch_runner.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\crowd_voice.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\diagnostics.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\khmer_normalizer.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\missed_parts.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\preflight.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\proc.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\project_store.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\recent_files.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\screen_reader.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\series_profile.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\session_guard.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\session_store.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\settings_search.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\start_time_aligner.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\tab_manager.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\timeline.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\transcriber.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\translator.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\tts_engine.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\__init__.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\batch_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\crowd_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\icons.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\main_window.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\missed_parts_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\preset_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\read_screen_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\series_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\settings_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\sync_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\tabs_mixin.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\theme.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\voice_sampler_dialog.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\ui\\workers.py', 'src\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\src\\vad_utils.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\video_styler.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\voice_profiles.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\voxcpm_engine.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\watchdog.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\src\\workspace.py', 'src'), ('D:\\Downloads\\ai-dubber-mvp\\presets\\.keep', 'presets'), ('D:\\Downloads\\ai-dubber-mvp\\series\\.keep', 'series'), ('D:\\Downloads\\ai-dubber-mvp\\voices\\.keep', 'voices'), ('D:\\Downloads\\ai-dubber-mvp\\config\\.keep', 'config'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\icon.ico', 'assets'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\icon.png', 'assets'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\ui\\check.svg', 'assets\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\ui\\chevron-down.svg', 'assets\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\ui\\chevron-up.svg', 'assets\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\ui\\close.svg', 'assets\\ui'), ('D:\\Downloads\\ai-dubber-mvp\\assets\\ui\\radio-dot.svg', 'assets\\ui')]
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
excluded = ['torch', 'torchaudio', 'torchvision', 'demucs', 'voxcpm', 'onnxruntime', 'rapidocr', 'scipy', 'matplotlib', 'IPython', 'jupyter', 'ctranslate2.converters', 'cv2', 'pandas', 'pyarrow', 'numba', 'llvmlite', 'sklearn', 'transformers', 'datasets', 'librosa', 'sympy', 'networkx', 'tensorflow', 'tensorboard', 'torchvision.extension']

a = Analysis(
    [str(ROOT / "gui.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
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
