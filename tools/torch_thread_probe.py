"""Does importing torch for the FIRST time on a worker thread abort the process?

``src/voxcpm_engine.unload_model()`` calls ``import torch`` and runs inside PipelineWorker, i.e. on
a QThread. If torch has not been imported yet, the DLL load happens on that thread. Run this twice
to compare: once importing torch on the main thread first, once importing it only on the thread.
"""
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MODE = sys.argv[1] if len(sys.argv) > 1 else "thread-first"
OUT = Path(r"D:\QuartusWork\_fixA\tools") / f"torch_{MODE}.txt"
lines = []


def emit(text=""):
    lines.append(str(text))
    try:
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


emit(f"mode: {MODE}")
emit(f"torch already in sys.modules: {'torch' in sys.modules}")

if MODE == "main-first":
    emit("importing torch on the MAIN thread")
    import torch  # noqa: F401

    emit(f"  ok, version {torch.__version__}")


def work():
    emit("worker thread: importing torch")
    try:
        import torch  # noqa: F401

        emit(f"  worker ok, version {torch.__version__}")
    except BaseException as exc:  # noqa: BLE001
        emit(f"  worker raised {type(exc).__name__}: {exc}")


t = threading.Thread(target=work, name="like-a-QThread")
t.start()
t.join()
emit("thread finished")
emit("DONE")
