"""Offline AX module provenance and three Kconfig simulations. Optional pinned merge script."""

from pathlib import Path
from hashlib import file_digest
from collections import Counter
import json
import os
import re
import sys
import subprocess
import tempfile
import argparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel_fetch import BASE, KERNEL, WHEELS
from kernel_sources import TREE, DEF, put, report
import kernel_audit as audit
import kernel_effective as effective

BOARD = BASE.parent / "system27" / "firmware"
MODULES = BOARD / "soc" / "ko"
CONFIG = BOARD / "kernel.config"
VM = b"4.19.125 SMP preempt mod_unload aarch64"
MERGE_SHA = "1e1a365c35e66267a092ffd89a8d9ccb6cc097a585b7f65cf366dea85cfc2f9e"
DEF_SHA = "11de5af66cca5ac32a2e46d0190e216bb317ee71dae735510a16774dd011f569"
INDEX_SHA = "89cea66bcfc277e5935095b3f52beb7decbd8defa813a5dc06ee1bbeaa8318ca"


def wheels():
    for name, pinned in WHEELS.items():
        wheel = BASE / name
        with wheel.open("rb") as src:
            if wheel.resolve() != wheel or file_digest(src, "sha256").hexdigest() != pinned:
                raise ValueError("Unrecognised dependency")
        sys.path.insert(0, str(wheel))


def check_modules():
    from elftools.elf.elffile import ELFFile

    with (BASE / "source-index.json").open("rb") as src:
        if file_digest(src, "sha256").hexdigest() != INDEX_SHA:
            raise ValueError("Unexpected public SDK index")
    ref = json.loads((BASE / "source-index.json").read_text(encoding="utf8"))
    if ref["kernel"] != KERNEL:
        raise ValueError("Unexpected kernel")
    expected = ref["prebuilts"]
    found, exact, arm, version, versions = set(), 0, 0, 0, 0
    for path in MODULES.rglob("*.ko"):
        if path.resolve() != path or path.name in found or path.stat().st_size > 80 * 1024**2:
            raise ValueError("Unexpected or duplicate module")
        found.add(path.name)
        with path.open("rb") as src:
            if expected.get(path.name) == file_digest(src, "sha256").hexdigest():
                exact += 1
            src.seek(0)
            elf = ELFFile(src)
            arm += int(
                elf.elfclass == 64 and elf.little_endian and elf["e_machine"] == "EM_AARCH64"
            )
            tags = elf.get_section_by_name(".modinfo").data().split(b"\0")
            version += int(any(tag.rstrip() == b"vermagic=" + VM for tag in tags))
            versions += int(elf.get_section_by_name("__versions") is not None)
    if not found:
        raise ValueError("No modules")
    return dict(
        installed=len(found),
        arm64=arm,
        known_vermagic=version,
        symbol_versions=versions,
        ax_reference=len(expected),
        same_name=len(found.intersection(expected)),
        byte_identical=exact,
        only_on_board=len(found.difference(expected)),
    )


def config_flags(path):
    flags = {}
    for line in path.read_text(encoding="utf8", errors="replace").splitlines():
        m = re.fullmatch(r"# CONFIG_(\w+) is not set|CONFIG_(\w+)=([ymn])", line.strip())
        if m:
            flags[m[1] or m[2]] = m[3] or "n"
    return flags


def changes(before, after):
    return sorted(
        key for key in before.keys() | after.keys() if before.get(key, "n") != after.get(key, "n")
    )


def merge(bash, fragment):
    """Use the SDK merge script only, with pinned public files and no build targets."""
    script = TREE / "scripts/kconfig/merge_config.sh"
    with script.open("rb") as fp:
        if file_digest(fp, "sha256").hexdigest() != MERGE_SHA:
            raise ValueError("Unrecognised merge script")
    bash = bash.resolve(strict=True)
    with tempfile.TemporaryDirectory(dir=BASE) as td:
        work = Path(td)
        for name, payload in (
            ("merge_config.sh", script.read_bytes()),
            ("stock", (TREE / DEF).read_bytes()),
            ("extra", fragment.encode("ascii")),
        ):
            put(work / name, payload)
        env = {k: v for k, v in os.environ.items() if k.upper() in ("WINDIR", "SYSTEMROOT")}
        env.update(PATH=str(bash.parent), HOME=str(work), TEMP=str(work), TMP=str(work), LC_ALL="C")
        if os.name == "nt":
            env["PATH"] = str(bash.parent.parent / "usr" / "bin") + os.pathsep + env["PATH"]
        subprocess.run(
            [str(bash), "--noprofile", "--norc", "merge_config.sh", "-m", "stock", "extra"],
            timeout=60,
            cwd=work,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
        )
        return (work / ".config").read_bytes()


