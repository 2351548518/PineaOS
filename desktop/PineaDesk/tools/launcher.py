"""Explicit reversible switch. The original daemon, unit and driver are untouched."""

import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile

BASE = Path("/maixapp/apps/launcher")
FRONT = BASE / "launcher"
SAVED = BASE / "launcher.pineadesk-original"
BACK = Path("/root/pineadesk-rollback")
STATE = Path("/run/pineadesk")
DESK = Path("/maixapp/apps/pinea_desk")
STOCK_SHA = "b0084505c4d02d15f858bf3b67ab269ea3e01a162fff5a3883eb08cdb83f8eea"


def check(ok, msg):
    if not ok:
        raise RuntimeError(msg)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replace(data):
    with tempfile.NamedTemporaryFile(dir=BASE, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), 0o755)
            os.fsync(f.fileno())
            os.replace(tmp, FRONT)
        finally:
            tmp.unlink(missing_ok=True)
    directory = os.open(BASE, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def change(action):
    check(os.getuid() == 0, "Root required")
    for d in (BASE, STATE, BACK, DESK) if action == "enable" else (BASE, BACK):
        check(
            d.resolve() == d
            and d.is_dir()
            and not d.stat().st_mode & 0o022
            and not d.stat().st_uid,
            "Unexpected path " + str(d),
        )
    check(
        not FRONT.is_symlink() and sha(BACK / "launcher.original") == STOCK_SHA,
        "Check stock backup",
    )
    if action == "enable":
        check(sha(FRONT) == STOCK_SHA, "Refusing to replace a changed launcher")
        check(
            (DESK / ".managed").read_text() == "PineaDesk-v1"
            and not (DESK / "shell_under_test.py").exists(),
            "Install final PineaDesk before enabling",
        )
        for f in (
            "main.py",
            "client.py",
            "desktop_ui.py",
            "session.py",
            "registry.py",
            "motion.py",
            "pacing.py",
            "lens.py",
            "overlay.py",
        ):
            p = DESK / f
            check(
                p.resolve() == p and not p.stat().st_uid and not p.stat().st_mode & 0o022,
                "Unsafe application",
            )
            compile(p.read_bytes(), str(p), "exec")
        if not SAVED.exists():
            shutil.copy2(FRONT, SAVED)
        check(
            not SAVED.is_symlink() and sha(SAVED) == STOCK_SHA and os.access(SAVED, os.X_OK),
            "Fallback missing",
        )
        src = Path(__file__).resolve()
        entry = src.with_name("front.sh")
        check(entry.read_bytes().startswith(b"#!/bin/sh\n# PineaDesk front v1."), "Invalid loader")
        for file in (entry, src):
            if file.parent != BACK:
                shutil.copyfile(file, BACK / file.name)
        for name in ("inflight", "stock"):
            (STATE / name).unlink(missing_ok=True)
        check(sha(FRONT) == STOCK_SHA, "Launcher changed during installation")
        replace(entry.read_bytes())
        print("Enabled PineaDesk at next normal foreground exit")
    elif action == "restore":
        if sha(FRONT) == STOCK_SHA:
            print("Original already active")
            return
        check(sha(FRONT) == sha(BACK / "front.sh"), "Unrecognized launcher. No overwrite.")
        replace((BACK / "launcher.original").read_bytes())
        check(sha(FRONT) == STOCK_SHA, "Restoration failed")
        print("Original restored. Exit to home from the current app.")
    else:
        raise ValueError("Expected enable or restore")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Use enable or restore")
    change(sys.argv[1])
