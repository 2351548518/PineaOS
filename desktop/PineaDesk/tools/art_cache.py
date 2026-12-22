"""Paired device. Atomic exchange of checked public launcher tiles only."""

import ctypes as C
import json, os, re, subprocess, sys, tempfile, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_raster import APP, release, digest, check
from publish_frontend import BACKUP, secure, maintenance, idle, SRC, install

HERE = APP / "tiles"


def inventory(folder):
    files = {}
    for f in secure(folder).iterdir():
        assert re.fullmatch("[a-zA-Z0-9_-]+[.]rgbz", f.name) and secure(f).is_file()
        assert 64 < f.stat().st_size < 1024 * 1024
        files[f.name] = digest(f)
    assert files
    return files


def unpack(path):
    blob = secure(path).read_bytes()
    assert re.fullmatch(b"[0-9a-f]{64}", blob[:64])
    stream = zlib.decompressobj()
    pixels = stream.decompress(blob[64:], 921601)
    assert stream.eof and not stream.unused_data and 0 < len(pixels) <= 921600
    return pixels


def exchange(folder):
    rename = C.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (C.c_int, C.c_char_p, C.c_int, C.c_char_p, C.c_uint)
    if rename(-100, os.fsencode(folder), -100, os.fsencode(HERE), 2):
        raise OSError(C.get_errno(), "Tile exchange failed")


def prepare():
    check()
    from tiles import generate

    assert not secure(BACKUP).stat().st_mode & 0o077
    out = Path(tempfile.mkdtemp(dir=BACKUP, prefix="tiles29-"))
    other = out / "tiles"
    old = inventory(HERE)
    generate(other, install)
    new = inventory(other)
    assert old.keys() == new.keys() and old != new
    unequal = [n for n in old if unpack(HERE / n) != unpack(other / n)]
    print(
        "Pixel comparison", len(new), "surfaces", len(unequal), "differences", unequal, flush=True
    )
    assert not unequal
    install(out / "tiles.json", json.dumps(dict(old=old, new=new), sort_keys=True).encode(), 0o600)
    print("Prepared", out.name, flush=True)


def switch(name, restore=False, validate=False):
    assert re.fullmatch("tiles29-[a-z0-9_]{8}", name)
    out = secure(BACKUP / name)
    other = secure(out / "tiles")
    info = json.loads(secure(out / "tiles.json").read_bytes())
    a, b = info["old"], info["new"]
    if restore:
        a, b = b, a
    else:
        check()
    assert secure(HERE).stat().st_dev == other.stat().st_dev
    assert inventory(HERE) == a and inventory(other) == b
    if validate:
        print("Verified tile rollback", name, len(b))
        return
    with maintenance():
        token = idle()
        assert inventory(HERE) == a and inventory(other) == b
        exchange(other)
        try:
            if not restore:
                subprocess.run(
                    [sys.executable, "-IB", str(SRC / "tools/verify_artwork.py")],
                    check=True,
                    timeout=25,
                )
            assert inventory(HERE) == b and inventory(other) == a
            assert token == idle()
        except BaseException:
            exchange(other)
            raise
        print("Switched", name, len(b), "tiles", token[0], flush=True)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    args = sys.argv[1:]
    if args == ["--prepare"]:
        prepare()
    elif len(args) == 2 and args[0] in ("--idle-install", "--check-restore", "--idle-restore"):
        switch(args[1], args[0] != "--idle-install", args[0] == "--check-restore")
    else:
        raise SystemExit("--prepare or --idle-install/--idle-restore/--check-restore NAME")
