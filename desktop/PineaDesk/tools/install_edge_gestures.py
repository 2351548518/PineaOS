"""Install or undo only the matching Go touch loop on an idle 0.14 desktop."""

import os, sys
from pathlib import Path
from verify_buddy import maintenance
from activate import idle
from install import APP, BACKUP, digest, install, require, SRC

OLD = "2ad74aea2383b7782bbcfbb354efe593400826f160367a03a0713afcdad0efe7"
MID = "8112397b31b249a2f97ec20910f8bb632d3955210f1fdf2537bc6e7162365a4b"
NEW = "9f6421e6b7aaaa0ab7ff56bf6a88ac0c761341b4b21bf87760345e0e50c92a3e"


def update(file=None):
    target = APP.parent / "minicpm_go" / "main.py"
    backup = BACKUP / "go-main-before-edge14.py"
    require(
        os.getuid() == 0
        and target.resolve() == target
        and target.stat().st_uid == 0
        and (target.parent / ".minicpm-go").is_file(),
        "Unknown Go installation",
    )
    require(
        BACKUP.resolve() == BACKUP
        and not BACKUP.stat().st_mode & 0o077
        and not BACKUP.stat().st_uid,
        "Unknown rollback folder",
    )
    require(
        digest(APP / "session.py") == digest(SRC / "app/session.py")
        and NEW in (APP / "session.py").read_text(),
        "Install matching PineaDesk first",
    )
    src = Path(file) if file else backup
    old, new = ((OLD, MID), NEW) if file else ((MID, NEW), OLD)
    require(src.is_file() and not src.is_symlink() and digest(src) == new, "Input changed")
    payload = src.read_bytes()
    import hashlib

    require(hashlib.sha256(payload).hexdigest() == new, "Input mismatch")
    compile(payload, "main.py", "exec")
    with maintenance():
        before = idle()
        if digest(target) == new:
            return
        require(digest(target) in old, "Unexpected Go release")
        if file and not backup.exists() and digest(target) == OLD:
            install(backup, target.read_bytes(), 0o600)
        require(
            backup.is_file() and not backup.is_symlink() and digest(backup) == OLD, "Verify backup"
        )
        require(idle() == before and digest(target) in old, "Busy or changed")
        install(target, payload)
        require(digest(target) == new, "Check Go installation")
        print("Verified MiniCPM Go touch loop", new[:12], flush=True)


if __name__ == "__main__":
    if sys.argv[1:] == ["--undo"]:
        update()
    elif len(sys.argv) == 3 and sys.argv[1] == "--from":
        update(sys.argv[2])
    else:
        raise SystemExit("Use --from path/to/MiniCPM_Go/app/main.py or --undo")
