"""Register only PineaDesk. Run from a verified, staged source tree on the board."""

import hashlib
import os
from pathlib import Path
import shutil
import sys
import time
import py_compile
import tempfile
import re

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / "tools"))
from desk_sources import app_source, published_bytes

HOME = Path("/maixapp/apps")
APP = HOME / "pinea_desk"
INFO = HOME / "app.info"
STATE = Path("/run/pineadesk")
BACKUP = Path("/root/pineadesk-rollback")
STOCK = HOME / "launcher" / "launcher"
ORIGINAL = "b0084505c4d02d15f858bf3b67ab269ea3e01a162fff5a3883eb08cdb83f8eea"
FILES = (
    "icon.png",
    "startup.png",
    "app.yaml",
    "desktop_ui.py",
    "registry.py",
    "session.py",
    "client.py",
    "motion.py",
    "pacing.py",
    "lens.py",
    "native_return.py",
    "native_input.py",
    "retained.py",
    "settings_surface.py",
    "camera_surface.py",
    "routine.py",
    "exclusive_pet.py",
    "overlay.py",
    "buddy.py",
    "buddy_mind.py",
    "buddy_cat.py",
    "buddy_cat.rgbz",
    "buddy_io.py",
    "buddy_ui.py",
    "shade.py",
    "quick_panel.py",
    "navigation.py",
    "system_bar.py",
    "exclusive_flag.py",
    "activity_worker.py",
    "system_pages.py",
    "overview.py",
    "shell_core.py",
    "preferences.py",
    "main.py",
)
MARK = "PineaDesk-v1"
RECORD = """[pinea_desk]
name=PineaDesk
name[zh]=松果桌面
version=0.15.0
author=PineaDesk
icon=icon.png
desc=Resident display and app switching
desc[zh]=常驻显示与应用切换
exec=main.py
"""


def require(condition, msg):
    if not condition:
        raise RuntimeError(msg)


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def install(file, data, permissions=0o644):
    with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), permissions)
            os.fsync(f.fileno())
            os.replace(tmp, file)
        finally:
            tmp.unlink(missing_ok=True)
    parent = os.open(file.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


def place(trial=False, system=False):
    require(os.getuid() == 0 and not APP.is_symlink(), "Unexpected app location")
    require(INFO.is_file() and not INFO.is_symlink(), "Unexpected registry")
    for p in (STATE, BACKUP):
        p.mkdir(mode=0o700, exist_ok=True)
        require(
            not p.is_symlink() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o077,
            "Unsafe state path",
        )
    if not system and not (BACKUP / "launcher.original").exists():
        require(digest(STOCK) == ORIGINAL, "Unexpected official launcher version")
        shutil.copy2(STOCK, BACKUP / "launcher.original")
        require(digest(BACKUP / "launcher.original") == ORIGINAL, "Backup error")
    if not (BACKUP / "app.info.original").exists():
        shutil.copy2(INFO, BACKUP / "app.info.original")
    current = INFO.read_text("utf8")
    if APP.exists():
        require(
            (APP / ".managed").is_file() and (APP / ".managed").read_text() == MARK, "Unmanaged app"
        )
    else:
        require("[pinea_desk]" not in current, "App id already taken")
        APP.mkdir(mode=0o755)
        install(APP / ".managed", MARK.encode())
    surface = SRC / "native" / "libsettings_vo.so"
    require(
        surface.is_file() and not surface.is_symlink(),
        "Build the native display adapter before deployment",
    )
    prepare = SRC / "native" / "settings_prepare"
    require(
        prepare.is_file() and not prepare.is_symlink(),
        "Build the native surface launcher before deployment",
    )
    for name, mode in (("libcamera_vo.so", 0o644), ("camera_prepare", 0o755)):
        binary = SRC / "native" / name
        require(
            binary.is_file() and not binary.is_symlink(),
            "Build the sensor display adapter before deployment",
        )
        install(APP / name, binary.read_bytes(), mode)
    install(APP / surface.name, surface.read_bytes())
    install(APP / prepare.name, prepare.read_bytes(), 0o755)
    for name in ("native_blit.py", "libpineadesk_blit.so"):
        src = SRC / "native" / name
        if src.is_file():
            install(APP / name, src.read_bytes())
    for name in (*FILES, "agent_bridge.py", "operator51.py"):
        data = published_bytes(app_source(name, SRC))
        if trial and name == "main.py":
            install(APP / "shell_under_test.py", data)
            data = (SRC / "tests/trial.py").read_bytes()
        install(APP / name, data)
        if name.endswith(".py"):
            py_compile.compile(str(APP / name), doraise=True)
    if not trial:
        (APP / "shell_under_test.py").unlink(missing_ok=True)
        for f in (APP / "__pycache__").glob("shell_under_test.*.pyc"):
            f.unlink()
    sys.path.insert(0, str(SRC / "tools"))
    from tiles import generate

    generate(APP / "tiles", install)
    if system:
        # The session is a system component. The compatibility resource path
        # remains fixed because the verified camera adapters use it as their ABI.
        revised = re.sub(r"(?ms)^\[pinea_desk\]\n.*?(?=^\[|\Z)", "", current)
        if revised != current:
            require(INFO.read_text("utf8") == current, "Registry changed")
            install(INFO, revised.encode(), INFO.stat().st_mode & 0o777)
    elif "[pinea_desk]" not in current:
        require(INFO.read_text("utf8") == current, "Launcher index changed")
        install(INFO, (current.rstrip() + "\n\n" + RECORD).encode(), INFO.stat().st_mode & 0o777)
    else:
        require(len(re.findall(r"(?m)^\[pinea_desk\]$", current)) == 1, "Registry duplication")
        revised = re.sub(r"(?ms)^\[pinea_desk\]\n.*?(?=^\[|\Z)", RECORD + "\n", current)
        if revised != current and INFO.read_text("utf8") == current:
            install(INFO, revised.encode(), INFO.stat().st_mode & 0o777)
    if trial:
        (STATE / "trial.log").unlink(missing_ok=True)
        (STATE / "trial.once").touch(mode=0o600)
    print(
        "Installed session" if system else "Registered",
        APP,
        "trial",
        trial,
        "rollback",
        BACKUP,
        flush=True,
    )


if __name__ == "__main__":
    require(sys.argv[1:] in (["--app"], ["--trial"]), "Specify --app or --trial")
    place(sys.argv[1] == "--trial")
