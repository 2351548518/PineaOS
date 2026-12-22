"""Install or roll back only the paired companion worker at an idle home screen."""

import sys, os, time, tempfile, json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESK = ROOT.parents[1] / "desk"
sys.path.insert(0, str(DESK / "tools"))
from verify_buddy import maintenance, idle, state, UI, read, MediaLease, DEVICE_OPEN, pressed
from install import install, digest, BACKUP
from device import lamp, counts

GO = Path("/maixapp/apps/minicpm_go")
STAMP = "/usr/local/lib/python3.13/site-packages/maix/_maix.so"
FILES = ("_ambient_frame.so", "_ambient_isp.so", "ambient_sensor.py")
OLD = dict(
    zip(FILES, [None, None, "7846a403932f997400f71c0e11d9aee75e1e950878c4c9fcf8abf40594a253e6"])
)


def secure(f):
    assert f.resolve(strict=True) == f and f.stat().st_uid == 0 and not f.stat().st_mode & 0o022, f
    return f


def current():
    result = {}
    for name in FILES:
        target = GO / name
        assert not target.is_symlink()
        result[name] = digest(secure(target)) if target.exists() else None
    return result


def check():
    assert __debug__ and os.getuid() == 0
    for d in [ROOT, ROOT / "app", GO, BACKUP, DESK]:
        secure(d)
    assert not BACKUP.stat().st_mode & 0o077
    assert (
        digest(secure(Path(STAMP)))
        == "881dbf5b09e61b1f8457f4019884874e149cce0d784ecc31f88053d07c01b018"
    )
    assert (
        digest(secure(GO / "pet_vision.py"))
        == "c40a4d8d73c6714d7f1f6127432600df8cebd9c6bb64862dbe32a0ac91c63ee1"
    )
    assert not Path("/run/pineadesk/strict-camera").exists()
    after = {k: digest(secure(ROOT / "app" / k)) for k in FILES}
    for k in FILES[:2]:
        elf = (ROOT / "app" / k).read_bytes()
        assert elf[:6] == b"\x7fELF\2\1" and elf[18:20] == b"\xb7\0"
    compile((ROOT / "app" / FILES[-1]).read_bytes(), FILES[-1], "exec")
    print("Checked", after, flush=True)
    return after


def swap(folder, before, after):
    with maintenance() as pref:
        token = idle()
        assert pref.get("mode") in ("local", "cloud") and current() == before
        if folder == ROOT / "app":
            snap = Path(tempfile.mkdtemp(dir=BACKUP, prefix="sensor23-"))
            for name, sha in before.items():
                if sha:
                    install(snap / name, (GO / name).read_bytes(), 0o600)
                    assert digest(snap / name) == sha
            install(snap / "release.json", json.dumps(dict(old=before, new=after)).encode(), 0o600)
            print("Snapshot", snap.name, flush=True)
        prior = {name: (GO / name).read_bytes() if sha else None for name, sha in before.items()}

        def put(name, data):
            if data is None:
                assert name in FILES[:2] and not (GO / name).is_symlink()
                (GO / name).unlink(missing_ok=True)
            else:
                install(GO / name, data)

        try:
            for name in FILES:
                if before[name] == after[name]:
                    continue
                data = None
                if after[name]:
                    src = secure(folder / name)
                    assert digest(src) == after[name]
                    data = src.read_bytes()
                put(name, data)
            assert idle() == token and current() == after
        except BaseException:
            for name, data in prior.items():
                put(name, data)
            assert current() == before
            raise
    return token


def validate(token):
    last = None
    spans = 0
    with DEVICE_OPEN() as touch:
        for _ in range(85):
            assert not pressed(touch.fileno()) and state() == str(token[0]) + " home"
            assert lamp() > 0 and counts() > 0
            time.sleep(0.25)
            data = Path("/proc/ax_proc/isp/info").read_text().splitlines()
            fps = next(
                (
                    float(data[i + 1].split()[0])
                    for i, x in enumerate(data)
                    if x.startswith("curtFps")
                ),
                0.0,
            )
            if not 19.8 <= fps <= 20.2:
                continue
            camera = MediaLease().token_at_path()
            if not camera or camera != read(UI / ".buddy-media") or camera[2] != str(token[0]):
                continue
            if last != camera:
                last = camera
                spans = 0
            spans += 1
            if spans >= 16:
                print(
                    "Live", token[0], "sensor", fps, "same lease, desktop and display", flush=True
                )
                return
    raise RuntimeError("sensor did not settle")


def rollback(name, check_only):
    assert Path(name).name == name and name.startswith("sensor23-")
    folder = secure(BACKUP / name)
    meta = json.loads(secure(folder / "release.json").read_text())
    assert meta["new"] == current() and meta["old"] == OLD
    for k, h in OLD.items():
        if h:
            assert digest(secure(folder / k)) == h
    if not check_only:
        swap(folder, meta["new"], OLD)
    print("Verified backup", name)


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--check"]:
        check()
        assert current() == OLD
    elif sys.argv[1:] == ["--idle-install"]:
        after = check()
        token = swap(ROOT / "app", OLD, after)
        validate(token)
    elif len(sys.argv) == 3 and sys.argv[1] in ("--check-restore", "--idle-restore"):
        rollback(sys.argv[2], sys.argv[1] == "--check-restore")
    else:
        raise SystemExit("use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
