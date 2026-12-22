"""Board-only v53 release. --backup, then --desk/--agent/--verify/--restore ID.

Only pinned program paths are in scope. A durable intent covers interrupted
renames, even if a service never restarts or the unpacked binaries are gone.
"""

import fcntl
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_service_media as r

v = r.v
BUILD = ROOT / "build"
PREVIOUS = v.BACKUP / "v52-0s1909_2"
GUI = r.A / "go-ui53"
ZIP = BUILD / "backup53.zip"


def layout(index):
    desk = {
        r.D / "operator51.py": BUILD / "desk53/operator51.py",
        r.D / "session.py": BUILD / "desk53/session.py",
        r.A / "main.py": ROOT / "app/main.py",
        GUI: BUILD / "go-ui53",
        r.FRONT: BUILD / "desk53/frontend21",
    }
    agent = {r.B / "go-agent": BUILD / "worker53", v.LIVE: BUILD / "service52"}
    return desk, agent


def load(folder, name):
    return json.loads(v.secure(folder / name).read_bytes())


def save(folder, name, obj):
    v.atomic(folder / name, json.dumps(obj, sort_keys=True).encode(), 0o600)


def stored(folder, path):
    return folder / str(path).lstrip("/").replace("/", "__")


def read(path):
    v.secure(path.parent)
    if path == GUI and not os.path.lexists(path):
        return None
    assert v.secure(path).is_file() and path.stat().st_nlink == 1, path
    if path.suffix == ".py":
        data = path.read_bytes()
        compile(data, str(path), "exec")
        return data
    return v.executable(path)


def digest(data):
    return "-" if data is None else v.sha(data)


def snapshot(paths):
    return {str(k): digest(read(k)) for k in paths}


def check(folder):
    v.secure(folder)
    assert not folder.stat().st_mode & 0o077
    before, modes = load(folder, "before.json"), load(folder, "modes.json")
    desk, agent = layout(before)
    assert set(before) == set(modes) == set(map(str, [*desk, *agent]))
    for path in [*desk, *agent]:
        key = str(path)
        if path == GUI:
            assert before[key] == "-" and modes[key] == 0o755
        else:
            assert 0 < modes[key] <= 0o777 and not modes[key] & 0o022
            assert v.sha(v.secure(stored(folder, path)).read_bytes()) == before[key], path
    return before, modes, desk, agent


def backup():
    previous = load(v.secure(PREVIOUS), "live.json")
    desk, agent = layout(previous)
    paths = [*desk, *agent]
    before = snapshot(paths)
    assert before[str(GUI)] == "-" and not os.path.lexists(ZIP)
    assert (
        before[str(r.A / "main.py")]
        == "46ab4a55677874afbd086aa57f96f8b51c3be550b6a732806301bd0aaf255d3d"
    )
    assert (
        before[str(r.D / "session.py")]
        == "f4fb563b8fe2beca044828cfa115a5890af54978c1e8ba85d03fafc083607ef8"
    )
    assert (
        set(before) - {str(GUI), str(r.A / "main.py"), str(r.D / "session.py")} <= previous.keys()
    )
    for key in before.keys() & previous.keys():
        assert before[key] == previous[key], "v52 drift: " + key
    folder = Path(tempfile.mkdtemp(prefix="v53-", dir=v.BACKUP))
    modes = {str(k): k.stat().st_mode & 0o777 if k != GUI else 0o755 for k in paths}
    for path in paths:
        if path != GUI:
            v.atomic(stored(folder, path), read(path), 0o600)
    save(folder, "before.json", before)
    save(folder, "modes.json", modes)
    save(folder, "live.json", before)
    assert check(folder)[0] == before == snapshot(paths)
    # No directory walk, settings, credentials, runtime data or third-party payloads.
    items = [folder / k for k in ("before.json", "modes.json", "live.json")]
    items.extend(stored(folder, k) for k in paths if k != GUI)
    with zipfile.ZipFile(ZIP, "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for item in items:
            archive.write(item, item.name)
    with zipfile.ZipFile(ZIP) as archive:
        assert archive.testzip() is None
    print(folder.name, v.sha(ZIP.read_bytes()), flush=True)


def quiet(home):
    from device import DEVICE_OPEN, pressed, remaining, BUSY, PENDING

    assert v.BOARD.read_text().strip() == home, "desktop changed"
    assert not remaining() and not BUSY.exists() and not PENDING.exists()
    with DEVICE_OPEN() as fd:
        assert not pressed(fd.fileno()), "touch in progress"


def ready(recover, allowed):
    home = v.idle()
    r.last.disallow_pending()
    if not recover:
        token = r.idle()
    else:
        # A crashed agent cannot answer device.check()'s HTTP request. v.idle()
        # already checked the queue directly. Validate the actual touch owner.
        from gesture_runner import holder, only

        pid = int(home.split()[0])
        token = only("pinea_desk")
        if not token:
            proc = Path("/proc") / str(pid)
            assert holder() == {pid}
            assert os.readlink(proc / "exe") == str(r.FRONT) + " (deleted)"
            assert v.sha((proc / "exe").read_bytes()) in allowed
            token = (pid, (proc / "stat").read_text().rsplit(") ", 1)[1].split()[19])
        for _ in range(13):
            quiet(home)
            time.sleep(0.07)
    assert home == str(token[0]) + " home"
    quiet(home)
    return token


def remove(path):
    v.secure(path).unlink()
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, data, modes, guard):
    if data is None:
        assert path == GUI
        guard()
        remove(path)
    else:
        v.atomic(path, data, modes[str(path)], guard)


