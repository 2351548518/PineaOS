"""Read-only comparison of two Linux olddefconfig outputs. Python 3.10+, no dependencies."""

from pathlib import Path
import argparse
import json
import re

BASE = {"CGROUP_PIDS", "MEMCG", "MEMCG_KMEM", "PAGE_COUNTER"}
CPU = {"CGROUP_SCHED", "FAIR_GROUP_SCHED", "CFS_BANDWIDTH"}
PROFILES = {
    "stock": set(),
    "pids": {"CGROUP_PIDS"},
    "memory-pids": BASE,
    "memory-pids-cpu": BASE | CPU,
}
REQUIRED = {
    "CGROUPS",
    "SMP",
    "PREEMPT",
    "ARM64",
    "KERNFS",
    "EVENTFD",
    "SLUB",
    "MODULES",
    "MODULE_UNLOAD",
    "IKCONFIG_PROC",
    "SECCOMP",
    "SECCOMP_FILTER",
}
OFF = {
    "MEMCG_SWAP",
    "SWAP",
    "SLOB",
    "NAMESPACES",
    "USER_NS",
    "RT_GROUP_SCHED",
    "MODVERSIONS",
    "MODULE_SIG",
}
COMPILER = {
    "GCC_VERSION",
    "CLANG_VERSION",
    "PLUGIN_HOSTCC",
    "CC_VERSION_TEXT",
    "AS_VERSION",
    "LD_VERSION",
}
MAX = 4 * 1024**2


def read_config(path):
    result = {}
    if not path.is_file() or path.stat().st_size > MAX:
        raise ValueError
    with path.open("rt", encoding="utf8") as fp:
        for line in fp:
            line = line.strip()
            m = re.fullmatch(
                r"# CONFIG_([A-Za-z0-9_]+) is not set|CONFIG_([A-Za-z0-9_]+)=(.+)", line
            )
            if not m:
                if line.startswith(("CONFIG_", "# CONFIG_")):
                    raise ValueError
                continue
            key = m[1] or m[2]
            if key in result:
                raise ValueError
            result[key] = m[3] or "n"
    if len(result) < 3000:
        raise ValueError
    return result


def compare(stock, candidate, profile):
    wanted = PROFILES[profile]
    changed = {
        k for k in stock.keys() | candidate.keys() if stock.get(k, "n") != candidate.get(k, "n")
    }
    booleans = {
        k
        for k in changed
        if stock.get(k, "n") in ("y", "m", "n") and candidate.get(k, "n") in ("y", "m", "n")
    }
    nonbool = changed - booleans
    bad_stock = {k for k in REQUIRED if stock.get(k) != "y"}
    bad_stock |= {k for k in OFF | BASE | CPU if stock.get(k, "n") != "n"}
    bad_candidate = {k for k in REQUIRED | wanted if candidate.get(k) != "y"}
    bad_candidate |= {k for k in (OFF | BASE | CPU) - wanted if candidate.get(k, "n") != "n"}
    extra = booleans - wanted
    # Stock-to-stock comparisons identify expected compiler drift separately.
    compiler_change = nonbool & COMPILER
    unplanned = nonbool - (COMPILER if profile == "stock" else set())
    ok = not (bad_stock or bad_candidate or extra or unplanned or wanted - booleans)
    return {
        "profile": profile,
        "pass": ok,
        "stock_options": len(stock),
        "candidate_options": len(candidate),
        "changed_booleans": sorted(booleans),
        "unexpected_booleans": sorted(extra),
        "invalid_stock": sorted(bad_stock),
        "invalid_candidate": sorted(bad_candidate),
        "other_value_changes": len(nonbool),
        "compiler_setting_changes": sorted(compiler_change),
        "unplanned_value_changes": len(unplanned),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", choices=PROFILES)
    parser.add_argument(
        "stock",
        type=Path,
        help="Stock olddefconfig from same compiler, or original .config for stock comparisons",
    )
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    try:
        data = compare(read_config(args.stock), read_config(args.candidate), args.profile)
    except (OSError, ValueError):
        print(
            json.dumps(
                {
                    "pass": False,
                    "error": "missing, malformed, duplicate or incomplete kernel configuration",
                }
            )
        )
        return 2
    print(json.dumps(data, sort_keys=True))
    return 0 if data["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
