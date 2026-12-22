"""Bounded MaixCAM2 foreground adapter. Camera APIs run inside the chosen app only."""

import hashlib
import os
import stat
import subprocess
from pathlib import Path
import settings_surface as shared
from native_return import eligible

PROFILES = {
    "camera": "f4a3be5d84d361cfa2da1cd7d0a92c8d72c8d44bd66a1bd8d9d2f806d7943112",
    "classifier": "bcfc36b6045ec3f19a5d08422795c0ce83641fe0d671323a17e3a769a094bac8",
    "detector": "66e18fb6c67c3f89b26ece1aba65f36e790bf76cc4730b4c437e1a56051f7071",
    "find_blobs": "f65d6b9abec05c603e8b400e8c9ff0155a1665023d1f5494c214f32e963b4218",
    "line_tracking": "7c6b1c7fbc5520657f269e508dbeec76bdf22b9ac113a891a8852e955d28eaea",
    "thermal_camera": "b32d184a3aad31dd4bbb4da3fe85aa821a3198b740f9875cdbe4daa2f0a35f24",
    "tof_camera": "4d0adf6a00775d5289e8dca7a0c37d4d47c2d30b38e12abb0b1a7012741e594b",
}
ENABLED = frozenset(PROFILES)
LIB = shared.LIB.parent / "libcamera_vo.so"
PREPARE = LIB.parent / "camera_prepare"


def compatible(app):
    if app not in PROFILES:
        return False
    try:
        entry = Path("/maixapp/apps") / app / app
        st = entry.stat()
        parent = entry.parent.stat()
        return (
            not parent.st_uid
            and not parent.st_mode & 0o022
            and entry.resolve() == entry
            and not st.st_uid
            and not st.st_gid
            and stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1
            and stat.S_IMODE(st.st_mode) in (0o644, 0o755, 0o775)
            and 0 < st.st_size <= 8388608
            and shared._factory(entry, shared._key(st), PROFILES[app])
            and shared.trusted(LIB)
            and shared.trusted(PREPARE)
            and os.access(PREPARE, os.X_OK)
            and os.access(shared.UNSHARE, os.X_OK)
            and Path(shared.LOADER).exists()
            and hashlib.sha256(shared.SDK.read_bytes()).hexdigest() == shared.SDK_SHA
            and hashlib.sha256(Path("/opt/lib/libax_sys.so").read_bytes()).hexdigest()
            == "874b7b43ef67f4798ee093a2d925bd066ee8f4576d279d86c9b243b5cc2f09c0"
        )
    except (OSError, ValueError):
        return False


def available(app):
    return (
        app in ENABLED
        and not (shared.STATE / "disable-camera-surface").exists()
        and eligible()
        and compatible(app)
    )


def launcher(app):
    def launch(mode, fd, link, diagnostics, input_fd=None):
        if not compatible(app) or not (
            (mode == "offline" and shared.STAGED) or (mode == "live" and app in ENABLED)
        ):
            raise RuntimeError("Unsupported native display")
        return subprocess.Popen(
            [
                str(shared.UNSHARE),
                "--mount",
                "--propagation",
                "private",
                "--",
                str(PREPARE),
                mode,
                str(fd),
                str(link),
                app,
                PROFILES[app],
            ]
            + ([] if input_fd is None else [str(input_fd)]),
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
            pass_fds=(fd, link) if input_fd is None else (fd, link, input_fd),
            close_fds=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=None if diagnostics else subprocess.DEVNULL,
        )

    return launch


def visit(host, update, app):
    return shared.visit(host, update, app, launcher=launcher(app), permitted=available)
