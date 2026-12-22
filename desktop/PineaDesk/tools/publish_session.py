"""Update only the session host and matching built-in sources after an idle check."""

import json, os, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_renderer import APP, CHANGES, SRC, SO, digest, release, pair

release.TAG = "recovery25-"
for name in ("buddy_io.py", "retained.py", "native_return.py"):
    CHANGES[APP / name] = SRC / "app" / name

ORIGINAL = {
    release.FRONT: "59f02edcfda097641980ab33668ed8dcdf51c4f1606c6fc01b3affdaeeeeb153",
    APP / "main.py": "a88e15589272bf86327b514c3951aa01eea2ba97958cfed070a993b9684af094",
    APP / "buddy_io.py": "1738471b79e70893d55674dfd484a587992919e738868dc10cee9b917d9eb769",
    APP / "native_return.py": "744f6c8d7a9bc66c130335ec9262fd580021353182ce64fdc970f3f62b037770",
    APP / "retained.py": "fd0b562ed67073d9535909c58668dd81f0239ad69c96719e46f01eb79139bd7d",
}

OLD_PLANE = "131b4ba73668d537d1ed533c215052c9905d81dda5a297702f18b9d777a32513"
NEW_PLANE = "e7fe3a0ba4a3307220dfd4cd57e99a2eeade58fbb60a7994a36033effb5338d1"


def check(install=False):
    pair.check()
    assert digest(SO) in (OLD_PLANE, NEW_PLANE)
    assert digest(CHANGES[SO]) == NEW_PLANE
    assert (
        digest(CHANGES[release.FRONT])
        == "8f2dcd85a31ca70c6ff9cc904bd900bdf0e54ce6612244c8c9f85c646b870c94"
    )
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    modules = json.loads((SRC / "native/frontend21.json").read_text())["modules"]
    assert all(p.name in modules for p in ORIGINAL if p != release.FRONT)
    delta = {p for p, s in CHANGES.items() if digest(p) != digest(s)}
    if install:
        assert delta
    if SO in delta:
        assert digest(SO) == OLD_PLANE
    if delta - {SO}:
        assert delta - {SO} == set(ORIGINAL), delta
        for p, sha in ORIGINAL.items():
            assert digest(p) == sha, p.name
    print("delta", sorted(p.name for p in delta), flush=True)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--check"]:
        check()
    elif sys.argv[1:] == ["--idle-install"]:
        check(True)
        release.publish()
    elif len(sys.argv) >= 3 and sys.argv[1] in ("--check-restore", "--idle-restore"):
        pair.restore(sys.argv[2:], sys.argv[1] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
