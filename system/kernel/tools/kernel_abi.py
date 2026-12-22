"""Resolve required ELF imports solely against actual exported symbols. Never load a module."""

import hashlib, io, re, sys
from pathlib import Path

BUILD = Path(__file__).resolve().parents[1] / "build"
KO_SHA = "37a563a2040f0b2ef9dfece5c1f3859b4422f31175088c3a36a8cc44f1d7995c"
ELF_SHA = "013df952a006db5e138b1edf6d8a68ecc50630adbd0d83a2d41e7f846163d738"
VERMAGIC = "4.19.125 SMP preempt mod_unload aarch64"
PROBES = {"PAGE", "TASK", "MM", "CSS", "GROUP", "PAGE_REF", "TASK_DL", "TASK_COMM"}


def read_probes(data):
    values = {}
    for name, value in re.findall(r"->PINEA_([A-Z_]+)\s+([0-9]+)\s", data.decode("ascii")):
        if name in values:
            raise ValueError("Duplicate ABI probe")
        values[name] = int(value)
    if set(values) != PROBES:
        raise ValueError("Incomplete ABI probe")
    return values


def parse_modules():
    wheel = BUILD / "kernel27/pyelftools-0.32-py3-none-any.whl"
    if wheel.resolve() != wheel or hashlib.sha256(wheel.read_bytes()).hexdigest() != ELF_SHA:
        raise ValueError("pyelftools changed")
    sys.path.insert(0, str(wheel))
    from elftools.elf.elffile import ELFFile

    paths = sorted((BUILD / "system27/firmware/soc/ko").glob("*.ko"), key=lambda p: p.name)
    digest = hashlib.sha256()
    modules = {}
    for path in paths:
        if path.resolve() != path or path.stat().st_size > 80 * 1024**2:
            raise ValueError(path.name)
        raw = path.read_bytes()
        digest.update(path.name.encode() + b"\0" + hashlib.sha256(raw).digest())
        elf = ELFFile(io.BytesIO(raw))
        info = dict(
            item.split("=", 1)
            for item in elf.get_section_by_name(".modinfo").data().decode().split("\0")
            if "=" in item
        )
        if (
            elf["e_machine"] != "EM_AARCH64"
            or elf["e_type"] != "ET_REL"
            or not elf.little_endian
            or info["vermagic"].strip() != VERMAGIC
            or elf.get_section_by_name("__versions") is not None
            or info["license"] not in {"GPL", "GPL v2", "Dual BSD/GPL"}
        ):
            raise ValueError("Unexpected driver metadata " + path.name)
        imports, exports = set(), set()
        for symbol in elf.get_section_by_name(".symtab").iter_symbols():
            if not symbol.name:
                continue
            if symbol["st_shndx"] == "SHN_UNDEF" and symbol["st_info"]["bind"] != "STB_WEAK":
                imports.add(symbol.name)
            elif symbol.name.startswith("__ksymtab_") and symbol["st_shndx"] != "SHN_UNDEF":
                exports.add(symbol.name[10:])
        modules[path.stem.replace("-", "_")] = dict(
            imports=imports, exports=exports, depends=set(filter(None, info["depends"].split(",")))
        )
    if digest.hexdigest() != KO_SHA or len(modules) != 28:
        raise ValueError("Driver backup drift")
    return modules


def kernel_exports(symvers, system_map):
    """System.map alone lists non-exported names, so require __ksymtab_ and Module.symvers."""
    exports = set()
    for line in symvers.decode("ascii").splitlines():
        crc, symbol, owner, policy, *rest = line.split()
        if owner != "vmlinux":
            continue
        if (
            not re.fullmatch("0x[0-9A-Fa-f]{8}", crc)
            or symbol in exports
            or not policy.startswith("EXPORT_SYMBOL")
        ):
            raise ValueError("Unexpected kernel export")
        exports.add(symbol)
    visible = set(
        re.findall(r"^[0-9a-fA-F]+\s+\w\s+__ksymtab_(\w+)$", system_map.decode("ascii"), re.M)
    )
    if not exports or exports - visible:
        raise ValueError("Kernel symbol table disagrees with export list")
    return exports


def resolve(modules, exports):
    providers = {}
    clashes = set()
    for name, info in modules.items():
        for symbol in info["exports"]:
            if symbol in providers or symbol in exports:
                clashes.add(symbol)
            providers[symbol] = name
    report = {}
    external = set()
    all_required = set()
    for name, info in sorted(modules.items()):
        required = info["imports"]
        all_required.update(required)
        board = {providers[s] for s in required if s in providers}
        kernel = required - providers.keys()
        external.update(kernel)
        report[name] = {
            "imports": len(required),
            "from_kernel": len(kernel),
            "from_peer": len(required) - len(kernel),
            "providers": sorted(board),
            "dependency_mismatch": sorted(board ^ info["depends"]),
            "missing": sorted(kernel - exports),
        }
    metadata_gaps = {
        k: r["dependency_mismatch"] for k, r in report.items() if r["dependency_mismatch"]
    }
    return {
        "required_references": sum(x["imports"] for x in report.values()),
        "unique_required": len(all_required),
        "unique_kernel_references": len(external),
        "unique_peer_references": len(all_required) - len(external),
        "missing": sorted(external - exports),
        "duplicate_exports": sorted(clashes),
        "kernel_exports": len(exports),
        "metadata_gaps": metadata_gaps,
        "resolution_pass": not (clashes or external - exports),
        "drivers": report,
        "pass": not (clashes or external - exports or metadata_gaps),
    }
