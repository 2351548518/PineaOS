"""One release for scoped foreground transactions and verified single-photo viewing."""

import json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from publish_audio_meter import release, base, CHANGES, pair, digest, healthy, WORK as PRIOR, CONF

WORK = release.SRC / "qa45"
release.TAG = "steps45-"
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


GO = WORK / "mgo/app"
for name in (
    "main.py",
    "harness.py",
    "schema.py",
    "chat_ui.py",
    "panel.py",
    "protocol.py",
    "live.py",
    "duplex.py",
    "libgoaudio.so",
):
    CHANGES[release.GO / name] = GO / name
CHANGES[release.APP / "client.py"] = WORK / "app/client.py"
SERVICE = Path("/opt/pineacam/minicpm-go")
CHANGES[SERVICE / "worker.py"] = WORK / "mgo/worker.py"
for name in ("harness.py", "schema.py"):
    CHANGES[SERVICE / "app" / name] = GO / name
EXTRA = (
    release.GO / "sequence.py",
    release.GO / "run_receipt.py",
    SERVICE / "app/sequence.py",
    SDK / "sdk/sdk_flow.py",
    SDK / "sdk/sdk_controls.py",
    SDK / "sdk/sdk_sequence.py",
    SDK / "sdk/sdk_native.py",
    SDK / "sdk/libgo_harness.so",
)
release.EXTRA += EXTRA
for dst in EXTRA:
    CHANGES[dst] = (WORK / "PineaSDK/app" if dst.parent == SDK / "sdk" else GO) / dst.name
CHANGES[release.GO / "pinyin.txt"] = GO / "pinyin.txt"
CHANGES[SDK / "camera/capture_adapter.py"] = WORK / "camera/capture_adapter.py"
CHANGES[SDK / "photos/libapp.so"] = WORK / "photos/libapp.so"
prior_slot = release.slot


def slot(f):
    if f == SERVICE / "app/sequence.py":
        return "service-sequence.py"
    if f == SDK / "photos/libapp.so":
        return "photos-libapp.so"
    return prior_slot(f)


release.slot = slot


def check(install):
    for p in (SERVICE, SERVICE / "app", GO, GO.parent):
        release.secure(p)
    assert (
        digest(release.secure(SERVICE / "minicpm-go"))
        == "4eba1cf4d785d2c38a138598589ee40f314974e57e840d15439b8b25feb81de2"
    )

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
        release.secure(Path(__file__).with_name("pins_photo_actions.json")).read_bytes()
    )
    old, new = pins["old"], pins["new"]
    prior = json.loads(
        release.secure(Path(__file__).with_name("pins_audio_meter.json")).read_bytes()
    )["new"]
    assert (
        set(old)
        == set(new)
        == set(prior) | {"pinyin.txt", "photos-libapp.so"} | {slot(f) for f in EXTRA}
    )
    assert all(old[k] == v for k, v in prior.items())
    current = {slot(p): (digest(release.secure(p)) if p.exists() else None) for p in CHANGES}
    assert not any(p.is_symlink() for p in CHANGES)
    staged = {release.slot(p): digest(release.secure(s)) for p, s in CHANGES.items()}
    assert len(staged) == len(CHANGES) and new == staged, sorted(
        k for k in new if staged.get(k) != new[k]
    )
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
    import ctypes

    lib = ctypes.CDLL(str(release.secure(GO / "libgoaudio.so")))
    assert lib.go_audio_version() == 2
    core = ctypes.CDLL(str(release.secure(WORK / "PineaSDK/app/libgo_harness.so")))
    assert core.gh_abi() == 1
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
        # The system process starts worker.py anew for each job.
        # Leave it and the active SDK tree running.
        release.replace(SDK, SDK, CHANGES, CHANGES, before, True)
    elif len(args) == 2 and args[0] in ("--check-restore", "--idle-restore"):
        base.prior.board()
        assert re.fullmatch(r"steps45-[a-z0-9_]{8}", args[1])
        pair.restore(args[1:], args[0] == "--check-restore")
    else:
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
