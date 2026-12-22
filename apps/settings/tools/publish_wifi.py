"""On-board settings-only release for an explicitly paired desktop.

Stage in desk/qaNN/ alongside the matching pins and new/. Run with
python3 -IBu. A separate wifiNN-* snapshot preserves the previous settings.
No Wi-Fi commands, camera requests, boot writes, or SDK link changes.
"""

import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
FILES = ("libapp.so", "settings_adapter.py", "settings_wireless.py")
TAG = {"qa37": "wifi37-", "qa38": "wifi38-", "qa40": "wifi40-", "qa41": "wifi41-"}.get(HERE.name)


def manifest(path):
    pins = json.loads(path.read_bytes())
    assert set(pins) == {"old", "new"} and pins["old"] != pins["new"]
    for group in pins.values():
        assert set(group) == set(FILES)
        assert all(re.fullmatch("[0-9a-f]{64}", h) for h in group.values())
    return pins


def probe(sdk, folder):
    # Use a fresh process to avoid reusing a previous dlopen handle. No
    # touch event or adapter request is needed to verify the page ABI.
    subprocess.run(
        [
            sys.executable,
            "-IB",
            "-c",
            """
import sys
from pathlib import Path
sys.path[:0] = sys.argv[1:3]
import settings_adapter, settings_wireless
from pinea_runtime import _lib
lib = _lib(Path(sys.argv[2]) / "libapp.so")
handle = lib.pd_start(b"settings", 8)
assert handle
lib.pd_close(handle)
""",
            str(sdk),
            str(folder),
        ],
        check=True,
        timeout=10,
    )


def ensure_idle(r):
    # Maintenance checks touch, tasks and media ownership. It can pause
    # ordinary desktop recognition, so check for a foreground call first.
    owner = r.only("pinea_desk")
    assert owner, "Desktop unavailable"
    pid = owner[0]
    assert r.state() == f"{pid} home" and r.lamp() > 0
    assert os.path.samefile(f"/proc/{pid}/exe", r.FRONT)
    children = subprocess.run(
        ["ps", "--ppid", str(pid), "-o", "pid="], text=True, capture_output=True, timeout=3
    )
    assert children.returncode in (0, 1) and not children.stderr
    for child in children.stdout.split():
        try:
            args = Path(f"/proc/{child}/cmdline").read_bytes().split(b"\0")
        except FileNotFoundError:
            continue
        assert not any(arg.endswith(b"/ambient_voice.py") for arg in args), "Call active"


def main(args):
    assert TAG and HERE.parent == Path("/root/pinea-v022-session/desk")
    restore = len(args) == 2 and args[0] in ("--check-restore", "--idle-restore")
    if restore:
        assert re.fullmatch(TAG + r"[a-z0-9_]{8}", args[1])
    elif args not in (["--check"], ["--idle-install"]):
        raise SystemExit("Use --check, --idle-install, --check-restore NAME or --idle-restore NAME")
    tools = HERE.parent / "tools"
    sys.path.insert(0, str(tools))
    if HERE.name in ("qa40", "qa41"):
        import publish_status_bar as prior

        settings_pin, desktop_pin = "pins" + HERE.name[2:] + ".json", "pins_status_bar.json"
    else:
        import publish_live_captions as prior

        settings_pin, desktop_pin = "pins37.json", "pins_live_captions.json"
    r = prior.release
    prior.check()
    for folder in (HERE, tools, r.BACKUP, r.LIVE.parent):
        assert r.secure(folder).is_dir()
    assert not r.BACKUP.stat().st_mode & 0o077
    pins = manifest(r.secure(HERE / settings_pin))
    desktop = json.loads(r.secure(tools / desktop_pin).read_bytes())["new"]
    assert {r.slot(p): r.digest(r.secure(p)) for p in prior.CHANGES} == desktop
    root = r.secure(r.LIVE.resolve(strict=True))
    assert root.parent == r.LIVE.parent and root.name == "rust-urzos_b_"
    folder = r.secure(root / "settings")
    assert not os.path.lexists(folder / "disabled")
    sdk = r.secure(root / "sdk")
    for n in FILES:
        p = r.secure(folder / n)
        assert p.is_file() and p.stat().st_mode & 0o7777 == 0o644
    # The paired transaction helper always snapshots the two desktop
    # executables. Their source and destination are identical, so neither
    # is written. The desktop registry, SDK symlink and snapshots stay intact.
    unchanged = {p.name: desktop[p.name] for p in (r.FRONT, r.MANAGER)}
    old = {**pins["old"], **unchanged}
    new = {**pins["new"], **unchanged}
    files = {r.FRONT: r.FRONT, r.MANAGER: r.MANAGER}
    files.update({folder / n: HERE / "new" / n for n in FILES})

    def current():
        assert r.LIVE.resolve(strict=True) == root
        return {p.name: r.digest(r.secure(p)) for p in files}

    have = current()
    assert have in (old, new), "Unexpected settings version"
    r.TAG = TAG
    r.CHANGES = dict(files)  # Keep prior.CHANGES intact for desktop checks.
    if restore:
        assert have == new, "Expected installed Wi-Fi update"
        dest, previous, sources, saved_new = r.snapshot(args[1])
        assert dest == previous == root and saved_new == new
        assert {p.name: r.digest(s) for p, s in sources.items()} == old
        r.restore([args[1]], True)
        if args[0] == "--check-restore":
            return
    else:
        stage = r.secure(HERE / "new")
        assert {p.name for p in stage.iterdir()} == set(FILES)
        assert {p.name: r.digest(r.secure(src)) for p, src in files.items()} == new
        for n in FILES[1:]:
            compile((stage / n).read_bytes(), n, "exec")
        probe(sdk, stage)
        print("Settings delta", sorted(k for k in new if have[k] != new[k]), flush=True)
        if args[0] == "--check":
            return
        assert have == old, "Already installed"

    expected = old if restore else new
    health = r.healthy

    def checked(previous, native, publishing):
        # Keep verification inside replace(), so any failure restores files
        # and the prior graphics session automatically.
        assert current() == expected
        probe(sdk, folder)
        token = health(previous, native, False)
        r.service.EXE = prior.CHANGES[r.MANAGER]
        r.service.verify(token)
        assert current() == expected
        return token

    r.healthy = checked
    ensure_idle(r)
    if restore:
        r.restore([args[1]])
    else:
        r.replace(root, root, files, files, old, True)
    print("Verified settings", "restore" if restore else "install", flush=True)


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux" or os.getuid() != 0:
        raise SystemExit(2)
    main(sys.argv[1:])
