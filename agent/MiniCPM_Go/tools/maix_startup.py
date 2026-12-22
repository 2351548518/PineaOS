"""Optional, reversible MaixPy 4.12.6 import optimization. Never run by deploy.py.
Only the verified initializer is eligible. No driver, daemon, key or app changes.
"""

import hashlib
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile

SOURCE = Path("/usr/local/lib/python3.13/site-packages/maix/__init__.py")
ORIGINAL = "4adf4695bcce371372453e12b5b01fb8d99b5a862ca1e48290f144bd8f15cdab"
SAVE = Path("/root/minicpm-go-maix-4.12.6-backup")
SNAP = SAVE / "init.original"
CHECK = r"""
import sys,time
start=time.monotonic()
from maix import app,display,image,touchscreen,key,camera
import maix
elapsed=int((time.monotonic()-start)*1000)
loaded="inspect" in sys.modules
import inspect,hashlib
assert maix.__version__=="4.12.6"
for m in (maix._maix,maix._maix.peripheral):
    assert [(k,getattr(m,k)) for k in dir(m)]==inspect.getmembers(m)
    for name,obj in inspect.getmembers(m):
        if not name.startswith("__"):
            assert sys.modules["maix."+name] is obj
names=sorted((k,sorted(dir(obj))) for k,obj in sys.modules.items() if k.startswith("maix."))
text=repr((names,maix.__all__,sorted(dir(maix))))
print("verify",elapsed,int(loaded),hashlib.sha256(text.encode()).hexdigest())
"""


def require(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def patch(raw):
    require(hashlib.sha256(raw).hexdigest() == ORIGINAL, "Unsupported MaixPy revision")
    # Both extension objects are modules with stable attributes, not classes.
    # dir(module) is sorted. The check above compares the resulting lists.
    result = raw.replace(
        b"import inspect\n",
        b"# Look up extension module exports without loading inspect at startup.\n",
    )
    for name in (b"_maix", b"_maix.peripheral"):
        result = result.replace(
            b"inspect.getmembers(" + name + b")",
            b"[(k, getattr(" + name + b", k)) for k in dir(" + name + b")]",
        )
    result = result.replace(b"del m, members, inspect", b"del m, members")
    compile(result, str(SOURCE), "exec")
    return result


def commit(current, new):
    require(SOURCE.read_bytes() == current, "The library changed. No overwrite.")
    meta = SOURCE.stat()
    with tempfile.NamedTemporaryFile(dir=SOURCE.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(new)
            os.fchown(f.fileno(), meta.st_uid, meta.st_gid)
            os.fchmod(f.fileno(), meta.st_mode & 0o777)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, SOURCE)
        finally:
            tmp.unlink(missing_ok=True)
    require(SOURCE.read_bytes() == new, "Write verification failed")


def check():
    samples = []
    fingerprints = set()
    for n in range(3):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", "-c", CHECK], capture_output=True, timeout=8
        )
        require(proc.returncode == 0, "MaixPy exports verification failed")
        line = next(
            x for x in proc.stdout.decode(errors="replace").splitlines() if x.startswith("verify ")
        )
        _, ms, inspect_present, digest = line.split()
        samples.append(int(ms))
        fingerprints.add(digest)
    require(len(fingerprints) == 1, "Unstable MaixPy exports")
    print("MaixPy ms", samples, "inspect loaded", inspect_present, "API", digest, flush=True)
    return statistics.median(samples), digest


def main(op):
    require(
        os.getuid() == 0 and not SOURCE.is_symlink() and SOURCE.stat().st_uid == 0,
        "Unexpected installation",
    )
    require(sys.version_info[:2] == (3, 13), "Wrong interpreter")
    raw = SOURCE.read_bytes()
    if op == "check":
        check()
        return
    if op == "restore":
        original = SNAP.read_bytes()
        expected = patch(original)
        if raw == original:
            print("Already original")
            return
        require(raw == expected, "Refusing to overwrite another version")
        commit(expected, original)
        print("Stock initializer restored")
        check()
        return
    require(op == "apply", "Use check, apply or restore")
    candidate = patch(raw)
    before, api = check()
    SAVE.mkdir(mode=0o700, exist_ok=True)
    require(
        not SAVE.is_symlink() and SAVE.stat().st_uid == 0 and SAVE.stat().st_mode & 0o077 == 0,
        "Unsafe backup path",
    )
    if not SNAP.exists():
        with SNAP.open("xb") as f:
            f.write(raw)
            f.flush()
            os.fsync(f.fileno())
    require(SNAP.read_bytes() == raw, "Backup does not match")
    shutil.copyfile(Path(__file__).resolve(), SAVE / "restore.py")
    print("Verified backup", SNAP, flush=True)
    try:
        commit(raw, candidate)
        after, newapi = check()
        require(newapi == api, "Exported attributes differ")
        require(after + 40 < before, "No clear speedup")
        print("Verified import medians, ms", before, after, flush=True)
    except BaseException:
        if SOURCE.read_bytes() == candidate:
            commit(candidate, raw)
            print("Restored original", flush=True)
        raise


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) == 2 else "check")
