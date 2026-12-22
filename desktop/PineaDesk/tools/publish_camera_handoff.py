"""Publish camera handoff and native desktop loop at idle with pinned rollback."""

import os, struct, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish_window_manager as prior
from publish_window_manager import APP, CHANGES, SO, release, pair, digest

release.TAG = "desktop27-"
OLD = {
    release.FRONT: "ab1030483cc8729980b3cc4ab99a6d2b4c7f802b16674c33384a14841f9dc660",
    APP / "main.py": "55f2d82764d798417e9594c42124da8f511a421955360250273f168a29239675",
    APP / "session.py": "c0c482d5b1f97474662460c03f58cdd7c6135e5d3ee08da399a8013876a5befe",
}
FIRST = {
    release.FRONT: "aa7066562272f40d9f44137822eb48fa9affbf0c4dabe8b7bcf4d5bcc145a762",
    APP / "main.py": "f0b8029c704076edc8fec78129de1c7885359eaf87cb41e91c701e22240baf2f",
}
NEW = "a0492357cde6120471a9aebc6050749ab442df1d6ff73eb4afa26b3e0173438e"


def check(install=False):
    pair.check()
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert digest(CHANGES[SO]) == "8df8211bc30d6bb36f01a99b2dd2976a38ca90449ff108f16c91a7bf97223e3a"
    assert digest(CHANGES[release.FRONT]) == NEW
    delta = {p for p, s in CHANGES.items() if digest(p) != digest(s)}
    assert not Path("/run/pineadesk/strict-loop").exists()
    if install or delta:
        baseline = FIRST if delta == set(FIRST) else OLD
        assert delta == set(baseline), delta
        for path, h in baseline.items():
            assert digest(path) == h, path.name
    print("delta", sorted(p.name for p in delta), flush=True)


def measure(pid):
    f = Path("/run/pineadesk/loop27")
    assert release.secure(f).is_file() and not f.stat().st_mode & 0o077
    for _ in range(15):
        a = f.read_bytes()
        if len(a) == 56 and f.read_bytes() == a:
            r = struct.unpack("=7Q", a)
            if r[:2] == (27, pid) and r[2] > 0:
                print("Native loop PID, samples, down, up, swipes, releases", *r[1:], flush=True)
                return r
        time.sleep(0.25)
    raise RuntimeError("No native event loop progress")


def healthy(previous, native, publishing):
    token = prior.watch(previous, native, publishing)
    if digest(release.FRONT) == NEW:
        measure(token[0])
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
    elif args == ["--live"]:
        pid, label = Path("/run/pineadesk/state").read_text().split()
        assert label == "home"
        r = measure(int(pid))
        assert r[3] and r[4] and r[6]
    elif len(args) >= 2 and args[0] in ("--check-restore", "--idle-restore"):
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit(
            "Use --check, --idle-install, --live, --check-restore NAME or --idle-restore NAME"
        )
