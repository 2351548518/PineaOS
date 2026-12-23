"""Assemble immutable, separate application bundles on the ARM64 staging host."""

from pathlib import Path
import os, shutil, tempfile

BASE = Path(__file__).resolve().parents[2]
SDK_MODULES = (
    "pinea_runtime.py",
    "studio_bridge.py",
    "pinea_tools.py",
    "pinea_vision.py",
    "pinea_hal.py",
    "sdk_sequence.py",
    "sdk_flow.py",
    "sdk_controls.py",
)
HAL_FILES = (
    "hardware/clients/pinea_device.py",
    "models/pinea_models.py",
    "hardware/camera/pinea_camera.py",
    "hardware/npu/pinea_npu.py",
    "hardware/sensors/pinea_sensors.py",
)
HARNESS = ("sdk_native.py", "libgo_harness.so")

MODEL_APPS = frozenset(
    (
        "image_generation",
        "local_chat",
        "local_vlm",
        "map_ocr_cam2",
        "map_omni_cam2",
        "map_vision_cam2",
        "map_voxcpm_cam2",
        "speech",
    )
)


def model_dependencies(folder):
    """Describe shared drivers as installed paths, independently of staging layout."""
    import ast
    import hashlib

    if folder.is_symlink() or folder.parent.is_symlink():
        raise ValueError("Unexpected shared model directory link")
    result = {}
    for filename, required in (
        ("inference_adapter.py", {"Adapter"}),
        ("worker_adapter.py", {"run", "main"}),
    ):
        path = folder / filename
        if not path.is_file() or path.is_symlink():
            raise ValueError("Missing or linked shared driver: " + filename)
        data = path.read_bytes()
        tree = ast.parse(data, filename=filename)
        declared = {
            entry.name for entry in tree.body if isinstance(entry, (ast.FunctionDef, ast.ClassDef))
        }
        if not required <= declared:
            raise ValueError("Incomplete shared driver: " + filename)
        compile(tree, filename, "exec")
        result["local_chat/" + filename] = hashlib.sha256(data).hexdigest()
    return result


def check_model_drivers(source, installed):
    if model_dependencies(source) != model_dependencies(installed):
        raise ValueError("Shared model drivers do not match staging")


def sdk_sources(folder, *, staged=False):
    # Fail before publishing if a foreground action module was not staged.
    # The PC owns one copy of the Rust bridge. On the ARM staging host its
    # two artifacts already live with the other SDK modules.
    files = [folder / name for name in SDK_MODULES]
    files.extend(
        (folder / Path(rel).name if staged else folder.parents[2] / rel) for rel in HAL_FILES
    )
    if staged:
        files.extend(folder / name for name in HARNESS)
    else:
        go = folder.parents[2] / "agent/MiniCPM_Go"
        files.extend(
            (go / "native/crates/harness-core" / HARNESS[0], go / "build/harness45" / HARNESS[1])
        )
    for file in files:
        if file.is_symlink() or not file.is_file():
            raise ValueError("Invalid SDK module: " + file.name)
    raw = files[-1].read_bytes()
    symbols = (b"abi", b"new", b"current", b"status", b"begin", b"ack", b"cancel", b"free")
    if (
        raw[:6] != b"\x7fELF\x02\x01"
        or raw[16:20] != b"\x03\x00\xb7\x00"
        or not all(b"gh_" + s + b"\0" in raw for s in symbols)
    ):
        raise ValueError("Expected an ARM64 foreground harness")
    host = (folder if staged else folder.parent / "build" / "host59") / "libpinea_host59.so"
    if host.is_symlink() or not host.is_file():
        raise ValueError("Build PineaSDK/native_host/build.py before staging the SDK")
    raw = host.read_bytes()
    if (
        raw[:6] != b"\x7fELF\x02\x01"
        or raw[16:20] != b"\x03\x00\xb7\x00"
        or not all(
            b"ph_" + s + b"\0" in raw
            for s in (b"abi", b"open", b"load", b"close", b"contact", b"event", b"frame", b"wait")
        )
    ):
        raise ValueError("Expected the ARM64 page host")
    studio = host.with_name("pinea-studio")
    if studio.is_symlink() or not studio.is_file():
        raise ValueError("Missing native model client")
    header = studio.read_bytes()[:20]
    if header[:6] != b"\x7fELF\x02\x01" or header[18:] != b"\xb7\x00":
        raise ValueError("Expected an ARM64 model client")
    files.extend((studio, host))
    return files


NAMES = [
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


def assemble():
    sdk = sdk_sources(BASE / "PineaSDK/app", staged=True)
    folder = Path(tempfile.mkdtemp(dir=BASE, prefix="apps-"))
    for name in ["PineaSDK", *NAMES]:
        target = folder / ("sdk" if name == "PineaSDK" else name)
        target.mkdir()
        if name != "PineaSDK":
            shutil.copyfile(BASE / name / "build/libapp.so", target / "libapp.so")
        source = BASE / name / "app"
        for file in sdk if name == "PineaSDK" else source.glob("*.py"):
            if name != "PineaSDK" and not (
                file.name.endswith("_adapter.py") or file.name == "settings_wireless.py"
            ):
                continue
            if file.suffix == ".py":
                compile(file.read_bytes(), str(file), "exec")
            shutil.copyfile(file, target / file.name)
            if file.name == "pinea-studio":
                (target / file.name).chmod(0o755)
    check_model_drivers(BASE / "local_chat/app", folder / "local_chat")
    link = BASE / ".pending"
    link.symlink_to(folder.name)
    os.replace(link, BASE / "candidate")
    print(folder.name)


if __name__ == "__main__":
    assemble()
