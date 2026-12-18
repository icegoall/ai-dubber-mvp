"""Packaging regression tests for the lightweight standalone release.

These lock in the Phase B decisions so the heavy ML contamination cannot silently return:

* the exclusion list stays in force,
* ctranslate2 is collected precisely instead of via collect_all(),
* no build rule pulls torch/transformers metadata back in,
* the frozen tree (when present) contains no torch/CUDA payload and keeps the runtime
  libraries faster-whisper and ctranslate2 actually need.
"""
from __future__ import annotations

import ast
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist" / "AIDubberStudio"
INTERNAL = DIST / "_internal"

# Packages that must never be bundled by the lightweight release.
MUST_BE_EXCLUDED = (
    "torch", "torchaudio", "torchvision", "demucs", "voxcpm",
    "transformers", "datasets", "sklearn", "librosa", "cv2",
    "pandas", "pyarrow", "numba", "llvmlite", "onnxruntime",
    "rapidocr", "matplotlib", "scipy",
)

# Runtime libraries the standalone genuinely needs.
REQUIRED_RUNTIME = (
    "_internal/ctranslate2/ctranslate2.dll",
    "_internal/ctranslate2/_ext.cp312-win_amd64.pyd",
    "_internal/faster_whisper",
    "_internal/PySide6",
    "AIDubberStudio.exe",
)

# Pure-Python packages live inside PYZ.pyz, so they are checked there, not on disk.
REQUIRED_IN_PYZ = ("huggingface_hub", "faster_whisper", "ctranslate2", "edge_tts")
FORBIDDEN_IN_PYZ = ("torch", "transformers", "cv2", "pyarrow", "llvmlite",
                    "sklearn", "pandas", "numba", "datasets", "librosa")


def _pyz_modules() -> list[str]:
    """Return the module table of PYZ.pyz embedded in the frozen exe."""
    import tempfile

    from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader

    reader = CArchiveReader(str(DIST / "AIDubberStudio.exe"))
    payload = reader.extract("PYZ.pyz")
    scratch = Path(tempfile.mkdtemp()) / "PYZ.pyz"
    scratch.write_bytes(payload)
    return sorted(ZlibArchiveReader(str(scratch)).toc.keys())


def _build_source() -> str:
    return (ROOT / "build_windows.py").read_text(encoding="utf-8")


