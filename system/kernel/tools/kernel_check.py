"""Verify a kernel29 VM result. Deliberately never approves writing or booting any image."""

import argparse, hashlib, io, json, re, sys, tarfile, tempfile, gzip
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kernel_effective as effective
from kernel_abi import BUILD, parse_modules, kernel_exports, read_probes, resolve

BASE = BUILD / "kernel29"
PROFILES = tuple(effective.PROFILES)
PROBE_NAMES = {k + "." + ext for k in PROFILES for ext in ("config", "abi")}
PAYLOAD = PROBE_NAMES | {"Image", "System.map", "Module.symvers", "modules.order", "target"}
ALLOWED = PAYLOAD | {"SHA256SUMS", "build.log"}


def check_archive(path):
    if not path.is_file() or path.stat().st_size != 128 * 1024**2:
        raise ValueError("VM output must be a local 128 MiB file")
    parts = {}
    with tarfile.open(path, mode="r:") as tf:
        for entry in tf:
            if entry.isdir() and entry.name in {".", "./"}:
                continue
            name = entry.name.removeprefix("./")
            if (
                not entry.isfile()
                or name not in ALLOWED
                or name in parts
                or entry.size < 0
                or entry.size > (64 if name == "Image" else 8) * 1024**2
            ):
                raise ValueError("Invalid or duplicate output member " + name)
            parts[name] = tf.extractfile(entry).read()
    if set(parts) != ALLOWED:
        raise ValueError("Missing outputs " + repr(sorted(ALLOWED - parts.keys())))
    validate(parts)
    return parts


def validate(parts):
    expected = {}
    for line in parts["SHA256SUMS"].decode("ascii").splitlines():
        m = re.fullmatch(r"([0-9a-f]{64})  ([a-zA-Z0-9_.-]+)", line)
        if not m or m[2] in expected:
            raise ValueError("Invalid manifest")
        expected[m[2]] = m[1]
    hashes = {k: hashlib.sha256(parts[k]).hexdigest() for k in PAYLOAD}
    if expected != hashes:
        raise ValueError("Output hashes disagree with VM")
    if parts["Image"][56:60] != b"ARM\x64" or b"Linux version 4.19.125 " not in parts["Image"]:
        raise ValueError("Unexpected Linux Image architecture or version")
    if not parts["modules.order"].strip():
        raise ValueError("Module build did not finish")
    return hashes


def embedded(profile, parts):
    image = parts["Image"]
    start = image.index(b"IKCFG_ST\x1f\x8b") + 8
    end = image.index(b"IKCFG_ED", start)
    if end - start > 1024**2:
        raise ValueError("Oversized IKCONFIG")
    with gzip.GzipFile(fileobj=io.BytesIO(image[start:end])) as gz:
        if gz.read(1024**2 + 1) != parts[profile + ".config"]:
            raise ValueError("Embedded configuration mismatch")
    symbols = {
        "CGROUP_PIDS": "pids_cgrp_subsys",
        "MEMCG": "memory_cgrp_subsys",
        "CGROUP_SCHED": "cpu_cgrp_subsys",
    }
    observed = set(
        re.findall(
            r"^[0-9A-Fa-f]+\s+\w\s+(\w+_cgrp_subsys)$", parts["System.map"].decode("ascii"), re.M
        )
    )
    expected = {symbol for key, symbol in symbols.items() if key in effective.PROFILES[profile]}
    if observed & set(symbols.values()) != expected:
        raise ValueError("Missing or unexpected controller in linked kernel")
    return sorted(observed)


def abi_comparison(parts):
    stock = BUILD / "system27/firmware/kernel.config"
    probes = {k: read_probes(parts[k + ".abi"]) for k in PROFILES}
    rows = {}
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        for profile in PROFILES:
            path = Path(tmp) / (profile + ".config")
            path.write_bytes(parts[profile + ".config"])
            result = effective.compare(
                effective.read_config(stock), effective.read_config(path), profile
            )
            if not result["pass"]:
                raise ValueError("Config drift " + repr(result))
            previous = read_probes(
                (BUILD / "system27/kbuild" / (profile + "-abi.log")).read_bytes()
            )
            if previous != probes[profile]:
                raise ValueError("Cross vs native probe mismatch " + profile)
            if profile == "stock":
                stock = path
            rows[profile] = {
                "options": result["candidate_options"],
                "deltas": result["changed_booleans"],
                "compiler_settings": result["compiler_setting_changes"],
                "layout": probes[profile],
                "changed_layout": {
                    name: [probes["stock"][name], v]
                    for name, v in probes[profile].items()
                    if probes["stock"][name] != v
                },
            }
    return rows


def report(profile):
    path = BASE / (profile + ".raw")
    if path.resolve() != path:
        raise ValueError("Path escaped build directory")
    parts = check_archive(path)
    logs = (BASE / (profile + ".log")).read_text(errors="replace")
    if (
        parts["target"] != profile.encode()
        or "K29 DONE=0" not in logs
        or "K29 linked" not in logs
        or not all(line in logs for line in parts["SHA256SUMS"].decode("ascii").splitlines())
    ):
        raise ValueError("Serial log does not confirm successful build")
    controllers = embedded(profile, parts)
    configs = abi_comparison(parts)
    exports = kernel_exports(parts["Module.symvers"], parts["System.map"])
    symbols = resolve(parse_modules(), exports)
    blockers = [
        "stock-initramfs-absent",
        "no-board-boot-or-driver-tests",
        "vendor-toolchain-differs",
        "unversioned-module-abi-unproven",
    ]
    if configs[profile]["changed_layout"]:
        blockers.append("abi-layout-changed")
    if symbols["missing"]:
        blockers.append("unresolved-imports")
    if symbols["duplicate_exports"]:
        blockers.append("duplicate-exports")
    if symbols["metadata_gaps"]:
        blockers.append("module-dependency-metadata-incomplete")
    return {
        "profile": profile,
        "linked": True,
        "image_bytes": len(parts["Image"]),
        "hashes": validate(parts),
        "modules_in_order": len(parts["modules.order"].splitlines()),
        "linked_controllers": controllers,
        "configs": configs,
        "symbol_check": symbols,
        "boot_tested": False,
        "flash_approved": False,
        "blockers": blockers,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=PROFILES)
    profile = parser.parse_args().target
    report_path = BASE / (profile + ".json")
    if report_path.resolve() != report_path or (
        report_path.exists() and report_path.stat().st_nlink != 1
    ):
        raise ValueError("Unsafe output path")
    details = report(profile)
    report_path.write_text(json.dumps(details, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {
        key: val for key, val in details.items() if key not in ("configs", "symbol_check", "hashes")
    }
    summary["symbol_counts"] = {k: v for k, v in details["symbol_check"].items() if k != "drivers"}
    print(json.dumps(summary, indent=2))
    result = details["symbol_check"]
    if not result["resolution_pass"] or result["metadata_gaps"] != {
        "ax_mipi_switch": ["ax_proton"]
    }:
        raise SystemExit(1)
