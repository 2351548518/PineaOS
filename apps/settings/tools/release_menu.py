"""Paired settings release, run in build/desk58. Only two program files change."""

from pathlib import Path
import fcntl, json, os, sys, subprocess, zipfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1] / "tools"))
import release_navigation as release

r, v = release.r, release.v
live = Path("/opt/pineacam/apps16").resolve(strict=True)
files = ("settings/libapp.so", "sdk/pinea_runtime.py")
modes = (0o755, 0o644)
archive = here / "backup58.zip"
old = (
    "029058b9c316523e705960083818e4a8d2540fe2f75919fbcc47854086a0e730",
    "47c2d9cebbf6a9ae5519a507e625c43898f2a21b369e876124e1e5a483ac24ff",
)
new = (
    "3d5f712ae1a528ecef9bf4dcd54b327825f93e5da1f9960270dfa3dabce4ad95",
    "bfd4c901e700a33d220bfe30b121bbb958203aba53ddc5bf719caa23cf4c0362",
)


def sha(data):
    return tuple(map(v.sha, data))


def read(root):
    res = []
    for name in files:
        p = v.secure(root / name)
        assert p.is_file() and p.stat().st_nlink == 1
        if root == live:
            assert p.stat().st_mode & 0o7777 == modes[len(res)]
        res.append(p.read_bytes())
    assert res[0][:6] == b'\x7fELF\x02\x01' and res[0][18:20] == b'\xb7\x00'
    compile(res[1], files[1], "exec")
    return res


def backup():
    assert not archive.exists()
    before = read(live)
    assert sha(before) == old
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, data in zip(files, before):
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(dict(zip(files, old))))
    with archive.open("rb") as fd:
        os.fsync(fd.fileno())
    assert sha(saved()) == old and sha(read(live)) == old
    print("Backup SHA256", v.sha(archive.read_bytes()))


def saved():
    with zipfile.ZipFile(v.secure(archive)) as z:
        assert z.testzip() is None
        before = [z.read(n) for n in files]
    assert sha(before) == old
    return before


def verify(root):
    subprocess.run(
        [sys.executable, "-IB", str(here / "check_menu.py"), str(root)], check=True, timeout=30
    )


def change(restore):
    from verify_buddy import maintenance

    expected = old if restore else new
    target = saved() if restore else read(here / "new")
    assert sha(target) == expected
    if not restore:
        saved()
        verify(here / "new")
    original = read(live)
    before = sha(original)
    assert (restore and all(b in (o, n) for b, o, n in zip(before, old, new))) or before == old
    if before == expected:
        return
    with maintenance():
        token = release.ready(restore, {v.sha(r.FRONT.read_bytes())})
        home = str(token[0]) + " home"
        assert sha(read(live)) == before
        touched = []
        restarted = False

        def guard():
            release.quiet(home)

        try:
            for i in (0, 1):
                guard()
                if before[i] == expected[i]:
                    continue
                p = live / files[i]
                assert v.sha(v.secure(p).read_bytes()) == before[i]
                touched.append(i)
                v.atomic(p, target[i], modes[i], guard)
            assert sha(read(live)) == expected
            guard()
            restarted = True
            r.restart(token)
            assert v.system("is-active", "pineadesk.service") == "active"
            assert sha(read(live)) == expected
            if not restore:
                verify(live)
        except BaseException:
            for i in reversed(touched):
                p = live / files[i]
                assert v.sha(v.secure(p).read_bytes()) in (expected[i], before[i])
                v.atomic(p, original[i], modes[i])
            assert sha(read(live)) == before
            if restarted:
                v.system("restart", "pineadesk.service")
            raise
    print("Restored" if restore else "Installed", v.BOARD.read_text().strip())


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0 and live == r.SDK.parent
    os.umask(0o077)
    v.secure(here)
    with (here / "publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == "backup":
            backup()
        elif cmd == "install":
            change(False)
        elif cmd == "restore":
            change(True)
        elif cmd == "verify":
            saved()
            now = sha(read(live))
            assert now in (old, new)
            if now == new:
                verify(live)
            assert v.system("is-active", "pineadesk.service") == "active"
            print("Verified", "new" if now == new else "original", v.BOARD.read_text().strip())
        else:
            raise SystemExit("Use backup, install, verify, restore")