class BuildConfigurationTests(unittest.TestCase):
    """Static checks on build_windows.py, independent of whether dist exists."""

    def test_excluded_modules_cover_every_heavy_ml_package(self):
        source = _build_source()
        tree = ast.parse(source)
        excluded: set[str] = set()
        for node in ast.walk(tree):
            # EXCLUDED_MODULES = (...) and EXCLUDED_MODULES += (...)
            if isinstance(node, (ast.Assign, ast.AugAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                names = [t.id for t in targets if isinstance(t, ast.Name)]
                if "EXCLUDED_MODULES" not in names:
                    continue
                value = node.value
                if isinstance(value, (ast.Tuple, ast.List)):
                    for element in value.elts:
                        if isinstance(element, ast.Constant) and isinstance(element.value, str):
                            excluded.add(element.value)
        missing = [name for name in MUST_BE_EXCLUDED if name not in excluded]
        self.assertEqual(missing, [], f"heavy packages not excluded: {missing}")

    def test_ctranslate2_is_not_collected_wholesale(self):
        source = _build_source()
        self.assertNotIn(
            '"ctranslate2"', _collect_all_targets(source),
            "collect_all('ctranslate2') drags in converters -> transformers -> torch metadata",
        )

    def test_ctranslate2_runtime_modules_are_hidden_imports(self):
        source = _build_source()
        for module in ("ctranslate2._ext", "ctranslate2.models", "ctranslate2.extensions"):
            self.assertIn(module, source, f"{module} must stay a hidden import")

    def test_ctranslate2_native_libs_are_collected(self):
        source = _build_source()
        self.assertIn("collect_dynamic_libs", source)

    def test_build_keeps_ffmpeg_staging(self):
        source = _build_source()
        self.assertIn("stage_ffmpeg", source)
        self.assertIn("ffmpeg.exe", source)
        self.assertIn("ffprobe.exe", source)

    def test_build_stages_templates_beside_the_exe(self):
        source = _build_source()
        self.assertIn("stage_templates_beside_exe", source)
        # the staging call must happen in main(), not only be defined
        self.assertIn("stage_templates_beside_exe()", source)

    def test_opengl_software_fallback_is_not_disabled(self):
        source = _build_source()
        self.assertNotIn("opengl32sw", source.split("EXCLUDED_MODULES")[0])


def _collect_all_targets(source: str) -> str:
    """Return the literal package names handed to collect_all()."""
    tree = ast.parse(source)
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = getattr(func, "id", None) or getattr(func, "attr", None)
        if name != "collect_all" or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant):
            found.append(repr(first.value))
        elif isinstance(first, ast.Name):
            found.append("VARIABLE")
    return " ".join(found)


class FrozenTreeTests(unittest.TestCase):
    """Checks against the actual dist tree; skipped when it has not been built."""

    def setUp(self):
        if not DIST.is_dir():
            self.skipTest("dist/AIDubberStudio has not been built")

    def test_no_torch_or_torchaudio_dist_info(self):
        offenders = [p.name for p in INTERNAL.rglob("*torch*.dist-info")]
        self.assertEqual(offenders, [], f"torch metadata leaked into the release: {offenders}")

    def test_no_torch_payload(self):
        self.assertFalse((INTERNAL / "torch").exists(), "torch package is bundled")
        self.assertFalse((INTERNAL / "torchaudio").exists(), "torchaudio package is bundled")

    def test_no_heavy_ml_payload(self):
        present = [name for name in MUST_BE_EXCLUDED if (INTERNAL / name).exists()]
        self.assertEqual(present, [], f"heavy packages present in release: {present}")

    def test_no_cuda_libraries(self):
        # ctranslate2 ships its own cuDNN shim (cudnn64_9.dll, ~260 KB) that its native
        # DLL links against, so that one is independently required. Everything else
        # (torch's CUDA payload: cudart/cublas/cufft/curand/nvrtc/torch_cuda) must be gone.
        VENDOR_ALLOWED = {"cudnn64_9.dll"}
        cuda = [
            p.name for p in INTERNAL.rglob("*.dll")
            if any(k in p.name.lower() for k in
                   ("cudart", "cublas", "cudnn", "cufft", "curand", "nvrtc", "torch_cuda"))
            and p.name not in VENDOR_ALLOWED
        ]
        self.assertEqual(cuda, [], f"CUDA runtime bundled: {cuda}")

    def test_vendor_cudnn_shim_stays_with_ctranslate2(self):
        """The one allowed CUDA-adjacent file must sit beside ctranslate2, not float free."""
        shim = INTERNAL / "ctranslate2" / "cudnn64_9.dll"
        if not shim.is_file():
            self.skipTest("ctranslate2 build does not ship a cuDNN shim")
        strays = [
            p for p in INTERNAL.rglob("cudnn64_9.dll")
            if p.parent.name != "ctranslate2"
        ]
        self.assertEqual(strays, [], f"cuDNN shim copied outside ctranslate2: {strays}")

    def test_required_runtime_is_present(self):
        missing = [rel for rel in REQUIRED_RUNTIME if not (DIST / rel).exists()]
        self.assertEqual(missing, [], f"missing from release: {missing}")

    def test_ffmpeg_and_ffprobe_present(self):
        for name in ("ffmpeg.exe", "ffprobe.exe"):
            binary = DIST / "bin" / name
            self.assertTrue(binary.is_file(), f"{name} missing from release")
            self.assertGreater(binary.stat().st_size, 1_000_000, f"{name} looks truncated")

    def test_starter_templates_sit_beside_the_exe(self):
        """get_app_root() is the exe directory when frozen, so templates must be there."""
        for name in ("config", "presets", "voices", "series"):
            self.assertTrue((DIST / name).is_dir(),
                            f"{name}/ missing beside the exe; the app reads from there")

    def test_no_user_settings_shipped(self):
        self.assertFalse((DIST / "config" / "settings.json").exists(),
                         "a user settings.json must never ship in the release")

    def test_cv2_and_pyarrow_absent(self):
        for name in ("cv2", "pyarrow", "llvmlite", "transformers"):
            self.assertFalse((INTERNAL / name).exists(), f"{name} is bundled")

    def test_required_packages_are_inside_pyz(self):
        modules = _pyz_modules()
        self.assertGreater(len(modules), 1000, "PYZ archive looks truncated")
        for key in REQUIRED_IN_PYZ:
            hits = [m for m in modules if m == key or m.startswith(key + ".")]
            self.assertTrue(hits, f"{key} is missing from PYZ.pyz (model download/ASR breaks)")

    def test_forbidden_packages_are_not_inside_pyz(self):
        modules = _pyz_modules()
        present = [
            key for key in FORBIDDEN_IN_PYZ
            if any(m == key or m.startswith(key + ".") for m in modules)
        ]
        self.assertEqual(present, [], f"heavy packages compiled into PYZ.pyz: {present}")


class LazyImportTests(unittest.TestCase):
    """Heavy ML must stay on demand in the source tree."""

    def test_gui_and_ui_do_not_import_torch_eagerly(self):
        targets = [ROOT / "gui.py", ROOT / "main.py",
                   ROOT / "src" / "ui" / "main_window.py"]
        offenders = []
        for path in targets:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [(node.module or "").split(".")[0]]
                else:
                    continue
                for name in names:
                    if name in {"torch", "torchaudio", "demucs", "voxcpm",
                                "transformers", "onnxruntime"}:
                        offenders.append(f"{path.name}:{name}")
        self.assertEqual(offenders, [], f"eager heavy imports: {offenders}")


if __name__ == "__main__":
    unittest.main()
