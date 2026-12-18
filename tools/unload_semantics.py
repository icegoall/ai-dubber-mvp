"""Prove the new unload_model() still clears the CUDA cache when torch is already loaded.

The fix replaced `import torch` with a sys.modules lookup. That must not silently disable the
cache-clearing it was written for, so this probe injects a fake torch module and asserts
empty_cache() is called. Also asserts nothing is imported when torch is absent.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OUT = Path(r"D:\QuartusWork\_fixA\tools\unload_semantics.txt")
lines = []


def emit(text=""):
    lines.append(str(text))
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")


from src import voxcpm_engine  # noqa: E402

# --- case 1: torch absent ---------------------------------------------------------------
removed = sys.modules.pop("torch", None)
emit("[case 1] torch absent")
synth = voxcpm_engine.VoxCPMSynthesizer(synth_fn=None)
synth.model = None
synth.unload_model()
emit(f"  torch in sys.modules after call: {'torch' in sys.modules}  (expect False)")
if removed is not None:
    sys.modules["torch"] = removed

# --- case 2: torch present, CUDA available ---------------------------------------------
emit("[case 2] torch present with CUDA")
calls = []


class FakeCuda:
    @staticmethod
    def is_available():
        calls.append("is_available")
        return True

    @staticmethod
    def empty_cache():
        calls.append("empty_cache")


class FakeTorch:
    cuda = FakeCuda()


sys.modules["torch"] = FakeTorch()
synth = voxcpm_engine.VoxCPMSynthesizer(synth_fn=None)
synth.model = None
synth.unload_model()
emit(f"  calls: {calls}  (expect is_available then empty_cache)")

# --- case 3: torch present, CUDA unavailable --------------------------------------------
emit("[case 3] torch present without CUDA")
calls.clear()


class FakeCudaNo:
    @staticmethod
    def is_available():
        calls.append("is_available")
        return False

    @staticmethod
    def empty_cache():
        calls.append("empty_cache")


class FakeTorchNo:
    cuda = FakeCudaNo()


sys.modules["torch"] = FakeTorchNo()
synth.unload_model()
emit(f"  calls: {calls}  (expect is_available only)")

# --- case 4: torch present but broken --------------------------------------------------
emit("[case 4] torch object raises")
calls.clear()


class BrokenCuda:
    @staticmethod
    def is_available():
        raise RuntimeError("driver exploded")


class BrokenTorch:
    cuda = BrokenCuda()


sys.modules["torch"] = BrokenTorch()
try:
    synth.unload_model()
    emit("  no exception escaped  (expect no exception)")
except BaseException as exc:  # noqa: BLE001
    emit(f"  RAISED {type(exc).__name__}: {exc}  (expect no exception)")

if removed is not None:
    sys.modules["torch"] = removed
else:
    sys.modules.pop("torch", None)

emit("DONE")
