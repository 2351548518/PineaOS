"""Paired six-pet release, at an idle home only. Keep the 31 staging tree intact."""

import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_offline_pet import base, CHANGES, digest, pair, release, previous

release.TAG = "pets32-"
WORK = release.SRC / "qa32"
release.STAGE = WORK / "native"
release.service.SRC = WORK
CHANGES[release.FRONT] = release.STAGE / "frontend21"
SHARED = ("buddy_cat.py", "buddy_cat.rgbz")
for name in (*SHARED, "buddy.py", "buddy_ui.py", "exclusive_pet.py", "overlay.py"):
    CHANGES[release.APP / name] = WORK / "app" / name
for name in (*SHARED, "pet.py"):
    CHANGES[release.GO / name] = WORK / "go" / name

# The two apps deliberately use the same module and companion sheet names.
# Give each live path its own entry in the snapshot and rollback transaction.
prior_slot = release.slot


def slot(path):
    if path.parent == release.GO and path.name in (*SHARED, "pet.py"):
        return "go-" + path.name
    return prior_slot(path)


release.slot = slot


def check(install=False):
    base.prior.board()
    for name in ("", "app", "go", "native"):
        release.secure(WORK / name)
    pins = json.loads(release.secure(Path(__file__).with_name("pins_pets.json")).read_bytes())
    old, new = pins["old"], pins["new"]
    staged = {slot(p): digest(release.secure(s)) for p, s in CHANGES.items()}
    current = {slot(p): digest(release.secure(p)) for p in CHANGES}
    assert len(staged) == len(CHANGES) and staged == new and set(old) == set(new)
    assert current in ([old] if install else [old, new]), sorted(
        k for k in current if current[k] != new[k]
    )
    assert all(new[k] == new["go-" + k] for k in SHARED)
    assert old["libdisplay24.so"] == new["libdisplay24.so"] == previous.NEW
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
    pair.check()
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
        assert re.fullmatch(r"pets32-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
