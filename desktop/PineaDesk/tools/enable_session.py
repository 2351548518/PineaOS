"""Install only the system session for a verified, already-installed PineaDesk pair."""

from pathlib import Path
import os, sys, time, socket, subprocess, stat
from install import app_source, APP, STATE, BACKUP, STOCK, SRC, digest, install, require

LIB = Path("/usr/local/libexec/pineadesk")
UNIT = Path("/etc/systemd/system/pineadesk.service")


def setup():
    require(os.getuid() == 0 and digest(STOCK) == digest(BACKUP / "front.sh"), "Check launcher")
    require(APP.resolve() == APP and (BACKUP / "before-0.11.0.tar.gz").is_file(), "Verify backup")
    for name in (
        "main.py",
        "system_bar.py",
        "exclusive_flag.py",
        "navigation.py",
        "exclusive_pet.py",
    ):
        f = APP / name
        require(
            f.resolve() == f
            and f.stat().st_uid == 0
            and not f.stat().st_mode & 0o022
            and digest(f) == digest(app_source(name, SRC)),
            "Check renderer " + name,
        )
    for directory in (LIB.parent, LIB):
        directory.mkdir(mode=0o755, exist_ok=True)
        require(
            directory.resolve() == directory
            and directory.stat().st_uid == 0
            and not directory.stat().st_mode & 0o022,
            "Unexpected libexec path",
        )
    require(
        not UNIT.exists() and not UNIT.is_symlink() and not (STATE / "session.sock").exists(),
        "Already installed or occupied",
    )
    for name in ("request", "system_service.py"):
        require(not (LIB / name).exists(), "Check existing installation")
    tmp = SRC / "native/system_request"
    subprocess.run(
        [
            "gcc",
            "-O2",
            "-Wall",
            "-Wextra",
            "-Werror",
            "-Wl,-z,relro,-z,now",
            "-s",
            str(SRC / "native/system_request.c"),
            "-o",
            str(tmp),
        ],
        check=True,
    )
    install(LIB / "request", tmp.read_bytes(), 0o755)
    install(LIB / "system_service.py", (SRC / "tools/system_service.py").read_bytes())
    install(UNIT, (SRC / "tools" / UNIT.name).read_bytes())
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", UNIT.name], check=True)
    for _ in range(60):
        if (STATE / "session.sock").is_socket():
            break
        time.sleep(0.1)
    else:
        raise RuntimeError("Check system service")
    # Invalid client, even uid 0, must not be able to start a second renderer.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(2)
        sock.connect(str(STATE / "session.sock"))
        require(not sock.recv(1), "Unexpected admission")
    print("Session active. Admission test passed.")


if __name__ == "__main__":
    setup()
