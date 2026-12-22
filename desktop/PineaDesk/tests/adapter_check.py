"""Synthetic device-side adapter smoke test. Never run an installed entry point."""

import ast, os, sys, tempfile, inspect
from contextlib import chdir
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import session, client


class Link:
    def __init__(self):
        self.messages = []

    def sendall(self, op):
        self.messages.append(op)

    def recv(self, length):
        return {b'T': session.POS.pack(124, 197, 1), b'A': b'1'}.get(self.messages[-1], b'K')


def probe(root, name):
    from maix import image, display, touchscreen

    assert session.verified(name)
    source = session.APPS / name / "main.py"
    modules = {}
    if name in session.MAP_ENTRIES:
        source = session.MAP_ROOT / "current" / "apps" / name / "device" / "cam2_app.py"
        modules["device.cam2_app"] = SimpleNamespace(__file__=str(source))
    elif name == "maixhub":
        source = source.parent / "maixhub" / "ui.py"
    tree = ast.parse(source.read_bytes())
    expected = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = ast.unparse(node.func)
            owner, _, op = func.rpartition(".")
            kind = owner.rsplit(".", 1)[-1]
            if op in ("Display", "TouchScreen") or kind in ("disp", "screen", "ts", "touch"):
                expected.append((kind, op, len(node.args), [k.arg for k in node.keywords]))
    link = Link()
    buf = bytearray(session.CAPACITY)

    def synthetic(path, run_name):
        assert not Path(path).exists()
        from maix.display import Display
        from maix.touchscreen import TouchScreen

        assert Display is display.Display and TouchScreen is touchscreen.TouchScreen
        d = Display(width=640, height=480) if name == "minicpm_go" else Display()
        t = TouchScreen()
        for kind, method, nargs, keys in expected:
            if method in ("Display", "TouchScreen"):
                fn = Display if method == "Display" else TouchScreen
            elif kind in ("ts", "touch"):
                fn = getattr(t, method)
            else:
                fn = getattr(d, method)
            inspect.signature(fn).bind(*([None] * nargs), **{key: None for key in keys})
        assert d.width() == 640 and d.height() == 480
        assert t.available() and t.read() == [124, 197, 1]
        for op, fmt, size in [
            (b'R', image.Format.FMT_RGB888, 3),
            (b'Q', image.Format.FMT_RGBA8888, 4),
        ]:
            pixel = bytes((21, 77, 198, 255)[:size])
            raw = pixel * (640 * 480)
            img = image.from_bytes(640, 480, fmt, raw, copy=False)
            d.show(img)
            if name == "benchmark" and op == b'R':
                d.show(img)
            assert link.messages[-1] == op and buf[: len(raw)] == raw
        d.close()
        t.close()
        assert d.is_closed() and not t.is_opened()

    folder = root / name
    folder.mkdir()
    # All run requests go to an empty directory and a synthetic callback.
    with (
        patch.dict(sys.modules, modules),
        patch.object(client, "APPS", root),
        patch.object(client.runpy, "run_path", synthetic),
        patch.object(sys, "path", sys.path.copy()),
        patch.object(sys, "argv", []),
        chdir(folder),
        patch.object(display, "Display", display.Display),
        patch.object(touchscreen, "TouchScreen", touchscreen.TouchScreen),
    ):
        client.serve(name, link, buf)
    assert link.messages == [b'I', b'A', b'T', b'R', b'Q']
    return len(expected)


def main():
    from maix import comm, key

    comm.rm_default_comm_listener()
    key.rm_default_listener()
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(comm, "rm_default_comm_listener"),
        patch.object(key, "rm_default_listener"),
    ):
        table = {
            n: probe(Path(tmp), n) for n in sorted([*session.ALLOWED, *session.RESOURCE_CLIENTS])
        }
    print("Checked", len(table), "adapters and", sum(table.values()), "call sites", table)


if __name__ == "__main__":
    main()
