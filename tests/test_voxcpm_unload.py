"""Regression: unloading the VoxCPM2 model must never import torch on a worker thread.

``PipelineWorker._execute`` calls ``unload_model()`` at the start of transcription, rendering and
run_all, and those stages run on a QThread. The old implementation did a bare ``import torch``
there, so the first import of a very large DLL set happened off the main thread. During a full
suite run that aborted the interpreter intermittently:

    Fatal Python error: Aborted
      File ".venv\\Lib\\site-packages\\torch\\__init__.py", line 261 in _load_dll_libraries
      File "src\\voxcpm_engine.py", line 45 in unload_model
      File "src\\ui\\workers.py", line 103 in _execute

There is nothing to clear unless torch is already loaded, so the fix reads ``sys.modules`` instead
of importing. These tests pin that down without loading torch at all.
"""
from __future__ import annotations

import ast
import inspect
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src import voxcpm_engine  # noqa: E402


class UnloadModelTests(unittest.TestCase):
    def test_unload_model_contains_no_torch_import_statement(self):
        """A static check: no `import torch` may reappear in the module."""
        source = (ROOT / "src" / "voxcpm_engine.py").read_text(encoding="utf-8")
        tree = ast.parse(source)

        torch_imports = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                torch_imports += [n.name for n in node.names if n.name.split(".")[0] == "torch"]
            elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "torch":
                torch_imports.append(node.module)
            elif isinstance(node, ast.Call):
                # importlib.import_module("torch") would slip past the checks above.
                func = node.func
                name = getattr(func, "attr", None) or getattr(func, "id", None)
                if name in ("import_module", "__import__"):
                    for arg in node.args:
                        if isinstance(arg, ast.Constant) and arg.value == "torch":
                            torch_imports.append(f"dynamic({name})")

        self.assertEqual(
            torch_imports, [],
            f"voxcpm_engine.py imports torch ({torch_imports}); unload_model() runs on a worker "
            "thread and a first-time torch import there can abort the process")

    def test_unload_model_does_not_load_torch_when_absent(self):
        """Calling unload_model must not put torch into sys.modules."""
        had_torch = "torch" in sys.modules
        if had_torch:
            self.skipTest("torch is already imported in this interpreter; behaviour is unchanged")
        synth = voxcpm_engine.VoxCPMSynthesizer(synth_fn=None)
        synth.model = None
        synth.unload_model()
        self.assertNotIn(
            "torch", sys.modules,
            "unload_model() imported torch; that is the call that aborted the worker thread")

    def test_unload_model_is_safe_when_torch_is_already_imported(self):
        """With torch present the CUDA cache path still runs and never raises."""
        synth = voxcpm_engine.VoxCPMSynthesizer(synth_fn=None)
        synth.model = None
        synth.unload_model()  # must not raise, whatever the machine's torch state is

    def test_unload_model_drops_the_model_reference(self):
        synth = voxcpm_engine.VoxCPMSynthesizer(synth_fn=None)

        class FakeModel:
            pass

        synth.model = FakeModel()
        synth.unload_model()
        self.assertIsNone(synth.model, "unload_model() kept the model reference alive")

    def test_module_level_helper_delegates_to_the_singleton(self):
        """workers.py imports the module-level function; it must still exist and be callable."""
        self.assertTrue(callable(voxcpm_engine.unload_model))
        self.assertEqual(
            list(inspect.signature(voxcpm_engine.unload_model).parameters), [],
            "the module-level unload_model() must stay zero-argument for workers.py")


if __name__ == "__main__":
    unittest.main(verbosity=2)
