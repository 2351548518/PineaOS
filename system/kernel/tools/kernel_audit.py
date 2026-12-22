"""Read-only Linux audit for PineaCAM. Run with python3 -IB /path/kernel_audit.py.

Only fixed counters, booleans and known names leave the machine. Boot images
are stat'ed, never opened. No /boot listing or raw boot parameters, storage
identifiers, environment, network settings, module addresses or process names.
"""

import gzip
import json
import os
from pathlib import Path
import re
import stat
import sys
import zlib

FLAGS = (
    "KERNFS",
    "PAGE_COUNTER",
    "EVENTFD",
    "MEMCG_KMEM",
    "SLOB",
    "SLUB",
    "SWAP",
    "MEMCG_SWAP",
    "RT_GROUP_SCHED",
    "MULTIUSER",
    "SMP",
    "PREEMPT",
    "ARM64",
    "CGROUPS",
    "MEMCG",
    "CGROUP_PIDS",
    "CGROUP_SCHED",
    "FAIR_GROUP_SCHED",
    "CFS_BANDWIDTH",
    "CGROUP_CPUACCT",
    "CPUSETS",
    "NAMESPACES",
    "UTS_NS",
    "IPC_NS",
    "USER_NS",
    "PID_NS",
    "NET_NS",
    "SECCOMP",
    "SECCOMP_FILTER",
    "MODULES",
    "MODVERSIONS",
    "MODULE_SIG",
    "MODULE_SIG_FORCE",
    "MODULE_UNLOAD",
    "IKCONFIG_PROC",
)
CONTROLLERS = {"memory", "pids", "cpu", "cpuset", "io", "hugetlb", "rdma", "misc"}
UNITS = ("minicpm-go", "pineacam-board-status", "pineadesk")
IMAGES = ("boot.bin", "uboot.bin", "atf.img", "dtb.img", "kernel.img")
AX_MODULES = (
    "ax_vo",
    "ax_fb",
    "ax_npu",
    "ax_ivps",
    "ax_proton",
    "ax_vin",
    "ax_isp",
    "ax_sys",
    "ax_pool",
    "ax_cmm",
    "ax_base",
)
LIMITS = ("memory.max", "pids.max", "cpu.max")
BASE = ("CGROUPS", "MEMCG", "CGROUP_PIDS")
CPU = ("CGROUP_SCHED", "FAIR_GROUP_SCHED", "CFS_BANDWIDTH")


def read(path, size=4096):
    try:
        with path.open("rt", encoding="ascii", errors="replace") as src:
            text = src.read(size + 1)
        return text.strip() if len(text) <= size else None
    except OSError:
        return None


def parse_config(src):
    """Only collect fixed, boolean Kconfig names. Ignore strings and addresses."""
    values = dict.fromkeys(FLAGS)
    for line in src:
        m = re.fullmatch(r"# CONFIG_(\w+) is not set|CONFIG_(\w+)=([ymn])", line.strip())
        if m and (m[1] or m[2]) in values:
            key = m[1] or m[2]
            if values[key] is not None:
                raise ValueError("Duplicate Kconfig entry")
            values[key] = m[3] or "n"
    return values


def config(path):
    try:
        with gzip.open(path, "rt", encoding="ascii", errors="replace") as src:
            return parse_config(src)
    except (EOFError, OSError, zlib.error, ValueError):
        return dict.fromkeys(FLAGS)


def fragment(cpu=False):
    """Input for the vendor's scripts/kconfig/merge_config.sh -m."""
    enabled = BASE + (CPU if cpu else ())
    return "\n".join("CONFIG_" + k + "=y" for k in enabled)


def check_config(path, cpu=False):
    """Check an effective .config after olddefconfig, never a source defconfig."""
    try:
        with path.open("rt", encoding="ascii", errors="replace") as src:
            values = parse_config(src)
    except (OSError, ValueError):
        print("Unreadable or ambiguous configuration", file=sys.stderr)
        return 2
    # This profile matches the paired AX630C / 4.19.125 board. MEMCG_KMEM is
    # implicit for SLUB here. Avoid enabling RT scheduling, swap or user NS.
    required = (
        BASE
        + (
            "ARM64",
            "SMP",
            "KERNFS",
            "PAGE_COUNTER",
            "EVENTFD",
            "SLUB",
            "MEMCG_KMEM",
            "MODULES",
            "IKCONFIG_PROC",
            "SECCOMP",
            "SECCOMP_FILTER",
        )
        + (CPU if cpu else ())
    )
    disabled = ("SLOB", "SWAP", "NAMESPACES") + (() if cpu else ("CGROUP_SCHED",))
    missing = [k for k in required if values[k] != "y"]
    drift = [k for k in disabled if values[k] != "n"]
    # Kconfig omits invisible children when the corresponding parent is off.
    drift += [k for k in ("RT_GROUP_SCHED", "MEMCG_SWAP", "USER_NS") if values[k] in ("y", "m")]
    print(
        json.dumps(
            {"profile": "cpu" if cpu else "base", "missing": missing, "unexpected": drift},
            sort_keys=True,
        )
    )
    return int(bool(missing or drift))


def controllers(path):
    content = read(path)
    return None if content is None else sorted(CONTROLLERS.intersection(content.split()))


