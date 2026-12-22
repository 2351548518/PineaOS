"""Build only the independent ARM64 FreeType probe and its unit tests."""

from pathlib import Path
import os
import subprocess

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LIBS = Path(os.environ.get("PINEA_SYSROOT") or ROOT / "build" / "sysroot").resolve()
TOOL = Path(os.environ.get("PINEA_TOOLCHAIN", ROOT / "build" / "toolchain"))
OUT = ROOT / "build" / "font59"
OUT.mkdir(parents=True, exist_ok=True)
LLD = TOOL / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
cmd = [
    TOOL / "bin/rustc.exe",
    "--remap-path-prefix",
    str(ROOT.parents[1]) + "=/pinea",
    "--edition=2021",
    "--target=aarch64-unknown-linux-gnu",
    "--sysroot",
    TOOL,
    "-C",
    "linker=" + str(LLD),
    "-C",
    "linker-flavor=ld.lld",
    "-C",
    "opt-level=3",
    "-C",
    "strip=symbols",
    "-C",
    "codegen-units=1",
    "-C",
    "relocation-model=pic",
    "-L",
    "native=" + str(LIBS),
    "-C",
    "link-arg=-z",
    "-C",
    "link-arg=noexecstack",
    "-C",
    "link-arg=-z",
    "-C",
    "link-arg=now",
    "-C",
    "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1",
]
for name in ("Scrt1.o", "crti.o", "crtn.o"):
    cmd += ["-C", "link-arg=" + str(LIBS / name)]
for name, flags in (("font_probe", []), ("font_tests", ["--test"])):
    path = OUT / name
    subprocess.run([*cmd, *flags, HERE / "font_probe.rs", "-o", path], check=True)
    raw = path.read_bytes()
    assert raw[18:20] == b"\xb7\0"
    print(path, len(raw))
