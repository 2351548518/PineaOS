"""Run once on the destination SD system. Keep the stock boot path if provisioning fails."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time

BASE = Path("/opt/pinea-sd")
PACKAGE = BASE / "PineaOS-0.3.0-pineacam-arm64.pyz"
SHA256 = "53df13dd2bc0b7925bfd2d89bc9454fabc49e0b0fc5de671cea219da86cf4bf3"
STATE = Path("/var/lib/pinea-sd")
BOOT = Path("/boot")
STEP = "mount"


def run(*command, timeout=40):
    return subprocess.check_output(command, stdin=subprocess.DEVNULL, timeout=timeout, text=True)


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def step(name):
    """Only fixed stage names may be written to the removable boot volume."""
    global STEP
    STEP = name
    print("PineaOS", name, flush=True)
    with (BOOT / "PINEA.LOG").open("a", encoding="ascii") as log:
        log.write(name + "\n")
        log.flush()
        os.fsync(log.fileno())


def ready():
    for _ in range(45):
        if subprocess.call(["systemctl", "is-active", "--quiet", "launcher.service"]) == 0:
            return
        time.sleep(1)
    raise RuntimeError("stock launcher not ready")


def install(op):
    step(op)
    return run("/usr/local/bin/python3", "-IBu", str(PACKAGE), op, timeout=900)


def provision():
    step("launcher")
    ready()
    step("digest")
    with PACKAGE.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == SHA256, "installer digest")
    # Never re-install on a later boot after the owner has used restore.
    install("install")
    try:
        install("try")
        install("enable")
        status = install("status")
        require("Desktop ready: True Boot enabled: True" in status, "desktop verification")
    except Exception:
        failed = STEP
        install("restore")
        step("rolled-back-after-" + failed)
        raise


def main():
    require(os.getuid() == 0 and sys.flags.isolated, "run from the image service only")
    for mount, node in (("/", "mmcblk1p2"), ("/boot", "mmcblk1p1")):
        source = run("findmnt", "-nro", "SOURCE", mount).strip()
        require(
            source in ("/dev/" + node, "/dev/root")
            and os.stat(mount).st_dev == os.stat("/dev/" + node).st_rdev,
            "unexpected SD mount",
        )
    os.umask(0o077)
    require((STATE / "grow.done").is_file(), "root growth has not been verified")
    attempted = STATE / "attempted"
    with attempted.open("x") as f:
        f.write("PineaOS 0.3.0\n")
    os.sync()
    try:
        provision()
    except Exception as exc:
        (BOOT / "PINEA.ERR").write_text(
            "Setup failed at " + STEP + ". Check journalctl -u pinea-first-boot on this device.\n",
            encoding="ascii",
        )
        print(
            "PineaOS setup failed", type(exc).__name__, getattr(exc, "returncode", ""), flush=True
        )
        if isinstance(exc, subprocess.CalledProcessError) and exc.output:
            print(exc.output[-256:], flush=True)
        raise SystemExit(1) from None
    else:
        (STATE / "ready").write_text("0.3.0\n", encoding="ascii")
        (BOOT / "PINEA.OK").write_text(
            "PineaOS 0.3.0\nInstall OK\nDesktop ready\nBoot enabled\n", encoding="ascii"
        )
    finally:
        os.sync()


if __name__ == "__main__":
    main()
