"""Offline AArch64 build of the MaixCAM2 CPython 3.13 extension frontend.

Host-only tools and target SDK files are isolated in native/.cross21.
Run from the Windows computer with python -IB native/compile_frontend.py.
"""

import argparse
import ast
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "tools"))
from desk_sources import app_source, published_name, published_bytes

TARGET = "/maixapp/apps/pinea_desk"
PRODUCT = HERE / "frontend21"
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
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def inputs():
    files = [app_source(p.name, ROOT) for p in sorted((ROOT / "app").glob("*.py"))] + [
        HERE / "native_blit.py"
    ]
    if any(p.is_symlink() or not p.stem.isidentifier() or not p.stem.isascii() for p in files):
        raise ValueError("Invalid source")
    if len({f.stem for f in files}) != len(files):
        raise ValueError("Duplicate module")
    modules = {Path(published_name(p.name)).stem: published_bytes(p) for p in files}
    if len(files) != len(modules):
        raise ValueError("Duplicate published module")
    # The last input is the native blit helper rather than an application source.
    return {name: modules[name] for name in sorted(modules, key=lambda s: (s == "native_blit", s))}


def prepare_loops(text, tree):
    """Adapt slice unpacking and varying tuple lengths for Cython 3.2.9.

    Select syntax nodes instead of replacing snippets of Python source. Byte
    columns from ast remain valid for lines containing multibyte characters.
    """
    lines = text.encode("utf8").splitlines(keepends=True)
    edits = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Tuple)
            and isinstance(node.value, ast.Subscript)
            and isinstance(node.value.slice, ast.Slice)
            and isinstance(node.value.value, ast.Name)
            and node.value.value.id in {"run", "span", "offsets"}
        ):
            rhs = node.value
            edits.append((rhs.end_lineno, rhs.end_col_offset, 0, b")"))
            edits.append((rhs.lineno, rhs.col_offset, 0, b"tuple("))
        if not isinstance(node, ast.For) or not isinstance(node.iter, ast.IfExp):
            continue
        left, right = node.iter.body, node.iter.orelse
        if (
            isinstance(left, ast.Tuple)
            and isinstance(right, ast.Tuple)
            and len(left.elts) != len(right.elts)
        ):
            for branch in (left, right):
                edits.append((branch.lineno, branch.col_offset, 1, b"["))
                edits.append((branch.end_lineno, branch.end_col_offset - 1, 1, b"]"))
    for lineno, col, size, value in sorted(edits, reverse=True):
        line = lines[lineno - 1]
        lines[lineno - 1] = line[:col] + value + line[col + size :]
    return b"".join(lines).decode("utf8")


def prepare(name, data):
    """Keep logical .py locations stable even for inittab modules without a file loader."""
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    tree = ast.parse(text, name + ".py")
    text = prepare_loops(text, tree)
    line = 0
    for node in tree.body:
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and not line:
            line = node.end_lineno
        elif isinstance(node, ast.ImportFrom) and node.module == "__future__":
            line = node.end_lineno
        else:
            break
    lines = text.splitlines(keepends=True)
    # Set the attribute before modules resolve sibling assets. No search path
    # change is needed to load other desktop modules, which are built-ins.
    lines.insert(line, f"__file__ = '{TARGET}/{name}.py'\n")
    return "".join(lines)


