"""Deploy exactly the tested v58 -> v59 pair on the board. No directories/configs copied."""

import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1] / "tools"))
import release_navigation as release

r, v = release.r, release.v
live = Path("/opt/pineacam/apps16").resolve(strict=True)
archive = here / "backup59.zip"
# Install dependencies first. Restore in reverse order.
files = (
    "sdk/libpinea_host59.so",
    "settings/libapp.so",
    "settings/settings_adapter.py",
    "client.py",
    "sdk/pinea_runtime.py",
)
modes = (0o755, 0o755, 0o644, 0o644, 0o644)
old = (
    None,
    "3d5f712ae1a528ecef9bf4dcd54b327825f93e5da1f9960270dfa3dabce4ad95",
    "eb74c884e07c7cfbc1fe31d7c787ae74b34419dd36d778556e0e6e9529c07b94",
    "d4d5447531d9d086c4760c62a5e201a22f8129334f0226b1b5e2df28bd9086c9",
    "bfd4c901e700a33d220bfe30b121bbb958203aba53ddc5bf719caa23cf4c0362",
)
new = (
    "61e1924696007add36b1cebc24902af8adc9d36599e3112ac90ad61c02137d0c",
    "dfe827660a7b7d8f77fa4a321f1bdfa149de85333657820ef0d0f8b059d5604c",
    "1a9db6f1ab89d9f6e572b41afad3007f161ab26e483fcff687e007031598836e",
    "6d70259739d739c98056e6dd2f5d1636177b7628ae17a3ab65af05337ba0eb73",
    "7f3c144c85680c68de965024f96684aed63d348d6f14bdfabae562c7738e4421",
)


def sha(data):
    return tuple(v.sha(x) if x is not None else None for x in data)


def path(root, name):
    return (r.D if root == live and name == "client.py" else root) / name


def read(root):
    result = []
    for i, name in enumerate(files):
        p = path(root, name)
        v.secure(p.parent)
        assert not p.is_symlink()
        if old[i] is None and not p.exists():
            result.append(None)
            continue
        s = v.secure(p).stat()
        assert p.is_file() and s.st_nlink == 1
        if root == live:
            assert s.st_mode & 0o7777 == modes[i]
        data = p.read_bytes()
        if name.endswith(".py"):
            compile(data, name, "exec")
        else:
            assert data[:6] == b"\x7fELF\x02\x01" and data[18:20] == b"\xb7\x00"
        result.append(data)
    return result


def saved():
    with zipfile.ZipFile(v.secure(archive)) as z:
        assert z.testzip() is None and json.loads(z.read("manifest.json")) == dict(zip(files, old))
        data = [z.read(n) if h else None for n, h in zip(files, old)]
    assert sha(data) == old
    return data


def backup():
    data = read(live)
    assert sha(data) == old and sha(read(here / "new")) == new
    with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
        for name, blob in zip(files, data):
            if blob is not None:
                z.writestr(name, blob)
        z.writestr("manifest.json", json.dumps(dict(zip(files, old))))
    for p in (archive, here):
        fd = os.open(p, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    assert saved() == read(live)
    print("Backup SHA256", v.sha(archive.read_bytes()))


def verify(root):
    # A fallback ABI 16 render is valid at runtime but cannot certify this release.
    probe = """
import sys
from pathlib import Path
root = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(root / 'sdk'))
import pinea_runtime as rt
assert rt.ROOT == root and rt.native_host() is not None
with rt.Application('settings', adapter=object()) as page:
    assert page.window and len(page.frame()) == 640*480*3 and not page.errors
    assert sum(page.native_stats[:3]) > 0 and not page.native_stats[3]
assert not page.handle and not page.window
print('Rust host 59 loaded, rendered and closed')
"""
    subprocess.run([sys.executable, "-IB", "-c", probe, str(root)], check=True, timeout=15)
    subprocess.run(
        [sys.executable, "-IB", str(here / "check_menu.py"), str(root)], check=True, timeout=30
    )


def replace(i, blob, guard=None):
    p = path(live, files[i])
    if blob is None:
        assert i == 0 and not p.is_symlink()
        if p.exists():
            assert v.sha(v.secure(p).read_bytes()) == new[i]
            if guard:
                guard()
            release.remove(p)
    else:
        v.atomic(p, blob, modes[i], guard)


def change(restore):
    from verify_buddy import maintenance

    original = read(live)
    before = sha(original)
    expected = old if restore else new
    data = saved()
    if not restore:
        data = read(here / "new")
        verify(here / "new")
    assert sha(data) == expected
    if before == expected:
        return
    assert before == old or (restore and all(b in (o, n) for b, o, n in zip(before, old, new)))
    with maintenance():
        token = release.ready(restore, {v.sha(r.FRONT.read_bytes())})
        home = str(token[0]) + " home"

        def guard():
            release.quiet(home)

        assert sha(read(live)) == before
        touched = []
        restarted = False
        try:
            order = list(range(len(files)))
            for i in order[::-1] if restore else order:
                if before[i] == expected[i]:
                    continue
                guard()
                assert sha(read(live))[i] == before[i]
                touched.append(i)
                replace(i, data[i], guard)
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
                current = sha(read(live))[i]
                assert current in (before[i], expected[i])
                if current != before[i]:
                    replace(i, original[i])
            assert sha(read(live)) == before
            if restarted:
                v.system("restart", "pineadesk.service")
            raise
    print("Restored" if restore else "Installed", v.BOARD.read_text().strip())


if __name__ == "__main__":
    if not __debug__ or os.geteuid() != 0 or live != r.SDK.parent:
        raise SystemExit("Requires board, root and active assertions")
    os.umask(0o077)
    v.secure(here)
    with (here / "publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cmd = sys.argv[1]
        if cmd == "backup":
            backup()
        elif cmd in ("install", "restore"):
            change(cmd == "restore")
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
