"""Rollback-protected native raster, VO, artwork and capture handoff update."""

import json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_camera_adapter as prior
from publish_camera_adapter import APP, CHANGES, SO, release, pair, digest

release.TAG = "desktop29-"
for name in ("desktop_ui.py", "motion.py"):
    CHANGES[APP / name] = release.SRC / "app" / name
PINS = Path(__file__).with_name("pins_raster.json")


def check(install=False):
    prior.board()
    pair.check()
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert (
        digest(release.LIVE.resolve() / release.RUNTIME)
        == "09a9e32a1b31b60c73b11306ee8bb3c2a2ae3ddc6628011e0be075fc75d8b6b6"
    )
    pins = json.loads(release.secure(PINS).read_bytes())
    old, new = pins["old"], pins["new"]
    staged = {release.slot(p): digest(s) for p, s in CHANGES.items()}
    current = {release.slot(p): digest(p) for p in CHANGES}
    assert old != new and set(old) == set(new)
    assert staged == new, sorted(k for k, v in staged.items() if new.get(k) != v)
    assert current == old or (not install and current == new), "Wrong current release"
    assert not any(
        (Path("/run/pineadesk") / ("strict-" + k)).exists() for k in ("loop", "wm", "display", "vo")
    )
    print("delta", sorted(k for k in current if current[k] != new[k]), flush=True)


def healthy(previous, native, publishing):
    token = prior.prior.prior.watch(previous, native, publishing)
    if digest(release.FRONT) == digest(CHANGES[release.FRONT]):
        prior.prior.measure(token[0])
        assert all(digest(p) == digest(s) for p, s in CHANGES.items())
    return token


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    args = sys.argv[1:]
    if args == ["--check"]:
        check()
    elif args == ["--idle-install"]:
        check(True)
        release.healthy = healthy
        release.publish()
    elif len(args) >= 2 and args[0] in ("--check-restore", "--idle-restore"):
        prior.board()
        assert all(re.fullmatch("desktop29-[a-z0-9_]{8}", s) for s in args[1:])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
