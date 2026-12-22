"""Idle-only, reversible staged upgrade. Never stop the desktop to take a backup."""

from pathlib import Path
import json, os, re, sys, time, tempfile, zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import release_service_media as r

v = r.v
p = ROOT / "build"
d = r.D
sdk = r.SDK
manifest = {}
for name in ("agent_bridge.py", "main.py", "operator51.py", "client.py", "session.py"):
    manifest[d / name] = p / "desk51" / name
for name in ("main.py", "live.py", "protocol.py", "panel.py", "chat_ui.py", "harness.py"):
    manifest[r.A / name] = ROOT / "app" / name
manifest[sdk / "pinea_runtime.py"] = p / "desk51/pinea_runtime.py"
manifest[r.FRONT] = p / "desk51/frontend21"
for item in sorted((p / "sdk51").glob("*/libapp.so")):
    app = item.parent.name
    assert re.fullmatch("[a-z0-9_]+", app)
    manifest[sdk.parent / app / item.name] = item
for name in ("go-agent", "minicpm-go"):
    manifest[r.B / name] = p / ("worker51" if name == "go-agent" else "service51")
assert len(manifest) == 66
support = {d / name: p / "desk51" / name for name in ("routine.py", "exclusive_pet.py")}
support[r.A / "observe.py"] = ROOT / "app/observe.py"
for item in (
    "screen/SKILL.md",
    "screen/references/navigation.md",
    "board-status/SKILL.md",
    "workspace/SKILL.md",
):
    support[r.B / "skills" / item] = ROOT / "skills" / item


def read(path):
    if not os.path.lexists(path):
        return None
    v.secure(path.parent)
    data = v.secure(path).read_bytes() if path.suffix in (".py", ".md") else v.executable(path)
    if path.suffix == ".py":
        compile(data, str(path), "exec")
    if path.name == "libapp.so" and "sdk51" in path.parts:
        assert b"pd_tree51" in data
    return data


def digest(data):
    return v.sha(data) if data is not None else "-"


def snapshot():
    return {str(k): digest(read(k)) for k in manifest}


def manifest_file(folder, key):
    return folder / str(key).lstrip("/").replace("/", "__")


def check(folder):
    v.secure(folder)
    plan = json.loads(v.secure(folder / "before.json").read_bytes())
    if (folder / "support.json").exists():
        extra = json.loads(v.secure(folder / "support.json").read_bytes())
        assert set(extra) == set(map(str, support))
        plan.update(extra)
        manifest.update(support)
    assert set(plan) == set(map(str, manifest))
    for k, val in plan.items():
        if val != "-":
            assert v.sha(v.secure(manifest_file(folder, k)).read_bytes()) == val, k
    return plan


def ready():
    prev = r.idle()
    v.idle()
    r.last.disallow_pending()
    return prev


def backup():
    assert read(d / "operator51.py") is None
    v.secure(v.BACKUP)
    before = snapshot()
    assert (
        before[str(r.B / "go-agent")]
        == "64b10cac19c445c57ae3d434fbec5bbb5946bfc200b55d9e621c9c24b25d8f87"
    )
    assert before[str(v.LIVE)] == r.last.NEW["minicpm-go"]
    assert [k for k, val in before.items() if val == "-"] == [str(d / "operator51.py")]
    folder = Path(tempfile.mkdtemp(prefix="v51-", dir=v.BACKUP))
    for k in manifest:
        data = read(k)
        if data is not None:
            v.atomic(manifest_file(folder, k), data, 0o600)
    v.atomic(folder / "before.json", json.dumps(before, sort_keys=True).encode(), 0o600)
    assert check(folder) == before == snapshot()
    v.atomic(folder / "live.json", (folder / "before.json").read_bytes(), 0o600)
    with zipfile.ZipFile(p / "backup51.zip", "x", zipfile.ZIP_DEFLATED, compresslevel=1) as archive:
        for f in folder.iterdir():
            archive.write(f, f.name)
    print(folder.name, v.sha((p / "backup51.zip").read_bytes()))


