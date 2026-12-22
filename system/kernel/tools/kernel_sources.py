"""Materialise reviewed text inputs only, inventory prebuilt AX modules without extraction."""

from collections import Counter
from pathlib import Path, PurePosixPath
from hashlib import file_digest
import json
import os
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel_fetch import BASE, K_TAR, K_NAME, KERNEL, ARCHIVE_SHA

LINUX = "linux/linux-4.19.125/"
TREE = BASE / KERNEL / LINUX
PROJECT = "AX630C_emmc_arm64_k419_sipeed_maixcam2"
DEF = "arch/arm64/configs/axera_" + PROJECT + "_defconfig"
PREBUILT = "osdrv/out/arm64_glibc_linux-4.19.125/ko/"
EXTRA = {
    "linux/Makefile.kernel",
    "osdrv/Makefile",
    "osdrv/private_drv2kernel/Makefile",
    LINUX + DEF,
    LINUX + "arch/arm64/configs/axera_config_maps.txt",
    LINUX + "include/linux/sched.h",
    LINUX + "include/linux/mm_types.h",
    LINUX + "include/linux/cgroup-defs.h",
    LINUX + "include/linux/cgroup_subsys.h",
    LINUX + "scripts/kconfig/merge_config.sh",
    LINUX + "Makefile",
}


def put(target, payload):
    if target.resolve() != target or not target.is_relative_to(BASE):
        raise ValueError("Unexpected staging location")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as stream:
            stream.write(payload)
    except FileExistsError:
        if not target.is_file() or target.read_bytes() != payload:
            raise ValueError("Existing artifact differs from generated content")


def report(name, data):
    put(BASE / name, (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf8"))


def main():
    with K_TAR.open("rb") as src:
        if file_digest(src, "sha256").hexdigest() != ARCHIVE_SHA:
            raise ValueError("Unrecognised source digest")
    prefix = K_NAME + "-" + KERNEL + "/"
    private_types = Counter()
    count = 0
    binary = {}
    with tarfile.open(K_TAR, "r|gz", bufsize=2**20) as tf:
        if tf.pax_headers.get("comment") != KERNEL:
            raise ValueError("Unexpected commit")
        for entry in tf:
            if not entry.isfile() or not entry.name.startswith(prefix):
                continue
            rel = entry.name[len(prefix) :]
            p = PurePosixPath(rel)
            if rel.startswith("osdrv/private_drv2kernel/"):
                private_types[p.suffix or p.name] += 1
            if rel.startswith(PREBUILT) and p.suffix == ".ko":
                binary[p.name] = file_digest(tf.extractfile(entry), "sha256").hexdigest()
                continue
            if rel not in EXTRA and not (rel.startswith(LINUX) and p.name.startswith("Kconfig")):
                continue
            if (
                entry.size > 4 * 1024**2
                or ".." in p.parts
                or p.is_absolute()
                or "\\" in rel
                or ":" in rel
            ):
                raise ValueError("Unexpected archive entry")
            target = BASE / KERNEL / Path(*p.parts)
            if target.is_reserved():
                raise ValueError("Unexpected path")
            put(target, tf.extractfile(entry).read())
            count += 1
    if not (TREE / DEF).is_file() or not binary:
        raise ValueError("Missing vendor inputs")
    report(
        "source-index.json",
        dict(
            kernel=KERNEL,
            sha256=ARCHIVE_SHA,
            texts=count,
            private_types=private_types,
            prebuilts=binary,
        ),
    )
    print(
        "Audited source texts",
        count,
        "AX prebuilt modules",
        len(binary),
        "private driver file types",
        dict(private_types),
    )


if __name__ == "__main__":
    main()
