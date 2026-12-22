"""Post-activation smoke test. Execute the real shim with hardware replaced before entry."""

import hashlib, os, runpy, sys, types
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BASE.parent / "desk/app"))
from session import APPS, SDK_ENTRY, SDK_EXEC, SDK_NATIVE, SDK_REPLACED, SDK_ROOT


def check(name):
    assert name in SDK_REPLACED and not (SDK_ROOT / name / "disabled").exists()
    native = name in SDK_NATIVE
    path = APPS / name / (name if native else "main.py")
    assert path.resolve(strict=True) == path
    assert hashlib.sha256(path.read_bytes()).hexdigest() == (SDK_EXEC if native else SDK_ENTRY)
    if native:
        assert os.access(path, os.X_OK)
    sys.path.insert(0, str(SDK_ROOT / "sdk"))
    import pinea_runtime as runtime

    assert runtime.ROOT == SDK_ROOT.resolve(strict=True)
    # Stub all devices before executing any entry. The interpreter has no
    # PineaDesk import path after the reset, like an isolated CLI invocation.
    calls = []
    fake = types.ModuleType("maix")
    fake.app = types.SimpleNamespace(need_exit=lambda: True)
    fake.image = types.SimpleNamespace(
        Format=types.SimpleNamespace(FMT_RGB888=0), from_bytes=lambda w, h, t, p, copy: p
    )
    fake.display = types.SimpleNamespace(
        Display=lambda: types.SimpleNamespace(show=lambda p: calls.append(len(p)))
    )
    fake.touchscreen = types.SimpleNamespace(TouchScreen=object)
    sys.modules["maix"] = fake

    class Mock:
        def __init__(self, current, screen):
            assert current == name
            self.result = None

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def frame(self, borrowed=False):
            return bytes(921600)

    runtime.Application = Mock
    sys.path[:] = [
        p for p in sys.path if not ("/desk/app" in p or "apps16/sdk" in p or "pinea_desk" in p)
    ]
    del sys.modules["pinea_runtime"]
    # Resolve import paths for the installed script first, then test its standalone runner.
    import importlib.abc

    class Resolve(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path, target=None):
            if fullname != "pinea_runtime":
                return
            assert sys.path[0] == str(SDK_ROOT / "sdk")
            return importlib.util.spec_from_loader(fullname, self)

        def create_module(self, spec):
            return runtime

        def exec_module(self, module):
            pass

    sys.meta_path.insert(0, Resolve())
    runpy.run_path(str(path), run_name="__main__")
    assert calls == [921600]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    if sys.argv[1:]:
        check(sys.argv[1])
    else:
        import subprocess

        for name in sorted(SDK_REPLACED):
            subprocess.run([sys.executable, "-I", "-B", __file__, name], check=True, timeout=8)
        print("PASS isolated standalone entries", len(SDK_REPLACED))
