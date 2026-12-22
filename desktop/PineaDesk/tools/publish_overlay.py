"""Install only the calibrated overlay on the verified desktop 29 release."""

import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_raster as base
from publish_raster import CHANGES, SO, digest, pair, release

release.TAG = "shade30-"
CHANGES[SO] = release.SRC / "qa30/native/libdisplay24.so"
NEW = "79916b1e2ec6b8598825423c5621eef07d8b2972a26f91f0f7ff4758e9b27639"


def check(install=False):
    base.prior.board()
    pair.check()
    expected = json.loads(release.secure(base.PINS).read_bytes())["new"]
    updated = {**expected, SO.name: NEW}
    staged = {release.slot(p): digest(s) for p, s in CHANGES.items()}
    current = {release.slot(p): digest(p) for p in CHANGES}
    assert staged == updated and current in ([expected] if install else [expected, updated])
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert (
        digest(release.LIVE.resolve() / release.RUNTIME)
        == "09a9e32a1b31b60c73b11306ee8bb3c2a2ae3ddc6628011e0be075fc75d8b6b6"
    )
    assert {"id=maixcam2", "disp_flip=1", "disp_mirror=0"} <= set(
        Path("/boot/board").read_text().splitlines()
    )
    assert not any(
        Path("/run/pineadesk", "strict-" + n).exists()
        for n in ("plane", "display", "vo", "wm", "loop")
    )
    print("delta", [k for k in updated if updated[k] != current[k]], flush=True)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    args = sys.argv[1:]
    if args == ["--check"]:
        check()
    elif args == ["--idle-install"]:
        check(True)
        release.healthy = base.healthy
        release.publish()
    elif len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        base.prior.board()
        assert re.fullmatch(r"shade30-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
