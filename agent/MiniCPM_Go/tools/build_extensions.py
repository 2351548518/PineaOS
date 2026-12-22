"""Offline CPython 3.13/AArch64 extension build for the flat board install.

Pure Python modules are retained for rollback. Never install or import the
result on another Python ABI. Cross-compiles only, no copying to a live app.
"""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from layout import source_path

CACHE = ROOT.parents[1] / "desktop/PineaDesk/native/.cross21"
OUT = ROOT / "build/voice52/extensions"
EXT = ".cpython-313-aarch64-linux-gnu.so"
DEFAULT = ("harness", "live", "protocol", "panel", "chat_ui")
OPT = (
    "-target",
    "aarch64-linux-gnu.2.35",
    "-mcpu=cortex_a53",
    "-Os",
    "-DNDEBUG",
    "-fPIC",
    "-fvisibility=hidden",
    "-fno-sanitize=all",
    "-Wno-unused-function",
    "-shared",
    "-s",
    "-Wl,-z,now",
    "-Wl,-z,relro",
    "-Wl,-z,noexecstack",
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def build(names, cache, out, jobs):
    if (
        not names
        or len(set(names)) != len(names)
        or any(not n.isidentifier() or not n.isascii() or n == "main" for n in names)
    ):
        raise ValueError("Specify distinct module names, excluding the main script")
    cy = cache / "cython.py"
    zig = cache / "ziglang" / ("zig.exe" if os.name == "nt" else "zig")
    py = cache / "python3.13"
    for p in (cy, zig, py / "Python.h", py / "pyconfig.h"):
        if not p.is_file():
            raise FileNotFoundError(p)
    sources = {n: source_path(ROOT, "app/" + n + ".py") for n in names}
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as td:
        stage = Path(td)

        def compile_one(n):
            source = sources[n].read_bytes()
            body = source
            if n == "harness":
                # Cython 3.2 rejects differently sized C tuples in a ternary.
                # Membership in these lists gives identical results for int.
                body = source.replace(
                    b"decision not in ((4,) if reply else (1,2,3))",
                    b"decision not in ([4] if reply else [1,2,3])",
                )
            (stage / (n + ".py")).write_bytes(body)

            def run(*cmd):
                subprocess.run(
                    cmd, cwd=stage, check=True, env={**os.environ, "PYTHONNOUSERSITE": "1"}
                )

            run(
                sys.executable,
                "-B",
                cy,
                "-3",
                "-X",
                "binding=True,annotation_typing=False,infer_types=False",
                "-o",
                n + ".c",
                n + ".py",
            )
            run(zig, "cc", *OPT, "-I", py, n + ".c", "-o", n + EXT)
            binary = (stage / (n + EXT)).read_bytes()
            if (
                binary[:6] != b"\x7fELF\x02\x01"
                or binary[16:20] != b"\x03\x00\xb7\x00"
                or b"PyInit_" + n.encode() + b"\0" not in binary
            ):
                raise ValueError("Invalid AArch64 Python extension " + n)
            print(n, len(binary), sha(binary), flush=True)
            return dict(
                name=n,
                file=n + EXT,
                bytes=len(binary),
                sha256=sha(binary),
                source_sha256=sha(source),
            )

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            manifest = list(pool.map(compile_one, names))
        for row in manifest:
            if row["source_sha256"] != sha(sources[row["name"]].read_bytes()):
                raise RuntimeError("Source changed during compilation")
        for row in manifest:
            os.replace(stage / row["file"], out / row["file"])
        (stage / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
        os.replace(stage / "manifest.json", out / "manifest.json")
        print("Only deploy modules listed in", out / "manifest.json")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("modules", nargs="*", default=DEFAULT)
    cli.add_argument("--cache", type=Path, default=CACHE)
    cli.add_argument("--out", type=Path, default=OUT)
    cli.add_argument("--jobs", type=int, choices=(1, 2, 3, 4), default=2)
    args = cli.parse_args()
    build(args.modules, args.cache.resolve(), args.out.resolve(), args.jobs)
