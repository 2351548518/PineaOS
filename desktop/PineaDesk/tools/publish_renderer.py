"""Renderer-only update. Re-use the verified idle/session rollback transaction."""

import sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_sdk as pair
from publish_sdk import APP, CHANGES, SRC, digest, release

release.TAG = "graphics24-"
SO = APP / "libdisplay24.so"
release.EXTRA += (SO,)
CHANGES[SO] = SRC / "native" / SO.name


def check():
    pair.check()
    assert (
        digest(Path('/opt/lib/libax_vo.so'))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert CHANGES[SO].read_bytes()[:6] == b"\x7fELF\x02\x01"
    allowed = {release.FRONT, SO, APP / "main.py", APP / "shell_core.py", APP / "shade.py"}
    changes = {p for p, k in CHANGES.items() if not p.exists() or digest(p) != digest(k)}
    assert changes <= allowed, changes
    print("renderer delta", sorted(p.name for p in changes), flush=True)
    if not SO.exists():
        assert (
            digest(release.FRONT)
            == "1fca2f4f15af5f7f0d189f001d0fa72197597dfe72bfab3710fe76b595f79edd"
        )


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--check"]:
        check()
    elif sys.argv[1:] == ["--idle-install"]:
        check()
        release.publish()
    elif len(sys.argv) >= 3 and sys.argv[1] in ("--check-restore", "--idle-restore"):
        pair.restore(sys.argv[2:], sys.argv[1] == "--check-restore")
    else:
        raise SystemExit("use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
