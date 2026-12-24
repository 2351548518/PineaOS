"""Cross-compile app code using the installed Rust target and the paired board's linker sysroot."""

from pathlib import Path
import os, sys, subprocess, hashlib, zipfile, json, tempfile

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
LIBS = Path(os.environ.get("PINEA_SYSROOT") or BASE / "build" / "sysroot").resolve()
TOOLCHAIN = Path(os.environ.get("PINEA_TOOLCHAIN") or BASE / "build" / "toolchain").resolve()
TARGET = "aarch64-unknown-linux-gnu"
import argparse, concurrent.futures
from functools import lru_cache

APPS = [
    "settings",
    "photos",
    "imu_ahrs",
    "benchmark",
    "mono_depth_estimation",
    "human_pose",
    "human_pose_classifier",
    "yolo11_seg",
    "yolo_obb",
    "ocr",
    "hand_landmarks",
    "face_landmarks",
    "face_emotion",
    "gesture_classifier",
    "scan_qrcode",
    "tracker_counter",
    "yoloworld",
    "self_learn_tracker",
    "self_learn_classifier",
    "camera",
    "classifier",
    "detector",
    "find_blobs",
    "line_tracking",
    "app_store",
    "desktop_monitor",
    "face_recognizer",
    "face_tracking",
    "http_file_browser",
    "image_generation",
    "local_chat",
    "local_vlm",
    "maixhub",
    "map_ocr_cam2",
    "map_omni_cam2",
    "map_vision_cam2",
    "map_voxcpm_cam2",
    "modelbest_update",
    "mouse",
    "picoclaw",
    "rtmp_live",
    "rtsp_stream",
    "speech",
    "thermal_camera",
    "thermal160_camera",
    "thermal256_camera",
    "thermal256_night_vision",
    "tof_camera",
    "usb_hand_ctrl",
    "usb_pose_mario",
    "webrtc_stream",
]

# Build dependencies before their consumers. Cargo and direct rustc must
# agree on the exact crates, including test binaries for shared modules.
FRAMEWORKS = {
    "PineaUI": ("pinea_ui", ()),
    "PineaInput": ("pinea_input", ("PineaUI",)),
    "PineaMedia": ("pinea_media", ("PineaUI",)),
    "PineaSDK": ("pinea_sdk", ("PineaUI", "PineaInput", "PineaMedia")),
}


def project_path(name):
    """Relative to the checkout, or to a temporary --check output tree."""
    return Path("frameworks" if name in FRAMEWORKS else "apps") / name


def compile_apps(name, test=False, release=False, *, output=None, local_weights=True):
    framework = name in FRAMEWORKS
    root = ROOT / project_path(name)
    out = output if output is not None else ROOT
    dest = out / project_path(name) / "build"
    dest.mkdir(parents=True, exist_ok=True)
    crate, dependencies = FRAMEWORKS[name] if framework else ("app_" + name, ("PineaSDK",))
    rlib = dest / ("lib" + crate + ".rlib")
    rust = TOOLCHAIN / "bin" / "rustc.exe"
    if not rust.is_file():
        raise SystemExit("Set PINEA_TOOLCHAIN to the Windows Rust toolchain for ARM64 Linux")
    if not LIBS.is_dir():
        raise SystemExit("Set PINEA_SYSROOT to the matching board's linker files")
    linker = TOOLCHAIN / "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
    dst = rlib if framework and not test else dest / ("tests" if test else "libapp.so")
    cmd = [
        rust,
        "--remap-path-prefix",
        str(ROOT) + "=/pinea",
        "--edition=2021",
        "--target",
        TARGET,
        "--sysroot",
        TOOLCHAIN,
        "--crate-name=" + crate,
        "-C",
        "linker=" + str(linker),
        "-C",
        "linker-flavor=ld.lld",
        "-C",
        "opt-level=3",
        "-C",
        "codegen-units=1",
        "-C",
        "strip=symbols",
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
    ]
    if name == "gesture_classifier" and local_weights:
        cmd.extend(["--cfg", 'feature="local-weights"'])
    # Transitive dependencies must be discoverable when linking a page;
    # only direct dependencies are visible as names in the Rust prelude.
    for module in FRAMEWORKS:
        directory = out / project_path(module) / "build"
        cmd += ["-L", "dependency=" + str(directory)]
    for dep in dependencies:
        dep_name = FRAMEWORKS[dep][0]
        lib = out / project_path(dep) / "build" / ("lib" + dep_name + ".rlib")
        cmd += ["--extern", dep_name + "=" + str(lib)]
    if framework and not test:
        subprocess.run(
            [*cmd, "--crate-type=rlib", "-C", "embed-bitcode=yes", root / "src/lib.rs", "-o", rlib],
            check=True,
        )
        return
    if test:
        cmd += ["--test", "-C", "link-arg=--dynamic-linker=/lib/ld-linux-aarch64.so.1"]
        for obj in ("Scrt1.o", "crti.o", "crtn.o"):
            cmd += ["-C", "link-arg=" + str(LIBS / obj)]
    else:
        cmd += ["--crate-type=cdylib", "-C", "link-arg=-z", "-C", "link-arg=defs"]
    if release:
        cmd += ["-C", "lto=thin"]
    subprocess.run([*cmd, root / "src/lib.rs", "-o", dst], check=True)
    raw = dst.read_bytes()
    assert raw[:6] == b"\x7fELF\x02\x01" and raw[18:20] == b"\xb7\x00"
    if not test:
        assert all(
            n + b"\0" in raw
            for n in (b'pd_abi', b'pd_start', b'pd_event', b'pd_frame', b'pd_close')
        )
    print(name, dst.name, len(raw), flush=True)


