"""Read-only ABI triage using board module DWARF. This does not infer actual runtime field use."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel_abi import BUILD, KO_SHA, parse_modules
from kernel_check import BASE, PROFILES, check_archive, abi_comparison

SIZES = {
    "page": "PAGE",
    "mm_struct": "MM",
    "task_struct": "TASK",
    "cgroup": "GROUP",
    "css_set": "CSS",
}
MEMBERS = {"comm": "TASK_COMM", "dl": "TASK_DL"}


def probe(elf):
    if not elf.get_section_by_name(".debug_info"):
        return {}
    found = {}
    # Take the first complete definition for each type, not merely a forward declaration.
    dwarf = elf.get_dwarf_info()
    for unit in dwarf.iter_CUs():
        for die in unit.iter_DIEs():
            if die.tag != "DW_TAG_structure_type" or "DW_AT_byte_size" not in die.attributes:
                continue
            if "DW_AT_name" not in die.attributes:
                continue
            name = die.attributes["DW_AT_name"].value.decode("ascii", "replace")
            if name not in SIZES or SIZES[name] in found:
                continue
            found[SIZES[name]] = die.attributes["DW_AT_byte_size"].value
            if name == "task_struct":
                for child in die.iter_children():
                    if child.tag != "DW_TAG_member" or "DW_AT_name" not in child.attributes:
                        continue
                    m = child.attributes["DW_AT_name"].value.decode("ascii", "replace")
                    if m in MEMBERS:
                        found[MEMBERS[m]] = child.attributes["DW_AT_data_member_location"].value
            if len(found) == len(SIZES) + len(MEMBERS):
                return found
    return found


def run():
    parse_modules()  # verifies the exact local backup and pins pyelftools
    from elftools.elf.elffile import ELFFile

    configs = abi_comparison(check_archive(BASE / "pids.raw"))
    measured = {}
    absent = []
    for path in sorted((BUILD / "system27/firmware/soc/ko").glob("*.ko")):
        with path.open("rb") as f:
            elf = ELFFile(f)
            values = probe(elf)
        if not values:
            absent.append(path.name)
            continue
        measured[path.name] = values
        print(path.name, values, flush=True)
    diff = {}
    for profile in PROFILES:
        target = configs[profile]["layout"]
        diff[profile] = {}
        for name, values in measured.items():
            mismatches = {k: [v, target[k]] for k, v in values.items() if v != target[k]}
            if mismatches:
                diff[profile][name] = mismatches
    details = {
        "module_set_sha256": KO_SHA,
        "compared": measured,
        "absent": absent,
        "differences": diff,
        "driver_compatibility_proven": False,
        "flash_approved": False,
    }
    print("Measured", len(measured), "Without DWARF layout", len(absent))
    print("Differences", {profile: len(v) for profile, v in diff.items()})
    report = BASE / "driver-layout.json"
    if report.resolve() != report or (report.exists() and report.stat().st_nlink != 1):
        raise ValueError("Unsafe report path")
    report.write_text(json.dumps(details, sort_keys=True, indent=2) + "\n", encoding="utf8")
    if diff["stock"] or len(measured) != 6:
        raise SystemExit("Review driver ABI mismatch")


if __name__ == "__main__":
    run()