def health(state):
    v.healthy(state[str(v.LIVE)])
    assert v.system("is-active", "pineadesk.service") == "active"


def apply(mode, folder):
    before, modes, desk, agent = check(folder)
    paths = [*desk, *agent]
    now = snapshot(paths)
    live = load(folder, "live.json")
    intent = folder / "intent.json"
    pending = load(folder, intent.name) if os.path.lexists(intent) else live
    assert live.keys() == pending.keys() == now.keys()
    restoring = mode == "--restore"
    if not restoring:
        assert not os.path.lexists(intent), "interrupted installation: use --restore"
        assert now == live, "unrecorded changes"
        health(now)
    for path in paths:
        key = str(path)
        assert now[key] in (before[key], live[key], pending[key]), "unrelated change: " + key
        if now[key] != "-":
            assert path.stat().st_mode & 0o777 == modes[key], path
    if mode == "--verify":
        print(
            "verified",
            len(now),
            "changed",
            sum(now[k] != before[k] for k in now),
            v.BOARD.read_text().strip(),
            flush=True,
        )
        return
    target = now.copy()
    if restoring:
        target = before
        order = list(reversed(paths))
    else:
        observe = {k: v for k, v in desk.items() if k in {r.D / "operator51.py", r.FRONT}}
        sources = {"--agent": agent, "--desk": desk, "--observe": observe}[mode]
        order = list(sources)
        for path, src in sources.items():
            data = read(src)
            assert data, src
            target[str(path)] = v.sha(data)
    changed = [path for path in order if now[str(path)] != target[str(path)]]

    # A prior --restore may have replaced all files but died before restarting.
    # live.json is committed only after both services have passed their checks.
    def reload_needed(group):
        return any(
            p in changed
            or (restoring and (pending[str(p)] != before[str(p)] or live[str(p)] != before[str(p)]))
            for p in group
        )

    # A second --agent/--desk may be a patch to an already installed stage.
    # Keep only those intermediate (non-v52) files for in-process rollback.
    previous_patch = {
        p: read(p) for p in changed if not restoring and now[str(p)] != before[str(p)]
    }
    front = str(r.FRONT)
    token = ready(restoring, {m[front] for m in (before, live, pending)})
    home = str(token[0]) + " home"
    # Persist the full intended state before the first rename. During restore
    # keep the original intent so a second interruption remains recoverable.
    if not restoring:
        save(folder, intent.name, target)
    touched = []
    try:
        for path in changed:
            key = str(path)
            data = (
                None
                if target[key] == "-"
                else v.secure(stored(folder, path)).read_bytes()
                if restoring
                else read(sources[path])
            )
            assert digest(data) == target[key], path

            def guard():
                quiet(home)
                assert digest(read(path)) == now[key], path

            touched.append(path)
            write(path, data, modes, guard)
        assert snapshot(paths) == target
        if reload_needed(desk):
            assert v.idle() == home
            quiet(home)
            r.restart(token)
        if reload_needed(agent):
            v.idle()
            v.restart(target[str(v.LIVE)])
        health(target)
        assert v.idle().endswith(" home")
        save(folder, "live.json", target)
        if intent.exists():
            remove(intent)
    except BaseException:
        # Automatic rollback only for this failed install stage. If interrupted,
        # --restore accepts each known before/live/intent hash independently.
        if not restoring and load(folder, "live.json") == live:
            for path in reversed(touched):
                key = str(path)
                current = digest(read(path))
                if current == now[key]:
                    continue
                assert current == target[key], path
                if path in previous_patch:
                    data = previous_patch[path]
                else:
                    data = None if now[key] == "-" else v.secure(stored(folder, path)).read_bytes()
                assert digest(data) == now[key]
                write(path, data, modes, lambda: None)
            assert snapshot(paths) == now
            if r.FRONT in touched:
                r.restart(token)
            if v.LIVE in touched:
                v.restart(now[str(v.LIVE)])
            health(now)
            remove(intent)
        raise
    print(mode, "updated", len(changed), "verified", len(paths), flush=True)


def main(args):
    if not __debug__ or os.geteuid():
        raise SystemExit("requires root and enabled assertions")
    os.umask(0o077)
    assert r.SDK.parent.parent == Path("/opt/pineacam") and r.SDK.name == "sdk"
    v.secure(r.SDK.parent)
    v.secure(BUILD)
    with os.fdopen(
        os.open(
            v.secure(v.BACKUP) / ".release52.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600
        ),
        "r+",
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args == ["--backup"]:
            backup()
        else:
            assert len(args) == 2 and args[0] in (
                "--desk",
                "--agent",
                "--observe",
                "--verify",
                "--restore",
            )
            assert re.fullmatch(r"v53-[a-z0-9_]{8}", args[1])
            apply(args[0], v.BACKUP / args[1])


if __name__ == "__main__":
    main(sys.argv[1:])
