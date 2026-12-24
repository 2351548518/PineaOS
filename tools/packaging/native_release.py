"""Build the C/C++ components of the public ARM64 preview with the offline SDK."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
GO = ROOT / "agent/MiniCPM_Go"
DESK = ROOT / "desktop/PineaDesk"
OUT = ROOT / "build/public"
sys.path.insert(0, str(GO / "tools/offline"))
from cross import LIB, ZIG, compile_one, WORKER, SERVICE, CACHE

# Relative source paths and link-only inputs. The sysroot is never copied.
PROGRAMS = {
    "shell-runner": ("agent/MiniCPM_Go/native/agent/sandbox/runner.cpp", "libcjson.so.1"),
    "node-guard": ("agent/MiniCPM_Go/native/node_guard.c", ""),
    "pineadesk-session": ("desktop/PineaDesk/launcher/session_manager.cpp", ""),
    "libdisplay24.so": (
        "desktop/PineaDesk/native/video_output.cpp desktop/PineaDesk/window/window_surface.cpp "
        "desktop/PineaDesk/window/window_manager.cpp desktop/PineaDesk/window/window_status.cpp",
        "-fvisibility=hidden",
    ),
    "libsettings_vo.so": ("hardware/display/settings_vo.cpp", ""),
    "libcamera_vo.so": ("hardware/display/camera_vo.cpp", "-ldl"),
    "camera_prepare": (
        "desktop/PineaDesk/native/settings_prepare.cpp",
        "-DPINEA_SENSOR libcrypto.so.3",
    ),
    "settings_prepare": ("desktop/PineaDesk/native/settings_prepare.cpp", "libcrypto.so.3"),
    "pinea-network": ("services/PineaNetwork/src/monitor.cpp", "libcurl.so.4"),
    "pinea-bt": (
        "services/PineaBluetooth/src/bt.cpp",
        "libgio-2.0.so.0 libgobject-2.0.so.0 libglib-2.0.so.0",
    ),
    "libgo_voice52.so": ("agent/MiniCPM_Go/native/voice/bridge.cpp", "-fno-exceptions -fno-rtti"),
    "libpreview.so": ("agent/MiniCPM_Go/native/preview.cpp", ""),
    "libgoaudio.so": (
        "agent/MiniCPM_Go/native/goaudio.cpp",
        "libasound.so.2 libspeexdsp.so.1 -Wl,-rpath,/opt/pineacam/minicpm-go/lib",
    ),
    "go-terminal": (
        "agent/MiniCPM_Go/native/terminal/main.cpp",
        "libsqlite3.so.0 libcjson.so.1 libcrypto.so.3",
    ),
    "goctl": ("agent/MiniCPM_Go/native/cli/main.cpp", "libcurl.so.4 libcjson.so.1"),
    # Sandboxed Lua jobs use an empty environment. Keep the fallback private.
    "go-plugin": (
        "agent/MiniCPM_Go/native/plugin.c",
        "liblua5.3.so.0 -Wl,-rpath,/opt/pineacam/minicpm-go/lib",
    ),
    "libobserve.so": (
        "agent/MiniCPM_Go/native/observe.c",
        "libax_sys.so libax_vo.so -Wl,-rpath,/opt/lib",
    ),
}
TARGET = [ZIG, "cc", "-target", "aarch64-linux-gnu.2.35"]


def imports(folder):
    # Import libraries encode the two board SONAMEs and symbol names only.
    # The linker records NEEDED, the dynamic loader supplies the actual drivers.
    for name, functions in {
        "sys": "Init Deinit Mmap Munmap",
        "vo": "Init Deinit GetLayerFrame ReleaseLayerFrame",
    }.items():
        soname = f"libax_{name}.so"
        src = folder / (name + ".S")
        symbols = [f"AX_{name.upper()}_{f}" for f in functions.split()]
        src.write_text(
            "".join(f".globl {s}\n.type {s}, %function\n{s}:\n" for s in symbols), encoding="ascii"
        )
        subprocess.run(
            [*TARGET, "-shared", "-nostdlib", f"-Wl,-soname,{soname}", src, "-o", folder / soname],
            check=True,
        )


def build(headers, temp, name):
    if name in ("go-agent", "minicpm-go"):
        task = WORKER if name == "go-agent" else SERVICE
        if not compile_one(task):
            raise RuntimeError(task)
        (OUT / name).write_bytes((CACHE / task).read_bytes())
        return
    srcs, opts = PROGRAMS[name]
    options = opts.split()
    includes = [DESK / "build/ax/include", headers / "libdrm", headers / "glib-2.0", headers]
    if srcs.endswith(".cpp"):
        options += ["-std=c++17", "-nostdinc++", "libstdc++.so.6", "libgcc_s.so.1"]
        if "-fno-exceptions" not in options:
            options += ["-fexceptions", "-fcxx-exceptions"]
        includes[:0] = [LIB / k for k in ("c++/11", "aarch64-linux-gnu/c++/11", "c++/11/backward")]
    includes += [LIB, LIB / "aarch64-linux-gnu"]
    flags = [
        "-O2",
        "-D_FORTIFY_SOURCE=2",
        "-fstack-protector-strong",
        "-Wno-unqualified-std-cast-call",
        "-Wl,-z,now",
        "-Wl,-z,relro",
        "-s",
        "-pthread",
    ]
    flags += ["-fPIC", "-shared", "-Wl,-z,defs"] if name.endswith(".so") else ["-fPIE", "-pie"]
    for path in includes:
        flags.extend(["-I", path])
    for opt in options:
        if opt.startswith("-"):
            flags.append(opt)
        else:
            flags.append(next(p / opt for p in (temp, LIB, headers) if (p / opt).is_file()))
    subprocess.run(
        [*TARGET, *srcs.split(), *flags, "-lm", "-lc", "-o", temp / name], cwd=ROOT, check=True
    )
    os.replace(temp / name, OUT / name)
    print("Built", name, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "headers", type=Path, help="Local Jammy ARM64 development headers and shared libraries"
    )
    parser.add_argument("targets", nargs="*")
    args = parser.parse_args()
    names = args.targets or [*PROGRAMS, "go-agent", "minicpm-go"]
    if len(names) != len(set(names)) or set(names) - set(PROGRAMS) - {"go-agent", "minicpm-go"}:
        parser.error("Unknown or repeated target")
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=OUT) as td, ThreadPoolExecutor(max_workers=3) as workers:
        temp = Path(td)
        imports(temp)
        list(workers.map(lambda name: build(args.headers.resolve(), temp, name), names))


if __name__ == "__main__":
    main()