def run(command, folder):
    proc = subprocess.run(
        command,
        cwd=folder,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONNOUSERSITE": "1"},
    )
    if proc.returncode:
        raise RuntimeError(
            f"{Path(command[0]).name} returned {proc.returncode}\n"
            + (proc.stdout + proc.stderr)[-2800:]
        )


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(delete=False, dir=path.parent) as tmp:
        tmp.write(data)
        tmp.flush()
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def build(cache, jobs):
    cy = cache / "cython.py"
    zig = cache / "ziglang" / ("zig.exe" if os.name == "nt" else "zig")
    py = cache / "python3.13"
    so = cache / "libpython3.13.so"
    for path in (cy, zig, py / "Python.h", py / "pyconfig.h", so):
        if not path.is_file():
            raise FileNotFoundError(path)
    abi = so.read_bytes()
    if abi[:6] != b"\x7fELF\x02\x01" or abi[18:20] != b"\xb7\x00":
        raise ValueError("Not an AArch64 libpython")
    flags = [str(zig), "cc", *OPT, "-I", str(py)]
    digest = hashlib.sha256(Path(__file__).read_bytes())
    for src in [zig, cache / "Cython" / "Compiler" / "Version.py", *sorted(py.rglob("*.h"))]:
        digest.update(src.read_bytes())
    objdir = cache / "obj"
    objdir.mkdir(parents=True, exist_ok=True)
    modules = inputs()

    def compile_one(src):
        name, data = src
        body = prepare(name, data) if name else data.decode("utf8")
        key = sha(digest.digest() + body.encode("utf8"))[:16]
        base = name or "launcher"
        obj = objdir / (base + "-" + key + ".o")
        if obj.is_file():
            return obj
        with tempfile.TemporaryDirectory(dir=objdir) as td:
            folder = Path(td)
            code = folder / (base + ".c")
            if name:
                source = folder / (base + ".py")
                source.write_bytes(body.encode("utf8"))
                run(
                    [
                        sys.executable,
                        "-B",
                        cy,
                        "-3",
                        "-X",
                        "binding=True,annotation_typing=False,infer_types=False",
                        "-o",
                        code.name,
                        source.name,
                    ],
                    folder,
                )
                if f"PyInit_{base}(".encode() not in code.read_bytes():
                    raise RuntimeError("Cython did not export " + base)
            else:
                code.write_bytes(data)
            run([*flags, "-c", code.name, "-o", "part.o"], folder)
            os.replace(folder / "part.o", obj)
        print("compiled", base, flush=True)
        return obj

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        objects = list(
            pool.map(compile_one, sorted(modules.items(), key=lambda item: -len(item[1])))
        )
    table = "\n".join(f"PINEA_MODULE({n})" for n in modules)
    driver = (HERE / "frontend.c").read_text("utf8").replace("/*PINEA_MODULES*/", table)
    driver = driver.replace('#include "event_loop.h"', (HERE / "event_loop.h").read_text("utf8"))
    driver = driver.replace('#include "raster.h"', (HERE / "raster.h").read_text("utf8"))
    main = compile_one(("", driver.encode()))
    with tempfile.TemporaryDirectory(dir=objdir) as td:
        out = Path(td) / "frontend21"
        run(
            [
                *flags,
                main,
                *objects,
                "-L",
                cache,
                "-lpython3.13",
                "-lm",
                "-lpthread",
                "-ldl",
                "-lc",
                "-Wl,-rpath,/usr/local/lib",
                "-Wl,-z,relro",
                "-Wl,-z,now",
                "-s",
                "-o",
                out.name,
            ],
            td,
        )
        data = out.read_bytes()
        if (
            data[:6] != b"\x7fELF\x02\x01"
            or data[18:20] != b"\xb7\x00"
            or b"/lib/ld-linux-aarch64.so.1\0" not in data
            or b"libpython3.13.so" not in data
        ):
            raise RuntimeError("Unexpected ELF interpreter or ABI")
        manifest = dict(
            elf=sha(data),
            libpython=sha(abi),
            modules={n + ".py": sha(src) for n, src in modules.items()},
        )
        if inputs() != modules:
            raise RuntimeError("Sources changed while building. Re-run to relink.")
        write(PRODUCT, data)
        write(
            PRODUCT.with_suffix(".json"),
            (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode(),
        )
        print(f"AArch64 {len(modules)} modules {len(data)} bytes {manifest['elf']}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=HERE / ".cross21")
    p.add_argument("--jobs", type=int, default=5, choices=range(1, 13))
    args = p.parse_args()
    build(args.cache.resolve(), args.jobs)
