"""Pure business functions on PineaCAM firmware 1.1.12. No app imports or I/O.

Use --offline on the workstation to check the loader and vendor button logic.
Use --board-functions in the staged checkout for all five extra apps. Only
generated data is passed to the functions, including the reserved RTMP domain.
"""

import ast
import hashlib
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import session

CASES = {
    "face_landmarks": "get_sub_landmarks",
    "desktop_monitor": "get_bytes_str",
    "rtmp_live": "parse_url",
    "thermal256_camera": "scale_to_range",
    "thermal256_night_vision": "scale_to_range",
    "benchmark": "is_in_button",
}
BUILTINS = {
    key: vars(sys.modules["builtins"])[key]
    for key in "range len enumerate zip tuple int float bool str round abs min max list dict sum isinstance Exception ValueError".split()
}
BUILTINS["print"] = lambda *a, **k: None


def require(condition, msg):
    if not condition:
        raise AssertionError(msg)


def helper(source, app, **modules):
    # Compile exactly one named function from the same bytes we fingerprinted.
    # No vendor module import, process entry code, device initialization or decorators.
    expected = (session.ALLOWED | session.EXPERIMENTAL | session.EXTENDED)[app]
    require(hashlib.sha256(source).hexdigest() == expected, "Unexpected version: " + app)
    name = CASES[app]
    tree = ast.parse(source)
    (fn,) = [f for f in tree.body if isinstance(f, ast.FunctionDef) and f.name == name]
    require(
        not fn.decorator_list and not fn.args.defaults and not fn.args.kw_defaults,
        "Unexpected declaration",
    )
    for node in ast.walk(fn):
        require(
            not isinstance(node, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal)),
            "Unexpected dependency",
        )
        if isinstance(node, ast.Attribute):
            require(not node.attr.startswith("_"), "Private attribute")
    only = ast.Module(body=[fn], type_ignores=[])

    # ndarray.min/max may import NumPy's own reduction module lazily.
    def numpy_import(name, *args):
        if not (name == "numpy" or name.startswith("numpy.")):
            raise ImportError(name)
        return __import__(name, *args)

    env = dict(__builtins__=dict(BUILTINS, __import__=numpy_import), re=re, **modules)
    import __future__

    exec(compile(only, app + "/" + name, "exec", flags=__future__.annotations.compiler_flag), env)
    return env[name]


def button(source):
    fn = helper(source, "benchmark")
    rect = [0, 414, 128, 66]
    for x in (0, 1, 58, 127, 128, 590):
        for y in (413, 414, 415, 448, 479, 480):
            require(fn(x, y, rect) == (0 < x < 128 and 414 < y < 480), "Mode boundaries")
    try:
        helper(source + b"\n", "benchmark")
    except AssertionError:
        pass
    else:
        raise AssertionError("Altered file accepted")
    print("PASS benchmark: 36 strict hit tests and modified source rejection", flush=True)


def metrics(fn):
    for power, suffix in enumerate(("B", "KB", "MB", "GB")):
        for n in (0, 1, 1023) if not power else (1.0, 1.5, 12.5):
            got = fn(int(n * 1024**power))
            require(got == f"{n}{suffix}", "Unexpected capacity format: " + repr(got))


def face(fn):
    xy = [2, 5, 8, 9, 23, 35, 42, 57]
    z = [-0.18, 0.62, 0.03, 0.14]
    for indexes in ([], [3, 1], [0, 2, 1, 3], [1, 2, 1]):
        order = indexes or range(len(z))
        expected = [value for i in order for value in xy[2 * i : 2 * i + 2]]
        out, depth = fn(xy.copy(), z.copy(), indexes)
        require(list(out) == expected and list(depth) == [z[i] for i in order], "Landmark pairing")


def stream(fn):
    for host, port, app, key in (
        ("demo.invalid", 1935, "live", "demo"),
        ("test.invalid", 8041, "cam", "scene01"),
    ):
        result = fn(f"rtmp://{host}:{port}/{app}/{key}")
        ok, h, p, a, k = result
        require(ok and (h, int(p), a, k) == (host, port, app, key), "RTMP fields " + repr(result))


def thermal(fn, np):
    for data, low, high, expected in (
        ([3, 3, 3, 3], 34, 158, [34, 34, 34, 34]),
        ([-20, -10, 10, 20], 0, 200, [0, 50, 150, 200]),
        ([37, 32, 42, 52], 16, 216, [66, 16, 116, 216]),
    ):
        src = np.array(data, dtype=np.float32).reshape(2, 2)
        out = np.asarray(fn(src, low, high))
        require(
            out.shape == (2, 2) and np.allclose(out.flatten(), expected, rtol=0, atol=0.001),
            "Thermal mapping " + str(out.tolist()),
        )


def board():
    require(os.name == "posix", "Run this mode on the board")
    names = list(CASES)
    for app in names:
        require(session.verified(app), "Unverified app: " + app)
    import numpy as np
    import cv2

    tests = {
        "desktop_monitor": metrics,
        "rtmp_live": stream,
        "face_landmarks": face,
        "thermal256_night_vision": lambda fn: thermal(fn, np),
        "thermal256_camera": lambda fn: thermal(fn, np),
    }
    failures = []
    for app, test in tests.items():
        try:
            source = (session.APPS / app / "main.py").read_bytes()
            test(helper(source, app, cv2=cv2, np=np, numpy=np))
            print("PASS", app, CASES[app], flush=True)
        except Exception as error:
            failures.append(app)
            print("FAIL", app, type(error).__name__, str(error)[:130], flush=True)
    require(not failures, "Failures: " + ", ".join(failures))
    button((session.APPS / "benchmark" / "main.py").read_bytes())


if __name__ == "__main__":
    if sys.argv[1:] == ["--offline"]:
        button((ROOT / "build" / "benchmark.py").read_bytes())
    elif sys.argv[1:] == ["--board-functions"]:
        board()
    else:
        raise SystemExit("Select --offline or --board-functions")