@lru_cache(maxsize=1)
def _staging():
    import runpy

    return runpy.run_path(str(BASE / "tools/assemble.py"))


def bundle(name, *, output=None):
    """Package one page and its private bridge, without staging files or an SDK copy."""
    root = ROOT / project_path(name)
    dest = (output if output is not None else ROOT) / project_path(name) / "build"
    members = {"libapp.so": (dest / "libapp.so").read_bytes()}
    for driver in sorted((root / "app").glob("*.py")):
        if not (driver.name.endswith("_adapter.py") or driver.name == "settings_wireless.py"):
            continue
        if driver.is_symlink():
            raise ValueError("Unexpected driver link")
        members[driver.name] = driver.read_bytes()
        compile(members[driver.name], driver.name, "exec")
    meta = {
        "application": name,
        "target": TARGET,
        "abi": 16,
        "files": {k: hashlib.sha256(v).hexdigest() for k, v in members.items()},
    }
    # ABI 16 keeps adapters in one application directory. Dependent bundles
    # record the required installed sibling bytes, not another mutable copy.
    staging = _staging()
    if name in staging["MODEL_APPS"]:
        if "model_adapter.py" not in members:
            raise ValueError("Missing model adapter for " + name)
        required = staging["model_dependencies"](ROOT / project_path("local_chat") / "app")
        if name == "local_chat":
            if not all(meta["files"].get(Path(k).name) == v for k, v in required.items()):
                raise ValueError("Shared model drivers changed during packaging")
        else:
            meta["requires"] = required
    members["bundle.json"] = json.dumps(meta, sort_keys=True).encode()
    archive = dest / (name + ".zip")
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        tmpfile = Path(tmp) / archive.name
        with zipfile.ZipFile(tmpfile, "w") as dst:
            for path, data in members.items():
                dst.writestr(zipfile.ZipInfo(path), data, compress_type=zipfile.ZIP_DEFLATED)
        os.replace(tmpfile, archive)
    print("Bundle", archive.name, archive.stat().st_size)


HOST_DIR = project_path("PineaSDK") / "build/host59"


def build_shared_host(test, output=None):
    # Single app bundles do not carry the host. Build it once per SDK release.
    import runpy

    builder = runpy.run_path(str(BASE / "native_host" / "build.py"))["build_host"]
    return builder(test, out=(output if output is not None else ROOT) / HOST_DIR)


def build_apps(
    names, release=False, test=False, packages=False, *, output=None, local_weights=True
):
    for module in FRAMEWORKS:
        compile_apps(module, output=output)
    if set(names) == set(APPS):
        build_shared_host(test, output)
    jobs = [(name, False, release) for name in names]
    if test:
        jobs += [(name, True, False) for name in [*FRAMEWORKS, *names]]
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        for job in [
            pool.submit(compile_apps, *args, output=output, local_weights=local_weights)
            for args in jobs
        ]:
            job.result()
    if packages:
        for name in names:
            bundle(name, output=output)


def check_apps(names, release=False):
    """Keep original Rust source paths. Changing those affects panic strings."""
    targets = [project_path(name) / "build/tests" for name in FRAMEWORKS]
    if set(names) == set(APPS):
        targets.extend(
            [HOST_DIR / "libpinea_host59.so", HOST_DIR / "pinea-studio", HOST_DIR / "host_tests"]
        )
    for name in names:
        targets.extend(
            project_path(name) / "build" / file for file in ("libapp.so", "tests", name + ".zip")
        )
    with tempfile.TemporaryDirectory(prefix="pinea-check-") as tmp:
        out = Path(tmp)
        build_apps(names, release, True, True, output=out)
        bad = [
            str(p)
            for p in targets
            if not (ROOT / p).is_file() or (out / p).read_bytes() != (ROOT / p).read_bytes()
        ]
    if bad:
        raise SystemExit("Missing or stale build artifacts:\n" + "\n".join(bad))
    print(
        f"Verified {len(targets)} artifacts for {len(names)} applications and {len(FRAMEWORKS)} frameworks."
    )


def main(project=None):
    p = argparse.ArgumentParser()
    if project is None:
        p.add_argument("projects", nargs="*")
    p.add_argument("--test", action="store_true", help="build ARM64 test executables too")
    p.add_argument(
        "--bundle",
        action="store_true",
        help="make one ZIP for each application, requires PineaSDK 16 on board",
    )
    p.add_argument("--release", action="store_true", help="also enable thin LTO")
    p.add_argument(
        "--check",
        action="store_true",
        help="rebuild libraries, tests and ZIPs in a temporary directory and compare without writing to any project",
    )
    a = p.parse_args()
    names = [project] if project else (a.projects or APPS)
    if not set(names) <= set(APPS):
        p.error("unknown Rust app")
    names = list(dict.fromkeys(names))
    if "gesture_classifier" in names:
        gesture = ROOT / project_path("gesture_classifier")
        if not (gesture / "src/gesture.weights").is_file() or (
            (a.test or a.check) and not (gesture / "tests/gesture-cases.txt").is_file()
        ):
            p.error(
                "Export the local model first with apps/gesture_classifier/tests/export_gesture.py"
            )
    if a.check:
        return check_apps(names, a.release)
    build_apps(names, a.release, a.test, a.bundle)


if __name__ == "__main__":
    main()
