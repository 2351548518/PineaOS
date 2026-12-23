"""Prepare CPython library caches on a trusted, offline PineaOS rootfs tree."""

import argparse
import hashlib
import importlib.util
import os
from pathlib import Path
import py_compile
import stat
import struct
import sys
import tempfile


VERSION = f"python{sys.version_info.major}.{sys.version_info.minor}"
LIBRARY = Path("usr/local/lib") / VERSION
PACKAGES = (Path("."), Path("site-packages/PIL"), Path("site-packages/websockets"))
EXCLUDE = {
    "__pycache__",
    "site-packages",
    "dist-packages",
    "test",
    "tests",
    "idlelib",
    "tkinter",
    "ensurepip",
    "turtledemo",
}


def require_path(path, directory=False):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not expected(info.st_mode)
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or (os.name == "posix" and (info.st_mode & 0o022 or info.st_uid != os.geteuid()))
    ):
        raise ValueError(f"Unsafe image entry: {path}")
    return info


def subtree(root, relative):
    for part in relative.parts:
        root = root / part
        require_path(root, directory=True)
    return root


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").digest()


def check_image(root):
    if sys.implementation.name != "cpython" or sys.pycache_prefix or sys.flags.optimize:
        raise ValueError("Use the target CPython interpreter with -IB and no optimization")
    root = Path(root).absolute()
    if root.resolve(strict=True) != root or root.parent == root or ".." in root.parts:
        raise ValueError(f"Expected a separate rootfs tree: {root}")
    require_path(root, directory=True)
    exe = subtree(root, Path("usr/local/bin")) / VERSION
    require_path(exe)
    if digest(exe) != digest(Path(sys.executable)):
        raise ValueError("Interpreter differs from the target image")
    library = subtree(root, LIBRARY)
    if os.path.samefile(library, Path(os.__file__).parent):
        raise ValueError("Refusing to prepare the running standard library")
    return root, library


def sources(directory):
    for path in sorted(directory.iterdir()):
        if path.name in EXCLUDE:
            continue
        if path.is_dir():
            require_path(path, directory=True)
            yield from sources(path)
        elif path.suffix == ".py":
            require_path(path)
            yield path


def check_header(src, dest):
    info = require_path(src)
    meta = require_path(dest)
    header = importlib.util.MAGIC_NUMBER + struct.pack(
        "<III", 0, int(info.st_mtime) & 0xFFFFFFFF, info.st_size & 0xFFFFFFFF
    )
    with dest.open("rb") as stream:
        if meta.st_size <= len(header) or stream.read(len(header)) != header:
            raise ValueError(f"Stale or unrecognized bytecode: {dest}")


def compile_missing(root, src, dest):
    # Keep the target traceback independent of the staging mount. Publish only
    # complete files and never replace a cache that appeared during the build.
    if not dest.parent.exists():
        dest.parent.mkdir()
        dest.parent.chmod(0o755)
    require_path(dest.parent, directory=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        staged = Path(tmp) / "entry.pyc"
        py_compile.compile(
            str(src),
            cfile=str(staged),
            dfile="/" + src.relative_to(root).as_posix(),
            doraise=True,
            invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP,
        )
        staged.chmod(0o600 | (src.stat().st_mode & 0o044))
        check_header(src, staged)
        os.link(staged, dest)


def prepare(root, *, fill=False):
    root, library = check_image(root)
    checked = created = 0
    for package in PACKAGES:
        folder = subtree(library, package)
        group = list(sources(folder))
        if not group:
            raise ValueError(f"No library sources under {folder}")
        for src in group:
            dest = Path(importlib.util.cache_from_source(str(src)))
            if dest.parent.exists() or dest.parent.is_symlink():
                require_path(dest.parent, directory=True)
            if fill and not dest.exists() and not dest.is_symlink():
                compile_missing(root, src, dest)
                created += 1
            check_header(src, dest)
            checked += 1
    return checked, created


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rootfs", type=Path, help="staging root, never the running system")
    parser.add_argument("--fill", action="store_true", help="compile missing caches in the image")
    args = parser.parse_args()
    total, new = prepare(args.rootfs, fill=args.fill)
    print(f"Verified {total} library cache headers, created {new}")
