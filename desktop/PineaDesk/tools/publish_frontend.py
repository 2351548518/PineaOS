"""Atomic file replacements for the paired Linux shell. Restart graphics only at idle."""

import importlib, json, os, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tools"), str(ROOT / "app")]
from publish_compositor import (
    secure,
    BACKUP,
    APP,
    GO,
    LIVE,
    PROJECTS,
    SRC,
    install,
    digest,
    idle,
    wait_home,
    maintenance,
    ctl,
    switch,
)
import migrate_session as service
import gesture_runner
from device import only, state, lamp, counts

MANAGER = service.MANAGER
FRONT = MANAGER.with_name("frontend21")
STAGE = SRC / "native"
PREVIOUS = "rust-73a882c_"
RUNTIME = "sdk/pinea_runtime.py"
CHANGES = {
    APP / n: SRC / "app" / n
    for n in (
        "main.py",
        "system_pages.py",
        "shade.py",
        "quick_panel.py",
        "exclusive_pet.py",
        "routine.py",
    )
}
CHANGES.update({APP / n: STAGE / n for n in ("native_blit.py", "libpineadesk_blit.so")})
CHANGES.update(
    {
        GO / "gesture_runner.py": PROJECTS / "MiniCPM_Go/app/gesture_runner.py",
        GO / "observe.py": PROJECTS / "MiniCPM_Go/app/observe.py",
        FRONT: STAGE / "frontend21",
        MANAGER: STAGE / "pineadesk-session21",
    }
)

TAG = "native21-"
EXTRA = ()


def slot(f):
    return "go-main.py" if f == GO / "main.py" else f.name


def preflight():
    assert LIVE.is_symlink()
    for folder in (APP, BACKUP, MANAGER.parent, GO, STAGE, LIVE.parent):
        secure(folder)
    assert not BACKUP.stat().st_mode & 0o077
    manifest = json.loads(secure(STAGE / "frontend21.json").read_text())
    assert manifest["elf"] == digest(STAGE / "frontend21")
    assert digest(Path("/usr/local/lib/libpython3.13.so")) == manifest["libpython"]
    assert {"main.py", "shade.py", "quick_panel.py", "native_blit.py"} <= set(manifest["modules"])
    for n, sha in manifest["modules"].items():
        assert Path(n).name == n and n.endswith(".py")
        assert digest(secure(CHANGES.get(APP / n, APP / n))) == sha, n
    for dst, src in CHANGES.items():
        assert secure(src).is_file()
        if dst.exists():
            secure(dst)
        else:
            assert not dst.is_symlink() and dst in (
                APP / "quick_panel.py",
                APP / "shade.py",
                FRONT,
                *EXTRA,
            )
        if src.suffix == ".py":
            compile(src.read_bytes(), src.name, "exec")
    for n in ("gesture_runner.py", "observe.py"):
        assert digest(CHANGES[GO / n]) in CHANGES[APP / "exclusive_pet.py"].read_text()
    page = digest(secure(LIVE.resolve(strict=True) / "benchmark/libapp.so"))
    assert all(page in CHANGES[p].read_text() for p in (GO / "observe.py", APP / "routine.py"))
    for prog in (MANAGER, FRONT):
        subprocess.run([CHANGES[prog], "--check"], check=True, timeout=15)
    staged = secure(PROJECTS / "PineaSDK/app/pinea_runtime.py")
    compile(staged.read_bytes(), "pinea_runtime.py", "exec")
    current = secure(LIVE.resolve(strict=True))
    assert current.parent == LIVE.parent and current.name.startswith("rust-")
    if current.name == PREVIOUS:
        assert (
            digest(current / RUNTIME)
            == "c03a959ba7c7208a1623462b5412b2584c91fb5dee86df30bdca403bf01a9c70"
        )
        assert (
            digest(GO / "gesture_runner.py")
            == "17ea351b792a7e5d3bb79e37bd8aeb4de2ce696a1612f5ac580c03d6d683eb9d"
        )
    assert len(list(current.glob("*/libapp.so"))) == 51
    return current, staged


def reload_owner():
    importlib.reload(gesture_runner)


def healthy(prev, native, publishing):
    reload_owner()
    ctl("restart", "pineadesk")
    owner = wait_home(prev)
    assert os.path.samefile(
        "/proc/%d/exe" % owner[0], FRONT if native else "/usr/local/bin/python3"
    )
    if native:
        if publishing:
            service.EXE = CHANGES[MANAGER]
            service.verify(owner)
        assert str(APP / "libpineadesk_blit.so") in Path("/proc", str(owner[0]), "maps").read_text()
    for i in range(20):
        assert (
            only("pinea_desk") == owner
            and state() == str(owner[0]) + " home"
            and lamp() > 0
            and counts() > 0
        )
        time.sleep(0.15)
    return owner


