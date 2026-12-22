"""Check the private offline bundle. Does not contact the board or touch a card."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
if not (ROOT / "SHA256.json").is_file():
    sys.path.insert(1, str(ROOT.parent / "kernel/tools"))
import kernel_effective as audit
import restore_kernel as recovery


def require(value, msg):
    if not value:
        raise ValueError(msg)


def check():
    files = json.loads((ROOT / "SHA256.json").read_text("utf8"))
    require(len(files) > 65, "Incomplete inventory")
    for name, sha in files.items():
        p = ROOT / name
        require(
            p.is_relative_to(ROOT) and p.resolve(strict=True) == p and p.is_file(), "Invalid entry"
        )
        with p.open("rb") as stream:
            require(
                hashlib.file_digest(stream, "sha256").hexdigest() == sha, "Digest mismatch " + name
            )
    print("Validated", len(files), "files")
    recovery.verify_source()
    print("Verified 38 original boot, configuration and module files")
    k = ROOT / "build/kernel27"
    b = ROOT / "build/system27/kbuild"
    fw = ROOT / "build/system27/firmware"
    reference = json.loads((k / "source-index.json").read_text("utf8"))["prebuilts"]
    require(
        len(reference) == 22
        and all(recovery.digest(fw / "soc/ko" / n) == h for n, h in reference.items()),
        "AX modules differ",
    )
    print("Verified 22 vendor AX binaries")
    for kind in ("stock", "pids", "memory-pids", "memory-pids-cpu"):
        base = fw / "kernel.config" if kind == "stock" else b / "stock.config"
        diff = audit.compare(
            audit.read_config(base), audit.read_config(b / (kind + ".config")), kind
        )
        require(diff["pass"], kind + " configuration drift")
        text = (b / (kind + "-abi.log")).read_text("utf8")
        abi = {key: int(value) for key, value in re.findall(r"->PINEA_(\w+) (\d+)", text)}
        require(len(abi) == 8 and abi["PAGE"] <= 64, "Incomplete or unexpected layout")
        print(
            kind,
            "switches",
            len(diff["changed_booleans"]),
            "task",
            abi["TASK"],
            "mm",
            abi["MM"],
            "comm offset",
            abi["TASK_COMM"],
        )
    for n in [
        "kernel/cgroup/cgroup.o",
        "kernel/cgroup/pids.o",
        "kernel/sched/core.o",
        "mm/memcontrol.o",
        "arch/arm64/mm/init.o",
    ]:
        header = (b / n).read_bytes()[:20]
        require(
            header[:6] == b"\x7fELF\x02\x01" and header[16:20] == b"\x01\x00\xb7\x00",
            "Wrong object " + n,
        )
    print("Verified 5 AArch64 relocatable objects. No replacement boot image.")
    subprocess.run([sys.executable, "-IB", str(ROOT / "tests/test_restore_kernel.py")], check=True)
    if sys.argv[1:] == ["--kconfig"]:
        for step in ("kernel_sources.py", "kernel_probe.py"):
            subprocess.run(
                [sys.executable, "-IB", str(ROOT / "tools" / step)], check=True, cwd=ROOT
            )
        print("Vendor tree replay complete")


if __name__ == "__main__":
    if sys.version_info < (3, 11) or not __debug__ or sys.argv[1:] not in ([], ["--kconfig"]):
        raise SystemExit("Requires Python 3.11+, python -IB tools/check_recovery.py [--kconfig]")
    check()
