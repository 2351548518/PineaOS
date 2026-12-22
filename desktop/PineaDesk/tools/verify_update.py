"""Read-only checks for the paired MaixCAM2 after applying the 0.13 update."""

import sys, os, tarfile
from pathlib import Path

here = Path(__file__).resolve().parent
if not (here / "boot_repairs.py").is_file():
    sys.path.insert(0, str(here.parents[2] / "system/init"))
from boot_repairs import ctl, usb, ISC, DISPATCH, TEE, DROP, file
from install import BACKUP, APP, SRC, digest, require
from migrate_session import verify, only, MANAGER


def check():
    backup = BACKUP / "before-0.13.0.tar.gz"
    require(
        backup.resolve() == backup
        and not backup.stat().st_uid
        and digest(backup) == "0e3c9b3abc655a13edb95b339b36ae11d0b6597e98b6c3a98369434b9c99e33e",
        "Pre-upgrade archive changed",
    )
    with tarfile.open(backup) as archive:
        for path in (
            MANAGER,
            APP / "main.py",
            APP / "app.yaml",
            APP / "camera_prepare",
            APP / "settings_prepare",
        ):
            require(archive.getmember(str(path)[1:]).isfile(), "Incomplete backup")
        require(b"0.12.0" in archive.extractfile(str(APP / "app.yaml")[1:]).read(), "Wrong version")
    print("Rollback files present and archive matches")
    verify(only("pinea_desk"))
    for name in (
        "camera_prepare",
        "settings_prepare",
        "libcamera_vo.so",
        "libsettings_vo.so",
        "native_blit.py",
        "libpineadesk_blit.so",
    ):
        require(digest(APP / name) == digest(SRC / "native" / name), "Mismatch: " + name)
    require(not (APP / "shell_under_test.py").exists(), "Unexpected test entry")
    print("Native binaries and renderer match")
    usb()
    for unit in ("pineadesk", "minicpm-go", "pineacam-board-status"):
        require(ctl("is-active", unit) == "active", "Service not active: " + unit)
    for unit in ISC:
        require(
            ctl("is-enabled", unit, ok=(0, 1)) == "disabled"
            and ctl("is-active", unit, ok=(3,)) == "inactive",
            "Unexpected spare ISC server",
        )
    for unit, present in [
        (DISPATCH, Path("/run/systemd/netif/state").exists()),
        (TEE, any(Path("/dev").glob("teepriv[0-9]*"))),
    ]:
        require(file(unit).read_text() == DROP[unit], "Changed condition " + unit)
        status = ctl("is-active", unit, ok=(0, 3))
        condition = ctl("show", unit, "-p", "ConditionResult", "--value")
        print(unit, "active=" + status, "condition=" + condition)
        require(
            (present and status == "active")
            or (not present and status == "inactive" and condition == "no"),
            "Device / service mismatch " + unit,
        )
    require(
        not ctl("list-units", "--failed", "--plain", "--no-legend"), "Inspect systemctl --failed"
    )
    print("Both USB DHCP processes running, expected services up, no failed systemd units")
    if not any(Path("/dev").glob("teepriv[0-9]*")):
        print("TEE unavailable. This validates conditional startup only.")


if __name__ == "__main__":
    if sys.argv[1:] or os.getuid() != 0:
        raise SystemExit("Run on the paired device as root")
    check()