def replace(before, after, files, src, expected, native):
    assert before == LIVE.resolve() and before.parent == after.parent == LIVE.parent
    assert all(
        f.resolve() == f and (digest(f) if f.is_file() else None) == expected[slot(f)]
        for f in files
    )
    with maintenance():
        token = idle()
        save = Path(tempfile.mkdtemp(dir=BACKUP, prefix=TAG))
        print("Snapshot", save.name, flush=True)
        assert len({slot(f) for f in files}) == len(files)
        original = {}
        for f in files:
            if f.exists():
                install(save / slot(f), secure(f).read_bytes(), 0o600)
                assert digest(save / slot(f)) == expected[slot(f)]
            original[slot(f)] = expected[slot(f)]
        updated = {slot(f): digest(secure(p)) if p else None for f, p in src.items()}
        info = dict(old=original, new=updated, previous=before.name, dest=after.name)
        install(save / "release.json", json.dumps(info, sort_keys=True).encode(), 0o600)

        def write(f, path):
            if path is None:
                assert (
                    f in (APP / "quick_panel.py", APP / "shade.py", FRONT, *EXTRA)
                    and not f.is_symlink()
                )
                f.unlink(missing_ok=True)
            else:
                install(f, path.read_bytes(), 0o755 if f in (MANAGER, FRONT) else 0o644)

        rebooted = False
        try:
            # Replacing a running ELF makes /proc/<pid>/exe end in " (deleted)".
            # Check the *old* foreground while its path is still valid; swap
            # binaries last, without relaxing the normal exact identity check.
            def update(f):
                if original[slot(f)] != updated[slot(f)]:
                    write(f, src[f])
                assert (digest(f) if f.exists() else None) == updated[slot(f)]

            for f in src:
                if f not in (FRONT, MANAGER):
                    update(f)
            assert token == idle()
            rebooted = True
            update(MANAGER)
            update(FRONT)
            if before != after:
                switch(after)
            now = healthy(token, native, src is CHANGES)
            print("Healthy", now[0], after.name, flush=True)
        except BaseException:
            for f in files:
                if (digest(f) if f.exists() else None) != original[slot(f)]:
                    write(f, save / slot(f) if original[slot(f)] else None)
            if LIVE.resolve() != before:
                switch(before)
            if rebooted:
                reload_owner()
                ctl("restart", "pineadesk")
                wait_home(token)
            raise


def publish():
    current, staged = preflight()
    dest = current
    if digest(staged) != digest(current / RUNTIME):
        dest = Path(tempfile.mkdtemp(dir=LIVE.parent, prefix="rust-"))
        for p in current.iterdir():
            assert not p.is_symlink() and p.is_dir()
            shutil.copytree(p, dest / p.name)
        install(dest / RUNTIME, staged.read_bytes())
        assert digest(dest / RUNTIME) == digest(staged)
        dest.chmod(0o755)
    expected = {slot(f): digest(f) if f.is_file() else None for f in CHANGES}
    replace(current, dest, CHANGES, CHANGES, expected, True)


def snapshot(name):
    assert Path(name).name == name and name.startswith(TAG)
    save = secure(BACKUP / name)
    info = json.loads(secure(save / "release.json").read_text())
    prev = secure(LIVE.parent / info["previous"])
    dest = secure(LIVE.parent / info["dest"])
    assert prev.parent == dest.parent == LIVE.parent
    assert prev.name.startswith("rust-") and dest.name.startswith("rust-")
    files = {f: src for f, src in CHANGES.items() if slot(f) in info["old"]}
    assert {slot(f) for f in files} == set(info["old"]) == set(info["new"])
    assert set(CHANGES) - set(files) in (set(), {GO / "observe.py", APP / "routine.py"})
    old = {f: secure(save / slot(f)) if info["old"][slot(f)] else None for f in files}
    for f, p in old.items():
        if p:
            assert digest(p) == info["old"][slot(f)]
    return dest, prev, old, info["new"]


def restore(names, check_only=False):
    """Newest first. Reconstruct all original files before a single restart."""
    assert names and len(names) == len(set(names))
    dest = cursor = LIVE.resolve(strict=True)
    original = {}
    expected = {}
    for name in names:
        current, previous, old, new = snapshot(name)
        assert current == cursor, "Unexpected release order"
        for f, p in old.items():
            if f not in original:
                expected[slot(f)] = digest(secure(f)) if f.exists() else None
                assert not f.is_symlink()
                have = expected[slot(f)]
            else:
                have = digest(original[f]) if original[f] else None
            assert new[slot(f)] == have, "Version mismatch: " + slot(f)
            original[f] = p
        cursor = previous
    assert len(list(cursor.glob("*/libapp.so"))) == 51
    print(
        "Verified rollback",
        len(names),
        "snapshots",
        len(original),
        "files",
        dest.name,
        "->",
        cursor.name,
    )
    if not check_only:
        replace(dest, cursor, original, original, expected, bool(original[FRONT]))


if __name__ == "__main__":
    if not __debug__ or os.getuid() != 0:
        raise SystemExit(2)
    if sys.argv[1:] == ["--check"]:
        preflight()
    elif sys.argv[1:] == ["--idle-install"]:
        publish()
    elif len(sys.argv) >= 3 and sys.argv[1] in ("--idle-restore", "--check-restore"):
        restore(sys.argv[2:], sys.argv[1] == "--check-restore")
    else:
        raise SystemExit(
            "use --check, --idle-install, --check-restore or --idle-restore native21-<id> ..."
        )
