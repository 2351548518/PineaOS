"""Atomic update of the paired renderer and the camera adapter. No boot changes."""

import sys, os, re
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_camera_handoff as prior
from publish_camera_handoff import APP, CHANGES, SO, release, pair, digest

release.TAG = "desktop28-"
BASE = release.LIVE.parent / "rust-urzos_b_"
CAM = BASE / "camera" / "capture_adapter.py"
CHANGES[CAM] = release.PROJECTS / "camera" / "app" / CAM.name
for name in ("buddy.py", "buddy_ui.py"):
    CHANGES[APP / name] = release.SRC / "app" / name

OLD = {
    release.FRONT: prior.NEW,
    APP / "main.py": "b118f62a6957026b8483fdb75c37ea65771ac859f76b93e42d88919e9b412eca",
    APP / "buddy.py": "44db4f4c3b680d499a67bd2b7e2f941db990617736c8463fd386595a5ced9b21",
    APP / "buddy_ui.py": "c0e00e4d76438516d4ce8a63578e2c3fce5fa01181869ef38cb280929a1fe5f4",
    APP / "quick_panel.py": "dadc35db6efec77d231c4d3eeb5043d57c99bc58794cad7038fee4e92c1f5604",
    APP / "shade.py": "8c0352e8988dc0754b91dae47ddc45bc935514347b3f6d10688a4d2b9aeeab9b",
    CAM: "a992e21c7c78ba45bd58440b27b3721b214ac887e30caaa34539fa4a1da5a302",
}
PRELOAD = {
    release.FRONT: "191527123b941e2b5841d0af131b6a1d5c9ce7766083af9243d19c05cc28ee98",
    APP / "main.py": "222ebff4d5ba5f30f80acb33cae98de6e367d8b5af2708bc2c5b87b1cdcd54c0",
}
NEW = "0bb204006a77156a10b0dd22d22e4d7dcf00237ca46c6b088e3193be8040840c"


def board():
    assert release.LIVE.is_symlink() and release.LIVE.resolve(strict=True) == release.secure(BASE)
    assert release.secure(CAM.parent).is_dir() and release.secure(CAM).is_file()


def check(install=False):
    board()
    pair.check()
    assert (
        digest(CHANGES[CAM]) == "a998caf32460cf28792621d55ebeeb7790378ab43e2b1fb0c1fbb1a92a1297e5"
    )
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert digest(CHANGES[SO]) == "8df8211bc30d6bb36f01a99b2dd2976a38ca90449ff108f16c91a7bf97223e3a"
    assert digest(CHANGES[release.FRONT]) == NEW
    delta = {p for p, s in CHANGES.items() if digest(p) != digest(s)}
    assert not Path("/run/pineadesk/strict-loop").exists()
    if install or delta:
        baseline = PRELOAD if delta == set(PRELOAD) else OLD
        assert delta == set(baseline), delta
        for path, h in baseline.items():
            assert digest(path) == h, path.name
    print("delta", sorted(p.name for p in delta), flush=True)


def healthy(previous, native, publishing):
    token = prior.prior.watch(previous, native, publishing)
    if digest(release.FRONT) == NEW:
        prior.measure(token[0])
        assert digest(CAM) == digest(CHANGES[CAM])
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
        board()
        assert all(re.fullmatch("desktop28-[a-z0-9_]{8}", s) for s in args[1:])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