def simulate(bash):
    import kconfiglib as k

    seen = Counter()

    def shell(kc, _, command):
        # Replay GCC9 capability assumptions, never execute compiler probes.
        if "scripts/gcc-version.sh" in command:
            seen["assumed_gcc_90201"] += 1
            return "90201"
        if command == "uname -r":
            seen["release"] += 1
            return "4.19.125"
        if "clang-version.sh" in command:
            seen["not_clang"] += 1
            return "0"
        if "grep -q clang" in command:
            seen["not_clang"] += 1
            return "n"
        if "gcc-plugin.sh" in command or "-ge 40800" in command:
            seen["no_host_plugins"] += 1
            return ""
        if any(
            probe in command
            for probe in (
                "grep -q gcc",
                "gcc-goto.sh",
                "gcc -Werror",
                "ld -v --gc-sections",
                "cc-can-link.sh",
            )
        ):
            seen["assumed_compiler_support"] += 1
            return "y"
        raise ValueError("Unknown compiler probe")

    os.environ.update(
        ARCH="arm64",
        SRCARCH="arm64",
        KERNELVERSION="4.19.125",
        srctree=".",
        CC="gcc",
        LD="ld",
        KCONFIG_FUNCTIONS="_no_user_functions_",
    )
    k._shell_fn = shell
    os.chdir(TREE)
    kc = k.Kconfig(warn=False)
    # Never echo the board config, free-form text values, addresses or diagnostics.
    stock = (TREE / DEF).read_bytes()
    if CONFIG.resolve() != CONFIG or CONFIG.stat().st_size != len(stock):
        raise ValueError("Board configuration differs from this pinned release")
    with (TREE / DEF).open("rb") as fp:
        if file_digest(fp, "sha256").hexdigest() != DEF_SHA or stock != CONFIG.read_bytes():
            raise ValueError("Board configuration differs from this pinned release")
    flags = config_flags(CONFIG)
    defc = config_flags(TREE / DEF)
    kc.load_config(DEF)
    symbols = {s.name: s for s in kc.unique_defined_syms if s.type in (k.BOOL, k.TRISTATE)}
    before = {name: s.str_value for name, s in symbols.items()}
    stats = dict(
        kconfig_symbols=len(kc.unique_defined_syms),
        compiler_probes=dict(seen),
        byte_identical=True,
        vendor_merge=bool(bash),
        bool_flags=len(flags),
        defconfig_bool_flags=len(defc),
        defconfig_bool_delta=len(changes(defc, flags)),
        simulation_bool_delta=len(changes(before, flags)),
    )
    for cpu, name in [(None, "pids"), (False, "memory-pids"), (True, "memory-pids-cpu")]:
        fragment = ("CONFIG_CGROUP_PIDS=y" if cpu is None else audit.fragment(cpu)) + "\n"
        put(BASE / (name + ".fragment"), fragment.encode("ascii"))
        if bash:
            merged = BASE / (name + ".merged")
            put(merged, merge(bash, fragment))
            kc.load_config(str(merged))
        else:
            kc.load_config(DEF)
            kc.load_config(str(BASE / (name + ".fragment")), replace=False)
        after = {name: s.str_value for name, s in symbols.items()}
        profile = BASE / (name + ".flags")
        put(
            profile,
            "".join(
                "CONFIG_" + key + "=" + after[key] + "\n" for key in audit.FLAGS if key in after
            ).encode("ascii"),
        )
        diff = changes(before, after)
        checked = (
            (diff == ["CGROUP_PIDS"] and after["CGROUP_PIDS"] == "y")
            if cpu is None
            else audit.check_config(profile, cpu) == 0
        )
        with tempfile.TemporaryDirectory(dir=BASE) as td:
            expanded = Path(td) / "expanded"
            kc.write_config(str(expanded))
            delta = effective.compare(
                effective.read_config(TREE / DEF), effective.read_config(expanded), name
            )
        stats[name] = dict(
            changed=diff, check=checked and delta["pass"] and delta["changed_booleans"] == diff
        )
    return stats


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--bash", type=Path, help="Use Git Bash or Linux Bash to run pinned SDK merge_config.sh -m"
    )
    args = parser.parse_args()
    wheels()
    result = dict(
        kernel=KERNEL,
        modules=check_modules(),
        simulation=simulate(args.bash),
        kernel_compiled=False,
        board_abi_confirmed=False,
    )
    print(json.dumps(result, indent=2))
    m = result["modules"]
    if not (
        m["installed"] == m["arm64"] == m["known_vermagic"] == 28
        and m["symbol_versions"] == 0
        and m["same_name"] == m["ax_reference"] == m["byte_identical"] == 22
    ):
        return 1
    report("compatibility.json" if args.bash else "compatibility-pure.json", result)
    if result["simulation"]["simulation_bool_delta"] or not all(
        result["simulation"][name]["check"] for name in ("pids", "memory-pids", "memory-pids-cpu")
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