def apply(mode, folder):
    before = check(folder)
    now = snapshot()
    recorded = json.loads(v.secure(folder / "live.json").read_bytes())
    for dest in support:
        if str(dest) in before:
            recorded.setdefault(str(dest), before[str(dest)])
    assert now == recorded
    v.healthy(now[str(v.LIVE)])
    if mode == "--extend":
        assert len(before) == 66 and not (folder / "support.json").exists()
        ready()
        old = {}
        for dest in support:
            raw = read(dest)
            assert raw and read(support[dest])
            old[str(dest)] = v.sha(raw)
            v.atomic(manifest_file(folder, dest), raw, 0o600)
        assert (
            old[str(d / "routine.py")]
            == "f26c8aa494821ea09c9d0c08d5d3823395d06cc7a761eb47a0082356e8e364f9"
        )
        assert (
            old[str(d / "exclusive_pet.py")]
            == "d9d275b3613e6742053593f82bc60c39b9e8bc0af24049e729b788870c76f81e"
        )
        assert (
            old[str(r.A / "observe.py")]
            == "8dcd149372708051fdb29dfe29e7fa15d6cf112fc24051b746508b7f5683a9c6"
        )
        assert (
            now[str(sdk.parent / "benchmark/libapp.so")]
            == "4730ae21bb48a676ce08ebf86272e8cf27be771a1660abd68ea07a4c74a7bdb8"
        )
        v.atomic(folder / "support.json", json.dumps(old, sort_keys=True).encode(), 0o600)
        assert check(folder) == {**before, **old}
        with zipfile.ZipFile(p / "support51.zip", "x", zipfile.ZIP_DEFLATED) as z:
            for f in [folder / "support.json", *(manifest_file(folder, dest) for dest in support)]:
                z.write(f, f.name)
        print("verified extension backup", len(old), v.sha((p / "support51.zip").read_bytes()))
        return
    if mode == "--verify":
        print("current and backup verified", len(now), v.idle())
        return
    assert mode in ("--desk", "--agent", "--restore")
    target = {}
    for path, src in manifest.items():
        if mode == "--restore":
            val = None if before[str(path)] == "-" else manifest_file(folder, path).read_bytes()
        elif (mode == "--agent") == (path.parent == r.B):
            val = read(src)
            assert val, path
        else:
            continue
        if digest(val) != now[str(path)]:
            target[path] = val
    previous = ready()
    old = {path: read(path) for path in target}

    def write(path, data):
        if data is None:
            assert path == d / "operator51.py"
            v.secure(path).unlink()
        else:
            v.atomic(path, data, 0o644 if path.suffix in (".py", ".md") else 0o755)

    def reload_svc():
        v.system("restart", v.UNIT)
        for _ in range(24):
            time.sleep(0.2)
            try:
                return v.healthy(digest(read(v.LIVE)))
            except (AssertionError, OSError):
                pass
        raise RuntimeError("agent service")

    changed = []
    try:
        for path, val in target.items():
            assert v.BOARD.read_text().strip() == str(previous[0]) + " home"
            if path == r.FRONT:
                assert ready() == previous
            write(path, val)
            changed.append(path)
        update = {**now, **{str(k): digest(val) for k, val in target.items()}}
        assert snapshot() == update
        if r.FRONT in target:
            # /proc/<pid>/exe points at the previous inode after atomic replacement.
            from device import DEVICE_OPEN, pressed, remaining, BUSY, PENDING

            assert v.idle() == str(previous[0]) + " home" and not remaining()
            assert not BUSY.exists() and not PENDING.exists()
            with DEVICE_OPEN() as fd:
                assert not pressed(fd.fileno())
            r.restart(previous)
        if v.LIVE in target:
            reload_svc()
        v.healthy(update[str(v.LIVE)])
        assert v.idle().endswith(" home")
        v.atomic(folder / "live.json", json.dumps(update, sort_keys=True).encode(), 0o600)
        print("updated", len(changed), v.idle(), flush=True)
    except BaseException:
        for path in reversed(changed):
            write(path, old[path])
        if r.FRONT in changed:
            r.restart(previous)
        if v.LIVE in changed:
            reload_svc()
        raise


if __name__ == "__main__":
    assert __debug__ and os.geteuid() == 0
    os.umask(0o077)
    if sys.argv[1:] == ["--backup"]:
        backup()
    else:
        assert len(sys.argv) == 3 and re.fullmatch(r"v51-[0-9a-z_]{8}", sys.argv[2])
        apply(sys.argv[1], v.BACKUP / sys.argv[2])
