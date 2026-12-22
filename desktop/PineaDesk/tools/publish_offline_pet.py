"""Install the paired offline companion without replacing earlier staging trees."""

import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_overlay as previous
from publish_overlay import base, CHANGES, SO, digest, pair, release

release.TAG = "buddy31-"
WORK = release.SRC / "qa31"
release.STAGE = WORK / "native"
release.service.SRC = WORK
CHANGES[release.FRONT] = release.STAGE / "frontend21"
FILES = ("buddy.py", "buddy_io.py", "buddy_ui.py")
for name in FILES:
    CHANGES[release.APP / name] = WORK / "app" / name
ELF = "3a8324000bd85856e8fcb07a683b77dcb1afdee76f220004ba9293207f6b5c34"


def check(install=False):
    base.prior.board()
    release.secure(WORK)
    release.secure(WORK / "app")
    assert digest(release.secure(CHANGES[release.FRONT])) == ELF
    pair.check()
    old = json.loads(release.secure(base.PINS).read_bytes())["new"]
    old[SO.name] = previous.NEW
    manifest = json.loads(release.secure(release.STAGE / "frontend21.json").read_bytes())
    new = old.copy()
    new[release.FRONT.name] = ELF
    for name in FILES:
        new[name] = manifest["modules"][name]
    staged = {release.slot(p): digest(s) for p, s in CHANGES.items()}
    current = {release.slot(p): digest(p) for p in CHANGES}
    assert staged == new and current in ([old] if install else [old, new])
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert (
        digest(release.LIVE.resolve() / release.RUNTIME)
        == "09a9e32a1b31b60c73b11306ee8bb3c2a2ae3ddc6628011e0be075fc75d8b6b6"
    )
    for name in release.service.FILES:
        p = release.APP / name
        assert digest(release.secure(WORK / "app" / name)) == digest(CHANGES.get(p, p))
    print("delta", sorted(k for k in new if current[k] != new[k]), flush=True)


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
        assert re.fullmatch(r"buddy31-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
