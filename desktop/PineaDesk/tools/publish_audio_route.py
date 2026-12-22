"""Update PCM queue limits, Go pin and system display-page refresh as a unit."""

import json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_controls import release, base, CHANGES, pair, digest, healthy, WORK as PRIOR, CONF

WORK = release.SRC / "qa43"
release.TAG = "controls43-"
release.service.SRC = WORK
release.STAGE = WORK / "native"
release.PROJECTS = WORK
for dst, src in list(CHANGES.items()):
    if src.is_relative_to(PRIOR):
        CHANGES[dst] = WORK / src.relative_to(PRIOR)
CHANGES[release.APP / "session.py"] = WORK / "app/session.py"
CHANGES[release.GO / "main.py"] = WORK / "go/main.py"
SDK = base.prior.BASE
CHANGES[SDK / "local_chat/worker_adapter.py"] = WORK / "worker/worker_adapter.py"
CHANGES[SDK / release.RUNTIME] = WORK / "PineaSDK/app/pinea_runtime.py"


def check(install):
    base.prior.board()
    for folder in (
        WORK,
        WORK / "app",
        WORK / "go",
        WORK / "worker",
        WORK / "PineaSDK/app",
        WORK / "native",
        WORK / "helpers",
        SDK / "local_chat",
        SDK / "sdk",
        CONF.parent,
    ):
        release.secure(folder)
    pins = json.loads(
        release.secure(Path(__file__).with_name("pins_audio_route.json")).read_bytes()
    )
    old, new = pins["old"], pins["new"]
    prior = json.loads(release.secure(Path(__file__).with_name("pins_controls.json")).read_bytes())[
        "new"
    ]
    assert set(old) == set(new) == set(prior) | {"worker_adapter.py", "pinea_runtime.py"}
    assert all(old[k] == v for k, v in prior.items())
    current = {release.slot(p): digest(release.secure(p)) for p in CHANGES}
    staged = {release.slot(p): digest(release.secure(s)) for p, s in CHANGES.items()}
    assert len(staged) == len(CHANGES) and new == staged
    assert current in ([old] if install else [old, new]), sorted(
        k for k in new if current.get(k) != new[k]
    )
    assert (
        digest(Path("/opt/lib/libax_vo.so"))
        == "dd3912d331f173721fba0570876d2ec24ca4161af32d54ec311eae41669e42c9"
    )
    assert (
        digest(Path("/usr/share/alsa/alsa.conf"))
        == "ea7c6cedb7da16ba51a0fea3e960416a2240e29c1f5d42e475c1dfcd19eb74ee"
    )
    for name in release.service.FILES:
        p = release.APP / name
        assert digest(release.secure(WORK / "app" / name)) == digest(CHANGES.get(p, p))
    target, draft = release.preflight()
    assert target == SDK and draft == CHANGES[SDK / release.RUNTIME]
    assert "BACK_INPUT = 1" in draft.read_text()
    assert new["go-main.py"] in CHANGES[release.APP / "session.py"].read_text()
    print(
        "Checked",
        len(new),
        "files, delta",
        sorted(k for k in new if current[k] != new[k]),
        flush=True,
    )
    return current


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    args = sys.argv[1:]
    if args == ["--check"]:
        check(False)
    elif args == ["--idle-install"]:
        before = check(True)
        release.healthy = healthy
        # Use the same verified SDK directory. Both revised Python modules
        # are independent rollback entries, like the camera adapter in v28.
        release.replace(SDK, SDK, CHANGES, CHANGES, before, True)
    elif len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        base.prior.board()
        assert re.fullmatch(r"controls43-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