def unit(root, group):
    # systemd's configured values do not establish kernel enforcement.
    limits = {}
    for name in LIMITS:
        val = read(group / name)
        limits[name] = val if val and re.fullmatch(r"(max|\d+)( \d+)?", val) else None
    members = read(group / "cgroup.procs", 65536)
    evidence = []
    if members is not None:
        for pid in members.split():
            if not pid.isdigit():
                continue
            proc = root / "proc" / pid
            status = read(proc / "status", 65536)
            if not status:
                continue
            fields = dict(re.findall(r"^(NoNewPrivs|Seccomp):\s*(\d+)$", status, re.M))
            private_mount = None
            try:
                private_mount = not (proc / "ns/mnt").samefile(root / "proc/1/ns/mnt")
            except OSError:
                pass
            evidence.append(
                (fields.get("NoNewPrivs") == "1", fields.get("Seccomp") == "2", private_mount)
            )
    return {
        "group_present": group.is_dir(),
        "v2_limits": limits,
        "processes_observed": len(evidence),
        "no_new_privs": sum(row[0] for row in evidence),
        "seccomp_filter": sum(row[1] for row in evidence),
        "different_mount_ns_from_pid1": sum(row[2] is True for row in evidence),
        "mount_ns_unknown": sum(row[2] is None for row in evidence),
    }


def storage(root):
    # Never emit mount sources, mount options, device paths, or disk IDs.
    targets = {"/": None, "/boot": None, "/sys/fs/cgroup": None}
    disks = {}
    mountinfo = read(root / "proc/self/mountinfo", 2**20)
    for line in (mountinfo or "").splitlines():
        pre, _, post = line.partition(" - ")
        fields, meta = pre.split(), post.split()
        if len(fields) < 6 or len(meta) < 2 or fields[4] not in targets:
            continue
        path = fields[4]
        fs = (
            meta[0]
            if meta[0] in ("vfat", "ext4", "cgroup", "cgroup2", "tmpfs", "overlay")
            else "other"
        )
        row = {"fs": fs, "read_only": "ro" in fields[5].split(",")}
        part = re.fullmatch(r"/dev/(mmcblk\d+)p(\d+)", meta[1])
        if part:
            disks[path] = part[1]
            kind = read(root / "sys/block" / part[1] / "device/type")
            row.update(media=kind if kind in ("SD", "MMC") else "unknown", partition=int(part[2]))
        targets[path] = row
    sizes = {}
    for name in IMAGES:
        try:
            entry = (root / "boot" / name).lstat()
            sizes[name] = entry.st_size if stat.S_ISREG(entry.st_mode) else None
        except OSError:
            sizes[name] = None
    return {
        "mounts": targets,
        "root_boot_same_mmc": disks["/"] == disks["/boot"]
        if disks.keys() >= {"/", "/boot"}
        else None,
        "boot_image_bytes": sizes,
        "boot_file_set_complete": all(sizes.values()),
        "boot_slot": "not verified",
        "external_recovery": "not verified",
    }


def modules(root, release):
    base = root / "lib/modules" / release
    loaded = []
    try:
        # initstate exists for dynamically loaded modules, unlike built-ins.
        loaded = [p.name for p in (root / "sys/module").iterdir() if (p / "initstate").is_file()]
        count = len(loaded)
    except OSError:
        count = None
    paths = ("soc/ko", "opt/ko", "opt/lib/modules", "usr/local/ko")
    dirs = [root / name for name in paths] + [base]
    found = set()
    for folder in dirs:
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            for path in folder.rglob("ax_*.ko*"):
                if (
                    re.fullmatch(r"ax_[a-zA-Z0-9_]+\.ko(?:\.xz|\.gz|\.zst)?", path.name)
                    and path.is_file()
                ):
                    found.add(path.name.split(".")[0])
        except OSError:
            continue
    active = {n for n in loaded if n.startswith("ax_")}
    return {
        "loaded_total": count,
        "ax_loaded": len(active) if count is not None else None,
        "known_ax_loaded": sorted(active.intersection(AX_MODULES)),
        "ax_module_names_on_disk": len(found),
        "ax_loaded_without_file_in_checked_dirs": len(active - found)
        if count is not None
        else None,
        "release_tree": base.is_dir(),
        "release_build_makefile": (base / "build/Makefile").is_file(),
        "release_module_symvers": (base / "build/Module.symvers").is_file(),
        "usr_src_present": (root / "usr/src").is_dir(),
    }


def audit(root, release, machine):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+[-+._A-Za-z0-9]*", release):
        raise ValueError("Invalid kernel release")
    groups = root / "sys/fs/cgroup"
    return {
        "kernel": re.match(r"\d+\.\d+\.\d+", release)[0],
        "arch": machine if machine in ("aarch64", "armv7l", "x86_64") else "other",
        "config": config(root / "proc/config.gz"),
        "controllers_v2": controllers(groups / "cgroup.controllers"),
        "delegated_to_children_v2": controllers(groups / "cgroup.subtree_control"),
        "system_slice_v2": controllers(groups / "system.slice/cgroup.controllers"),
        "services": {
            name: unit(root, groups / "system.slice" / (name + ".service")) for name in UNITS
        },
        "modules": modules(root, release),
        "boot": storage(root),
    }


def main(args):
    cpu = args[-1:] == ["--cpu"]
    if cpu:
        args = args[:-1]
    if args == ["--fragment"]:
        print(fragment(cpu))
        return 0
    if len(args) == 2 and args[0] == "--check-config":
        return check_config(Path(args[1]), cpu)
    if args or cpu or sys.platform != "linux":
        raise SystemExit(
            "Use no arguments on Linux, or --fragment [--cpu], "
            "or --check-config FILE [--cpu] offline"
        )
    uts = os.uname()
    print(json.dumps(audit(Path("/"), uts.release, uts.machine), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
