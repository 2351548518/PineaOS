"""PineaCAM 1.1.12. Single-device, reversible move to a direct systemd graphical session."""

from pathlib import Path
import os, stat, sys, time, tarfile, hashlib, subprocess, signal
from install import (
    APP,
    SRC,
    STOCK,
    BACKUP,
    STATE,
    INFO,
    ORIGINAL,
    FILES,
    require,
    install,
    place,
    digest,
)
from verify_buddy import maintenance
from activate import idle, wait_home
from device import only, PENDING

SYSTEM = Path("/etc/systemd/system")
UNIT = SYSTEM / "pineadesk.service"
LEGACY = SYSTEM / "launcher.service"
OLDAPP = STOCK.parent
LIB = Path("/usr/local/libexec/pineadesk")
MANAGER = LIB / "pineadesk-session"
ARCHIVE = BACKUP / "before-0.12.0.tar.gz"
SOURCE = SRC / "tools/session12.service"
EXE = SRC / "native/pineadesk-session"
CG = "/system.slice/pineadesk.service"


def ctl(*args):
    return subprocess.run(
        ["systemctl", *args], timeout=32, check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def check_archive(sha):
    require(
        os.getuid() == 0
        and ARCHIVE.resolve() == ARCHIVE
        and ARCHIVE.stat().st_uid == 0
        and not ARCHIVE.stat().st_mode & 0o077
        and digest(ARCHIVE) == sha,
        "Backup mismatch",
    )
    with tarfile.open(ARCHIVE) as t:
        data = t.extractfile("maixapp/apps/launcher/launcher.pineadesk-original").read()
        require(hashlib.sha256(data).hexdigest() == ORIGINAL, "Factory backup mismatch")


def tree_check(t, folder):
    prefix = str(folder).lstrip("/") + "/"
    expected = {m.name for m in t if m.name.startswith(prefix)}
    present = {str(p).lstrip("/") for p in folder.rglob("*")}
    require(
        expected == present and folder.resolve() == folder,
        "Unexpected directory content " + str(folder),
    )
    for name in expected:
        obj = t.getmember(name)
        path = Path("/") / name
        require(path.resolve() == path and path.stat().st_uid == 0, "Unexpected entry")
        if obj.isfile():
            require(path.read_bytes() == t.extractfile(obj).read(), "Changed " + name)
        else:
            require(obj.isdir() and path.is_dir(), "Unknown type")
    return [Path("/") / name for name in expected]


def verify(token):
    pid = int(ctl("show", "pineadesk", "-p", "MainPID", "--value"))
    proc = Path("/proc", str(token[0]))
    require(pid > 1 and os.path.samefile(Path("/proc", str(pid), "exe"), MANAGER), "Session owner")
    require(
        CG in (proc / "cgroup").read_text()
        and (proc / "stat").read_text().rsplit(") ", 1)[1].split()[1] == str(pid),
        "Renderer must be a direct child",
    )
    require(
        (STATE / "session-ready").read_text() == str(token[0])
        and b"--session" in (proc / "cmdline").read_bytes(),
        "Renderer not ready or in recovery mode",
    )
    require(
        ctl("is-enabled", "pineadesk") == "enabled" and ctl("is-active", "pineadesk") == "active",
        "Session disabled",
    )
    require(
        LEGACY.is_symlink()
        and LEGACY.resolve() == UNIT
        and ctl("show", "launcher", "-p", "MainPID", "--value") == str(pid),
        "Compatibility alias missing",
    )
    require(
        "[pinea_desk]" not in INFO.read_text() and not (STATE / "session.sock").exists(),
        "Still using 0.11 bridge",
    )
    require(digest(UNIT) == digest(SOURCE) and digest(MANAGER) == digest(EXE), "Session changed")
    for name in FILES:
        require(digest(APP / name) == digest(SRC / "app" / name), "Installer mismatch " + name)
    print("Verified direct session", pid, "renderer", token[0], "files", len(FILES), flush=True)


def restore():
    # Recover only the components present before the handoff. Do not restore a
    # stale copy of unrelated app records or settings.
    import re

    with tarfile.open(ARCHIVE) as t:
        old = t.extractfile("maixapp/apps/app.info").read().decode()
        record = re.search(r"(?ms)^\[pinea_desk\]\n.*?(?=^\[|\Z)", old)[0]
        for m in t:
            path = Path("/") / m.name
            if path == INFO or path.is_relative_to(BACKUP) or "__pycache__" in m.name:
                continue
            require(
                path in (UNIT, LEGACY) or any(path.is_relative_to(f) for f in (APP, LIB, OLDAPP)),
                "Unexpected path",
            )
            if m.isdir():
                path.mkdir(exist_ok=True, mode=0o755)
            elif m.isfile():
                install(path, t.extractfile(m).read(), m.mode & 0o777)
        src = INFO.read_text()
        if "[pinea_desk]" not in src:
            install(INFO, (src.rstrip() + "\n\n" + record).encode())
    (STATE / "inflight").unlink(missing_ok=True)
    (STATE / "session.sock").unlink(missing_ok=True)
    ctl("daemon-reload")
    ctl("enable", "pineadesk", "launcher")
    ctl("start", "pineadesk")
    ctl("start", "launcher")


def switch():
    require(
        digest(STOCK) == digest(BACKUP / "front.sh")
        and not LEGACY.is_symlink()
        and not MANAGER.exists()
        and not PENDING.exists(),
        "Unexpected starting point",
    )
    with tarfile.open(ARCHIVE) as t:
        tree_check(t, OLDAPP)
        for path in (LEGACY, UNIT, INFO, APP / "main.py"):
            require(
                t.extractfile(str(path).lstrip("/")).read() == path.read_bytes(),
                "Changed after backup",
            )
    for folder in (LIB, APP, SYSTEM):
        require(
            folder.resolve() == folder
            and folder.stat().st_uid == 0
            and not folder.stat().st_mode & 0o022,
            "Unsafe path",
        )
    subprocess.run([str(EXE), "--check"], check=True)
    with maintenance():
        prev = idle()
        # Prepare and verify artwork first while the last known good surface is visible.
        stopped = False
        try:
            place(False, system=True)
            require(idle() == prev, "User became active")
            install(MANAGER, EXE.read_bytes(), 0o755)
            stopped = True
            ctl("stop", "launcher.service", "pineadesk.service")
            ctl("disable", "launcher.service")
            install(UNIT, SOURCE.read_bytes())
            tmp = SYSTEM / ".pineadesk-launcher-compat"
            tmp.symlink_to("pineadesk.service")
            os.replace(tmp, LEGACY)
            ctl("daemon-reload")
            ctl("enable", "pineadesk.service")
            ctl("start", "pineadesk.service")
            token = wait_home(prev)
            verify(token)
        except BaseException:
            if stopped:
                subprocess.run(["systemctl", "stop", "pineadesk", "launcher"], timeout=30)
                restore()
                MANAGER.unlink(missing_ok=True)
                wait_home(prev)
            else:
                # No running process was stopped. Restore old UI files only.
                with tarfile.open(ARCHIVE) as t:
                    for m in t:
                        path = Path("/") / m.name
                        if m.isfile() and (path.is_relative_to(APP) or path == INFO):
                            install(path, t.extractfile(m).read(), m.mode & 0o777)
            raise


def retire():
    with maintenance():
        token = idle()
        verify(token)
        with tarfile.open(ARCHIVE) as t:
            entries = tree_check(t, OLDAPP)
            for path in (LIB / "request", LIB / "system_service.py"):
                require(
                    path.resolve() == path
                    and path.read_bytes() == t.extractfile(str(path).lstrip("/")).read(),
                    "Bridge has changed",
                )
                entries.append(path)
        for proc in Path("/proc").iterdir():
            if proc.name.isdigit():
                try:
                    exe = Path(os.readlink(proc / "exe"))
                except OSError:
                    continue
                require(exe not in entries, "Old component still running")
        require(only("pinea_desk") == token and not PENDING.exists(), "Owner changed")
        for path in sorted(entries, key=lambda p: len(p.parts), reverse=True):
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
        OLDAPP.rmdir()
        print("Factory UI, daemon and old bridge retired. Archives preserved.")
        verify(token)


if __name__ == "__main__":
    require(len(sys.argv) == 3, "specify action and SHA-256 from the off-board backup")
    check_archive(sys.argv[2])
    if sys.argv[1] == "--activate":
        switch()
    elif sys.argv[1] == "--retire":
        retire()
    elif sys.argv[1] == "--check":
        verify(only("pinea_desk"))
    elif sys.argv[1] == "--recover-011":
        require(
            not PENDING.exists()
            and not only("pinea_desk")
            and subprocess.call(["systemctl", "is-active", "--quiet", "pineadesk"]) != 0,
            "Stop the session first",
        )
        restore()
    else:
        raise RuntimeError("Unknown option")
