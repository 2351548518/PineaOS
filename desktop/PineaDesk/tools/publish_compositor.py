"""One coordinated SDK, compositor and ambient release. Run only from the root-owned staging tree."""

from pathlib import Path
import json, os, signal, sys, tempfile

ROOT = Path(__file__).resolve().parents[1]
PROJECTS = ROOT.parent / "projects"
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app"), str(PROJECTS / "PineaSDK/tools")]
from publish import LIVE, prepare_release, switch
from install import APP, FILES, install, digest, SRC, BACKUP
from verify_buddy import maintenance
from activate import idle, wait_home
from migrate_session import verify, ctl

SHELL = ("main.py", "session.py", "client.py", "buddy_io.py", "motion.py")
GO = APP.parent / "minicpm_go"
FILES20 = {APP / k: SRC / "app" / k for k in SHELL}
FILES20[APP / "libpineadesk_blit.so"] = SRC / "native/libpineadesk_blit.so"
for k in ("ambient_sensor.py", "pet_vision.py"):
    FILES20[GO / k] = PROJECTS / "MiniCPM_Go/app" / k


def secure(p):
    assert p.resolve(strict=True) == p and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022, p
    return p


def preflight():
    assert __debug__ and os.getuid() == 0 and LIVE.is_symlink()
    for p in (APP, GO, BACKUP, ROOT, PROJECTS, LIVE.parent):
        secure(p)
    assert not BACKUP.stat().st_mode & 0o077
    for dst, src in FILES20.items():
        assert secure(dst).is_file() and secure(src).is_file()
        assert dst.stat().st_mode & 0o777 == 0o644
        if src.suffix == ".py":
            compile(src.read_bytes(), str(src), "exec")
    for name in FILES:
        if name not in SHELL:
            assert digest(APP / name) == digest(SRC / "app" / name), name
    assert digest(APP / "native_blit.py") == digest(SRC / "native/native_blit.py")


def change(previous, dest, data, expected, deploy):
    secure(previous)
    secure(dest)
    with maintenance():
        token = idle()
        assert LIVE.resolve() == previous and all(digest(k) == expected[k] for k in data)
        old = {k: k.read_bytes() for k in data}
        restarted = False
        try:
            for path, b in data.items():
                install(path, b)
                assert path.read_bytes() == b
            switch(dest)
            assert LIVE.resolve() == dest and token == idle()
            os.kill(token[0], signal.SIGINT)
            restarted = True
            new = wait_home(token)
            if deploy:
                verify(new)
        except BaseException:
            for path, b in old.items():
                install(path, b)
            if LIVE.resolve() != previous:
                switch(previous)
            if restarted:
                # Only recover the graphical session after a failed renderer handoff.
                ctl("restart", "pineadesk")
                wait_home(token)
            raise


def publish():
    preflight()
    previous, dest = prepare_release()
    assert previous and previous != dest
    save = Path(tempfile.mkdtemp(dir=BACKUP, prefix="perf20-"))
    old, new = {}, {}
    for dst, src in FILES20.items():
        file = save / dst.name
        install(file, dst.read_bytes(), 0o600)
        assert digest(file) == digest(dst)
        old[dst.name] = digest(file)
        new[dst.name] = digest(src)
    info = dict(previous=previous.name, dest=dest.name, old=old, new=new)
    install(save / "release.json", json.dumps(info, sort_keys=True).encode(), 0o600)
    print("Rollback", save, flush=True)
    change(
        previous,
        dest,
        {k: v.read_bytes() for k, v in FILES20.items()},
        {k: old[k.name] for k in FILES20},
        True,
    )
    print("Published", dest.name, "previous", previous.name)


def rollback(name):
    assert __debug__ and os.getuid() == 0 and name.startswith("perf20-") and Path(name).name == name
    save = secure(BACKUP / name)
    info = json.loads(secure(save / "release.json").read_text())
    previous, dest = (LIVE.parent / info[k] for k in ("previous", "dest"))
    for p in (previous, dest):
        assert p.parent == LIVE.parent and p.name.startswith("rust-")
    for k in FILES20:
        secure(k)
        assert digest(secure(save / k.name)) == info["old"][k.name]
    change(
        dest,
        previous,
        {k: (save / k.name).read_bytes() for k in FILES20},
        {k: info["new"][k.name] for k in FILES20},
        False,
    )
    print("Restored", previous.name)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("run without -O")
    if sys.argv[1:] == ["--check"]:
        preflight()
    elif sys.argv[1:] == ["--idle-reload"]:
        publish()
    elif len(sys.argv) == 3 and sys.argv[1] == "--idle-rollback":
        rollback(sys.argv[2])
    else:
        raise SystemExit("use --check, --idle-reload or --idle-rollback perf20-<id>")
