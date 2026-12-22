"""Pinned migration to native window state with a full renderer rollback."""

import sys, os, time, struct
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_session import APP, CHANGES, SO, release, pair, digest, NEW_PLANE

release.TAG = "window26-"
OLD = {
    SO: NEW_PLANE,
    release.FRONT: "8f2dcd85a31ca70c6ff9cc904bd900bdf0e54ce6612244c8c9f85c646b870c94",
    APP / "main.py": "d899ac9cd7becb55ecf3b043b2daa84124397e77f100b8334ce5ec348423fbc0",
    APP / "shade.py": "28fbd71a94fb665ed5ef3c3bea720c80ef2c22e7c98c59c395a5c2cd3fc90673",
    APP / "shell_core.py": "347536312019f2989af43ea6e4eb8837365d53ca6bf387c6f63a1b6d0c3329ac",
}


def check(install=False):
    pair.check()
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert (
        digest(CHANGES[release.FRONT])
        == "ab1030483cc8729980b3cc4ab99a6d2b4c7f802b16674c33384a14841f9dc660"
    )
    assert digest(CHANGES[SO]) == "8df8211bc30d6bb36f01a99b2dd2976a38ca90449ff108f16c91a7bf97223e3a"
    delta = {p for p, s in CHANGES.items() if digest(p) != digest(s)}
    if delta == {SO}:
        assert digest(SO) == "22dec5a72fd2f9925eb28246f5bf772a492dd0c674f75a2decf9576c245f44cd"
    elif install or delta:
        assert delta == set(OLD), delta
        for p, h in OLD.items():
            assert digest(p) == h, p.name
    print("delta", sorted(p.name for p in delta), flush=True)


def sample(pid):
    path = Path("/run/pineadesk/wm26")
    for _ in range(20):
        try:
            r = struct.unpack("=11Q", path.read_bytes())
            if (
                r[:2] == (26, pid)
                and r[2] % 2 == 0
                and r[4]
                and r[5]
                and 0 <= 1000 * time.monotonic() - r[3] < 2000
            ):
                return r
        except (OSError, struct.error):
            pass
        time.sleep(0.1)
    raise RuntimeError("Window manager heartbeat missing")


def watch(previous, native, publishing):
    token = original(previous, native, publishing)
    if digest(release.FRONT) == digest(CHANGES[release.FRONT]):
        a = sample(token[0])
        time.sleep(0.7)
        b = sample(token[0])
        assert b[2] > a[2] and b[8:] == (0, 0, 0)
        print("Native WM verified, frame decisions", b[5], "pulse delta", b[2] - a[2], flush=True)
    return token


original = release.healthy
if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--check"]:
        check()
    elif sys.argv[1:] == ["--idle-install"]:
        check(True)
        release.healthy = watch
        release.publish()
    elif len(sys.argv) >= 3 and sys.argv[1] in ("--check-restore", "--idle-restore"):
        pair.restore(sys.argv[2:], sys.argv[1] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
