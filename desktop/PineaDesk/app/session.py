"""One verified foreground client per display. No TCP server and no persistent frame files."""

import hashlib
import mmap
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import time
import pacing

HERE = Path(__file__).resolve().parent
APPS = Path("/maixapp/apps")
# Only binaries built with native/pineadesk.hpp can opt in. A regular
# MaixCDK binary must still be launched through the official daemon.
NATIVE = {}
SDK_ROOT = Path("/opt/pineacam/apps16")
SDK_NATIVE = {
    "camera": "f4a3be5d84d361cfa2da1cd7d0a92c8d72c8d44bd66a1bd8d9d2f806d7943112",
    "classifier": "bcfc36b6045ec3f19a5d08422795c0ce83641fe0d671323a17e3a769a094bac8",
    "detector": "66e18fb6c67c3f89b26ece1aba65f36e790bf76cc4730b4c437e1a56051f7071",
    "find_blobs": "f65d6b9abec05c603e8b400e8c9ff0155a1665023d1f5494c214f32e963b4218",
    "line_tracking": "7c6b1c7fbc5520657f269e508dbeec76bdf22b9ac113a891a8852e955d28eaea",
    "settings": "4bae71d87725e526a012115f49057b928436033c582d9d4d7da02ef5d8005161",
    "photos": "b957f30fed65d6ec806f60988688bf8a49df2ac0a207af9dab47ae6067dd94f2",
}
SDK_NATIVE.update(
    {
        "app_store": "1ae79487d465f8f526265d599dfab56bf03dfea46513a25b8dcd4a9c82c98808",
        "thermal_camera": "b32d184a3aad31dd4bbb4da3fe85aa821a3198b740f9875cdbe4daa2f0a35f24",
        "tof_camera": "4d0adf6a00775d5289e8dca7a0c37d4d47c2d30b38e12abb0b1a7012741e594b",
    }
)
SDK_SERVICES = {
    "image_generation": "4b9d80a2952b70e97f4af7fd95e88b231d9e9bfab95c50c81651543487ba236d",
    "local_chat": "516db8c6cba8db57e52d87f864a355748ccb987842c3dae5404082284676e766",
    "local_vlm": "9f6d5d745a190cb6c29e2f4e487bde60554d22ffaab20546d4799d2ddedb1d5f",
    "map_omni_cam2": "219137729e181dd861397a5d4f89d46c08b2a8c37e833dd783998d6de3f69cf6",
    "modelbest_update": "be87ef1e4de628f33ee11d81a9e2452a987fb6c6dfe986289b361638ef86dc25",
    "picoclaw": "169a04f096a68b36627d03735142a481bd4f06274dee0cf93e9821c798441d75",
    "speech": "a7134ea61fa883996fce7ea2269ca7a0dee06449013e45ea55ac05cbc5ea985d",
}
SDK_EXEC = "72f2c1ab572a8662aa01658397948349a29e19e01e7b464d91737b9143ecde57"
SDK_PAGES = frozenset(
    [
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
)
SDK_CAMERAS = frozenset(SDK_NATIVE) - {"settings", "photos"}

SDK_ENTRY = "1e452c5b11881d410a90bc2e780908c77b250d0876b50f7c1aaac2b6fd2484af"
SDK_REPLACED = frozenset(
    [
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
        "tracker_counter",
        "self_learn_tracker",
        "self_learn_classifier",
        "benchmark",
        "photos",
        "camera",
        "classifier",
        "detector",
        "find_blobs",
        "line_tracking",
        "imu_ahrs",
        "scan_qrcode",
        "desktop_monitor",
        "http_file_browser",
    ]
)


def sdk_ready(app_id):
    return (
        (SDK_ROOT / app_id / "libapp.so").is_file()
        and (SDK_ROOT / "sdk/pinea_runtime.py").is_file()
        and not (SDK_ROOT / app_id / "disabled").exists()
    )


ALLOWED = {
    "imu_ahrs": "26444dd83a6b5da8998f39f330093dd03dee5eabf3d6508c8ffea7c07f8decc7",
    "minicpm_go": "e642f8da7caab155e3fb0b32a9f4770378ff5640e596feaff95b266d210a7b46",
    "benchmark": "3b6ce5106f364680b9b136b5c4da63d0c537559371f4ff203306130cfbb3bc0d",
}
# The spare has not opened any media or loaded app code. Only the accepted
# local Rust viewers may start from it, and only as a one-shot child.
GO53_ELF = "8bdc840f571ab545d1c556121f946a61c364d2ffc48b5d9ead6c6096a0f53eab"
# The same UI rebuilt with rustc --remap-path-prefix for a relocatable checkout.
GO53_PORTABLE_ELF = "6400c74d6d79db374b90447e137abc06fa91d20b9d89ff8ae8965cec80795996"
GO53_MODULAR_ELF = "2b43807881ab61cf10cba58c4801bc26abbc5b5ae967f75530599e9dc84923db"
# Rebuilt from the normalized source tree. Keep older, verified board packages runnable.
GO_FRONTEND_ELF = "965dbe1809091ab5cc20d48919b91e85bec574659db0e5acf7bc851df8cb4aeb"
# Receipt-aware status strip and scoped follow-up actions.
GO_PROGRESS_ELF = "03a0840918ed898ab1a4d42f56a747f6922385c7ab60f4b3520ae831d23e40ac"
GO53_ENTRY = "e642f8da7caab155e3fb0b32a9f4770378ff5640e596feaff95b266d210a7b46"


def warmable(name):
    # Never spend a spare interpreter on a native window.
    if name == "minicpm_go":
        return False
    # Only the two in-process pages lack a managed SDK client. A warm
    # interpreter owns no device. wake() verifies the application again and
    # the scanner asks the desktop for the UART only on actual serial use.
    return name in ALLOWED or (
        name in SDK_PAGES and name not in ("settings", "photos") and sdk_ready(name)
    )


# All other resource clients start cold. Never reuse a process after a device use.
EXPERIMENTAL = {
    "desktop_monitor": "8d14e4b3d393cd80d63d8997ea225f1f6fab938da40fed85ad75730834e01ad0",
    "http_file_browser": "4b90d26f8b4fe675f332c2dc307c1d42c7b6f28e92150c7dc9bea54a966cab9c",
    "mouse": "ff168f0129c393ab36ba202a3cb502e1d1e5f121e5c1dd5ed5904902f0d12eb3",
    "thermal256_camera": "82cdacd7be4117a33e87d6a0515edbe49a0c404a4a6e16c0231610eaffeda5ef",
    "thermal256_night_vision": "8c5e3f625369fa522153affb935e0fb957d76b49d38dfe2070dc8e1155e0c543",
    "rtsp_stream": "e1d808eff462066d5dacec8d3d098aa71d26c5f81b6eb30da3dd6fe8e524f91d",
    "rtmp_live": "22d3c38da582c852f1a8c56fd7b05c62c54cdefa6be67e825a580d0ec19639e3",
    "face_emotion": "c49d22ae6f6bc04ed66d92907cfbec387535655f8d467573ce0c0816cc9872ad",
    "face_landmarks": "65d3df28fa55bc1cafc3881c6e4f509c79b84885671e92e3c5a4c4f5b7063aa2",
    "face_recognizer": "0383c47e0cabdbd74eed3ffdd707686b642007ab50fa163246692146613321d4",
    "face_tracking": "a9d65cd6d25cffa1b32ea9d368286d07c6d26d817fe839b222e7c05486028869",
    "gesture_classifier": "594c07dae5a0db5d4d7a3955ff8c01d5c4bbaa6341c450afff6746954ce1dfbe",
    "hand_landmarks": "01338acf5e10bcd4f896fe2eee972c12168df181397d222e7475b050985b6855",
    "human_pose": "adefb984bda301214fdd6e19e308e8ce4ab1a496a9c4f53a2f89e84f468a876a",
    "human_pose_classifier": "2cbb4dfa07de1cd6e0543554091834310991bb6ce46c25325871d28d13822a60",
    "mono_depth_estimation": "4a37d2a5d1dba3837ea44f59dbd3a387207c39767f85c7f30b5665ef8c61b9a3",
    "ocr": "982aca826341e7114621ec53d646dcf5a63b8755a2c8d0ec582fb4236750f6ab",
    "self_learn_classifier": "d35cce0c2864e440fefe574cd22e5d6225574d9b3089a87d23da61a2a1cf0cd0",
    "self_learn_tracker": "9caa8e5f54c5f18d87e0208c6f9578dd5bb85fa0ae04c656d3866033c6a35dfa",
    "tracker_counter": "473114f1daf2b9a73cc453d82bd154f4a0cf0a717ab761e1ac0f9ba21d0db8dc",
    "yolo11_seg": "33bc6ed5f632bbc766a07a6e84800daf7a5490c1fb6ea074850753b80e50e1a0",
    "yolo_obb": "d84e4e36c0b4d6a5bd8f5f3cc05317c85945976db90919ace8a196b7f1a482a8",
    "yoloworld": "e5ca340e3d846e065ee573b45aa4e80c8071835c92b6278d09ec4f8e9180418b",
}
EXTENDED = {
    "maixhub": "bc10352b839f385c58a200ba4032b3ebcd46ea62154bd16e7044ca17b034ea76",
    "map_vision_cam2": "de1d2347865c057875ed7f3c18e1dc26dada9e3aac86769032d0208f8bba6510",
    "map_voxcpm_cam2": "fc97fda5437f2af82e98119f7580a71ef8972d7365c1a83d38f10dc031fd1a71",
    "map_ocr_cam2": "bcf2c3c2679e94e828893c22654636758fcc0f012a75aa6751fca353196cee9d",
    "scan_qrcode": "43604d998c037b8e7f70a24b7e42204d7a825f3d4321365f3b9d43e5d2282d76",
    "thermal160_camera": "ced696e3e0318e6dc9bb36df9962964c907e1edf180559fe3276da566e7e4fe2",
    "usb_hand_ctrl": "19f821b4cc5544aa331e1291c4ea0f740db440769022f3c5fab087021a6510be",
    "usb_pose_mario": "bbd4c5982db05fd71d0b8467d1d312fda5d156d6609d395a2e0e2fd08c64febb",
    "webrtc_stream": "b5771d7f4f3d7408ee0cb3f438fe7990ed1a7fa85e84d0c758b1b6a214a33c46",
}
RESOURCE_CLIENTS = (
    frozenset(EXPERIMENTAL) | frozenset(EXTENDED) | SDK_CAMERAS | frozenset(SDK_SERVICES)
)

# Only the camera (with its own mux grace) and local, read-only SDK previews
# can surrender the foreground before waitpid. Keep apps with UART, USB HID,
# saved training data, QR actions or network streams on the synchronous path.
CAPTURE_CLIENTS = frozenset(
    (
        "camera",
        "classifier",
        "detector",
        "tracker_counter",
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
    )
)


def capture_client(name):
    return name in CAPTURE_CLIENTS


def can_overlap_capture(name):
    # A verified app must neither open capture hardware nor inspect media
    # being finalized. Even settings and desktop monitor have QR scanners.
    return name in ("benchmark", "imu_ahrs")


MAP_ENTRIES = {
    "map_vision_cam2": "6e95015ce703c381293f28b2394cc6fe4f7c17fd636ec8eab804073f06c91488",
    "map_voxcpm_cam2": "80a99c55722da7d65a17fb517655e5d0a9bf2472eb53095ecc03d49ffcb8c8bc",
    "map_ocr_cam2": "d805239bb66a0ed98f07f70a45098339919cf5817f88a53e9732e4a3587c4472",
}
MAP_ROOT = Path("/maixapp/modelbest")
MAP_UI = "d556b37477a4603e6b5cef34dd2ad2fd3dbb1f9545436bd5102ed2c75033809c"
MAP_BOOT = "5158d1a9cdfee8bbbf4f9e31dcf87b2b62d89c7e4e3a54534db52ccfd086ea90"
MAIXHUB_UI = "d477396a4b3a6f5713e69c9e0b820c047442d01f9423c3daacba2ef7d6e3c077"
NEEDS_NOTICE = {
    "desktop_monitor": "联网读取电脑状态，可保存连接设置。",
    "http_file_browser": "开启文件共享，局域网设备可读取板上文件。",
    "mouse": "通过 USB 向连接的电脑发送鼠标操作。",
    "thermal160_camera": "使用 UART2 串口连接热成像外设。",
    "thermal256_camera": "使用热成像外设和镜头，可保存采集数据。",
    "thermal256_night_vision": "使用热成像和夜视外设，会配置硬件引脚。",
    "rtsp_stream": "开启镜头、麦克风和局域网音视频服务。",
    "rtmp_live": "使用镜头和麦克风，可向网络推送音视频。",
    "webrtc_stream": "开启视频服务，可修改网络连接和登录状态。",
    "face_tracking": "使用镜头，可驱动已连接的云台。",
    "face_recognizer": "使用镜头，可保存或清除本机人脸库。",
    "self_learn_classifier": "使用镜头，可保存和删除本地训练数据。",
    "yoloworld": "使用镜头和麦克风，可保存新的识别类别。",
    "maixhub": "可联网收发数据、开启镜头和管理本地模型。",
    "map_vision_cam2": "官方图像问答会使用镜头和云端服务。",
    "map_ocr_cam2": "官方文字识别会使用镜头和云端服务。",
    "map_voxcpm_cam2": "官方语音合成会联网，可能录音和播放声音。",
    "scan_qrcode": "使用镜头，可通过串口发送扫码结果。",
    "usb_hand_ctrl": "使用镜头，通过 USB 控制已连接的电脑。",
    "usb_pose_mario": "使用镜头，通过 USB 向电脑发送键盘操作。",
}
WIDTH, HEIGHT = 640, 480
SIZES = {b'R': WIDTH * HEIGHT * 3, b'Q': WIDTH * HEIGHT * 4}
CAPACITY = max(SIZES.values())
POS = struct.Struct("!HHB")


def _pinned(root, path, digest):
    # Check every parent component of indirect UI entry points. Do not import
    # third-party code or follow a second application-controlled symlink.
    if path.resolve() != path or not path.is_file():
        return False
    item = path
    while True:
        attrs = item.stat()
        if attrs.st_uid or attrs.st_mode & 0o022:
            return False
        if item == root:
            break
        if item.parent == item:
            return False
        item = item.parent
    if path.stat().st_size > 512 * 1024:
        return False
    return hashlib.sha256(path.read_bytes()).hexdigest() == digest


def _map_verified(app_id):
    current = MAP_ROOT / "current"
    release = MAP_ROOT / "releases" / "1.1.12"
    folder = release / "apps" / app_id
    return (
        current.is_symlink()
        and not current.lstat().st_uid
        and current.resolve(strict=True) == release
        and _pinned(MAP_ROOT, MAP_ROOT / "boot.py", MAP_BOOT)
        and _pinned(MAP_ROOT, folder / "main.py", MAP_ENTRIES[app_id])
        and _pinned(MAP_ROOT, folder / "device" / "cam2_app.py", MAP_UI)
    )


def managed_python(app_id):
    return (app_id in ALLOWED or app_id in RESOURCE_CLIENTS) and verified(app_id)


def verified_port(app_id):
    # Read-only check for pre-migration firmware or the small SDK entry.
    # Neither native executable is run by the display host.
    if app_id not in SDK_NATIVE:
        return False
    p = APPS / app_id / app_id
    try:
        if (
            p.resolve() != p
            or not p.is_file()
            or p.parent.stat().st_mode & 0o022
            or p.parent.stat().st_uid
        ):
            return False
        st = p.stat()
        if st.st_uid or st.st_gid or st.st_mode & 0o7777 not in (0o644, 0o755, 0o775):
            return False
        if st.st_size > 24 * 1024 * 1024:
            return False
        with p.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        return digest == SDK_NATIVE[app_id] or (
            st.st_mode & 0o7777 == 0o755 and digest == SDK_EXEC and sdk_ready(app_id)
        )
    except (OSError, ValueError):
        return False


def verified(app_id):
    if app_id == "minicpm_go":
        return go_native53(APPS / app_id)
    if app_id in SDK_CAMERAS:
        return sdk_ready(app_id) and verified_port(app_id)
    if app_id in SDK_SERVICES and not sdk_ready(app_id):
        return False
    expected = (
        SDK_SERVICES.get(app_id)
        or ALLOWED.get(app_id)
        or EXPERIMENTAL.get(app_id)
        or EXTENDED.get(app_id)
        or NATIVE.get(app_id)
    )
    if not expected:
        return False
    path = APPS / app_id / (app_id if app_id in NATIVE else "main.py")
    try:
        if path.resolve() != path or not path.is_file():
            return False
        if app_id in NATIVE and not os.access(path, os.X_OK):
            return False
        for item in (path, path.parent):
            attrs = item.stat()
            # This one vendor script ships as root:root 0775 under a 0750
            # directory. Accept only those precise attributes and pinned bytes.
            thermal = (
                app_id in ("thermal160_camera", "picoclaw")
                and item == path
                and attrs.st_gid == 0
                and attrs.st_mode & 0o7777 == 0o775
            )
            if attrs.st_uid or (attrs.st_mode & 0o022 and not thermal):
                return False
        if app_id not in NATIVE and path.stat().st_size > 512 * 1024:
            return False
        value = hashlib.sha256(path.read_bytes()).hexdigest()
        if app_id in SDK_PAGES and value == SDK_ENTRY:
            return sdk_ready(app_id)
        if app_id in SDK_PAGES and value == expected and sdk_ready(app_id):
            return True
        if app_id in MAP_ENTRIES:
            return value == expected and _map_verified(app_id)
        if app_id == "maixhub":
            return value == expected and _pinned(
                path.parent, path.parent / "maixhub" / "ui.py", MAIXHUB_UI
            )
        return value == expected
    except (OSError, RuntimeError):
        return False


def go_native53(root):
    binary = root / "go-ui53"
    try:
        if not binary.is_file() or binary.resolve() != binary:
            return False
        info = binary.stat()
        if (
            info.st_uid
            or info.st_gid
            or info.st_mode & 0o7777 != 0o755
            or info.st_nlink != 1
            or not 10000 < info.st_size <= 6 * 1024 * 1024
        ):
            return False
        if not _pinned(root, root / "main.py", GO53_ENTRY):
            return False
        with binary.open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest() in (
                GO53_ELF,
                GO53_PORTABLE_ELF,
                GO53_MODULAR_ELF,
                GO_FRONTEND_ELF,
                GO_PROGRESS_ELF,
            )
    except (OSError, RuntimeError, ValueError):
        return False


# These pages are self contained until the first explicit model/device action.
# Agent observation still needs the managed controller and its revocation ticket.
STUDIO_PAGES = frozenset(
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
STUDIO_DIGEST = "31de9d0c121c86a72d5c021b959fdf35693d13274f418e4fb5ebc7bf3f9be72e"


def studio_client(app_id):
    if app_id not in STUDIO_PAGES or not sdk_ready(app_id):
        return None
    release = SDK_ROOT.resolve(strict=True)
    path = release / "sdk/pinea-studio"
    if not os.path.lexists(path):
        return None  # Older SDK release.
    if (
        release.parent != SDK_ROOT.parent
        or not _pinned(release.parent, path, STUDIO_DIGEST)
        or path.stat().st_nlink != 1
        or not os.access(path, os.X_OK)
    ):
        raise ValueError("Unverified native model client")
    return path


def start_client(app_id, fd, link, *, native=False):
    if app_id and not verified(app_id):
        raise ValueError("Application version changed")
    path = studio_client(app_id) if native else None
    if path:
        try:
            from maix import sys as board

            small = int(board.memory_info()["hw_total"]) < (4 << 30)
        except (ImportError, AttributeError, KeyError, ValueError, TypeError, OSError):
            small = True
        return subprocess.Popen(
            [str(path), app_id, str(fd), str(link), str(int(small))],
            cwd=str(APPS / app_id),
            pass_fds=(fd, link),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    if app_id == "minicpm_go":
        path = APPS / app_id / "go-ui53"
        return subprocess.Popen(
            [str(path), str(fd), str(link)],
            cwd=str(path.parent),
            pass_fds=(fd, link),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    if app_id in NATIVE:
        path = APPS / app_id / app_id
        return subprocess.Popen(
            [str(path), str(fd), str(link)],
            cwd=str(path.parent),
            pass_fds=(fd, link),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
    return subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-B",
            "-u",
            str(HERE / "client.py"),
            app_id or "@idle",
            str(fd),
            str(link),
        ],
        cwd=str(APPS / app_id if app_id else HERE),
        pass_fds=(fd, link),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
    )


class Session:
    def __init__(self, app_id, *, native=False):
        self.native = native
        self.app_id = app_id
        self.quick_settings = False
        self.back_supported = False
        self.back_pending = False
        self.open_gallery = False
        self.request_uart = None
        self.uart_granted = False
        self.open_after = None
        self.flow = None
        self.leaving = False
        self.activity_page = False
        self.frames = 0
        self.started = time.monotonic()
        self.ready = False
        self.last = 0
        self.finished = False
        self.stopping = 0
        self.proc = None
        self.sock = None
        self.buffer = None
        self.warmed = False
        self.parked = False
        self.resumed = False
        self.detached = False
        self.offer63 = None
        self.card63 = None
        self.handoff63 = False
        self.poll63 = 0.0

    def __enter__(self):
        if self.proc is not None:
            return self
        import fcntl

        fd = os.memfd_create("pineadesk-frame", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        try:
            os.ftruncate(fd, CAPACITY)
            fcntl.fcntl(
                fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_SEAL
            )
            self.buffer = mmap.mmap(fd, CAPACITY, access=mmap.ACCESS_READ)
            self.sock, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with peer:
                self.proc = start_client(self.app_id, fd, peer.fileno(), native=self.native)
            self.sock.settimeout(1)
            return self
        except BaseException:
            self.close()
            raise
        finally:
            os.close(fd)

    def wake(self, name):
        if self.app_id or not warmable(name) or not verified(name):
            raise ValueError("Unsupported warm launch")
        self.app_id = name
        self.started = time.monotonic()
        self.sock.sendall(name.encode("ascii"))
        return self

    def request_stop(self):
        self.back_pending = False
        if not self.stopping:
            self.stopping = time.monotonic()

    def request_back(self):
        """Send one semantic Back at the next SDK input transaction.

        The client can be drawing or polling a device at release. Sending
        unsolicited data would desynchronise its lock-step frame protocol.
        """
        if not (self.back_supported and self.frames and not self.stopping):
            return False
        self.back_pending = True
        return True

    def resume(self):
        if not self.parked or self.proc.poll() is not None or not verified(self.app_id):
            raise ValueError("Session cannot resume")
        self.sock.sendall(b'K')
        self.parked = False
        self.handoff63 = False
        self.resumed = True
        self.frames = 0
        self.started = time.monotonic()
        return self

    def step(self, display, touch, timeout=0.04):
        """Handle a single message. ACK follows scanout submission, so the buffer cannot tear."""
        now = time.monotonic()
        if self.stopping and now - self.stopping > (50 if self.app_id == "camera" else 6):
            return False
        if not self.frames and not self.stopping and now - self.started > 14:
            raise TimeoutError("No initial frame")
        if not select.select([self.sock], [], [], max(0, timeout))[0]:
            return self.proc.poll() is None
        op = self.sock.recv(513)
        if not op:
            return False
        if len(op) > 512:
            raise ValueError("Message too large")
        if op == b'W':
            self.warmed = True
            return True
        response = b'K'
        if self.detached and self.stopping and op in (b'T', b'A', b'Z'):
            # A retired camera has no input gate. Never consume the next
            # desktop contact, even when the client was already polling.
            response = b'X'
        elif op in SIZES:
            if not self.stopping:
                display(op, self.buffer[: SIZES[op]])
                self.frames += 1
                self.last = time.monotonic()
        elif op in (b'T', b'Z') and self.back_pending:
            # The independent touch pump already consumed the gesture.
            pass
        elif op == b'Z' and self.app_id in SDK_PAGES and self.ready and self.frames:
            if self.stopping:
                response = b'X'
            else:
                sample = touch.read_quiet if hasattr(type(touch), "read_quiet") else touch.read
                x, y, down = sample()
                response = POS.pack(
                    max(0, min(WIDTH - 1, int(x))), max(0, min(HEIGHT - 1, int(y))), bool(down)
                )
        elif op == b'T' or (
            op == b'J' and self.app_id == "minicpm_go" and self.frames and self.ready
        ):
            if op == b'J' and not self.stopping:
                if hasattr(type(touch), "read_idle"):
                    x, y, down = touch.read_idle()
                else:
                    # Input adapters used in off-screen tests only implement read.
                    time.sleep(0.035)
                    x, y, down = touch.read()
            else:
                x, y, down = touch.read()
            response = POS.pack(
                max(0, min(WIDTH - 1, int(x))), max(0, min(HEIGHT - 1, int(y))), bool(down)
            )
            if (
                self.app_id == "minicpm_go"
                and self.frames
                and self.ready
                and not self.stopping
                and not self.leaving
                and not self.open_after
                and not self.quick_settings
            ):
                import agent_bridge

                panel = getattr(touch, "controls", None)
                if agent_bridge.go_offer(self, down or bool(panel and panel.busy)):
                    response = b'P'
        elif op == b'Y?' and self.ready and self.app_id in SDK_PAGES:
            response = getattr(self, "agent_ticket", None) or b'N'
            self.agent_ticket = None
        elif op == b'A':
            response = b'1' if touch.available() else b'0'
        elif op == b'L' and self.ready and self.app_id in RESOURCE_CLIENTS:
            # A display-only app may wait for app.need_exit() without ever
            # asking for a new touch or frame. Let it clean up normally.
            response = b'Y' if self.stopping else b'K'
            self.sock.sendall(response)
            return True
        elif op == b'UART?' and self.app_id == "scan_qrcode" and self.ready:
            if self.stopping or self.detached or self.finished or self.back_pending:
                response = b'X'
            elif not self.uart_granted:
                if self.request_uart is None or not self.request_uart(self):
                    response = b'X'
                else:
                    self.uart_granted = True
        elif op == b'I':
            self.ready = True
        elif (
            op == b'V'
            and self.ready
            and not self.frames
            and not self.back_supported
            and self.app_id in SDK_PAGES
            and self.app_id not in ("settings", "photos")
        ):
            self.back_supported = True
        elif op == b'H' and self.app_id == "minicpm_go" and self.ready and self.frames:
            # Visual hint only. The client still owns its audio/media cleanup
            # and the parent will wait for its regular end-of-session packet.
            self.leaving = True
        elif op == b'D' and self.app_id == "minicpm_go" and self.frames:
            self.quick_settings = True
        elif op == b'B' and self.app_id == "minicpm_go":
            response = b'2' if self.activity_page == "@ai" else b'1' if self.activity_page else b'0'
            self.activity_page = False
        elif (
            len(op) == 9
            and op[:1] == b'U'
            and self.app_id == "minicpm_go"
            and self.ready
            and self.frames
        ):
            response = b'N'
            if not (
                self.stopping
                or self.offer63
                or self.open_after
                or self.quick_settings
                or self.card63
            ):
                try:
                    from screen_operator import PhotoView

                    self.card63 = PhotoView(op[1:].hex())
                    response = b'K'
                except (OSError, ValueError, ImportError, RuntimeError, AttributeError):
                    pass
        elif op == b'F' and self.app_id == "minicpm_go" and self.frames:
            import agent_bridge

            agent_bridge.decline(self)
            self.card63 = None
        elif op == b'P' and self.app_id == "minicpm_go" and self.frames:
            if not self.stopping:
                if self.offer63:
                    import agent_bridge

                    if not agent_bridge.accept(self):
                        self.sock.sendall(b'K')
                        return True
                # Leave the single UI caller waiting on its private socket.
                # Do not send the ACK until resume is explicitly requested.
                self.parked = True
                return False
        elif op.startswith(b'Q') and self.app_id == "minicpm_go" and self.ready and self.frames:
            response = b'N'
            if not self.stopping and not self.open_after and not self.quick_settings:
                try:
                    sdk = str(SDK_ROOT / "sdk")
                    if sdk not in sys.path:
                        sys.path.insert(0, sdk)
                    from sdk_flow import Flow

                    tag, actions = op[1:].decode("ascii").split("|", 1)
                    flow = Flow(actions.split(","), tag)
                    if all(verified_port(n) and sdk_ready(n) for n in flow.apps):
                        self.flow = flow
                        self.open_after = "@sequence"
                        response = b'K'
                except (ValueError, OSError, ImportError):
                    pass
        elif (
            self.app_id == "camera"
            and self.ready
            and self.frames
            and (op == b'Q?' or op.startswith(b'F'))
        ):
            response = b'N'
            if self.flow and not self.stopping and not self.back_pending:
                response = self.flow.camera(b'Q' if op == b'Q?' else op)
        elif op.startswith(b'O') and self.app_id == "minicpm_go" and self.ready and self.frames:
            name = op[1:].decode("ascii", "replace")
            if (
                not self.stopping
                and not self.open_after
                and name in SDK_PAGES
                and sdk_ready(name)
                and (verified_port(name) if name in ("settings", "photos") else verified(name))
            ):
                self.open_after = name
            else:
                response = b'N'
        elif op == b'G' and self.app_id == "camera" and self.ready and self.frames:
            if not self.stopping:
                self.open_gallery = True
        elif op == b'E':
            self.finished = True
            return False
        elif op.startswith(b'!'):
            raise RuntimeError("Client failed " + op[1:].decode("ascii", "replace"))
        else:
            raise ValueError("Unknown command")
        if op in (b'T', b'Z') and self.back_pending:
            self.back_pending = False
            response = b'<'
        if op in (b'T', b'Z') and getattr(self, "agent_watch63", False):
            # The desktop can consume a touch for the shade before the child
            # sees it. Revoke control in that child before it can fire a tool.
            if not touch.flow.active:
                response = b'~' + response
                self.agent_watch63 = False
        self.sock.sendall(b'X' if self.stopping else response)
        return True

    def retire_camera(self, alive):
        """Transfer a stopping capture client's socket, mapping and child to one owner."""
        if not capture_client(self.app_id) or not self.stopping or self.detached or self.parked:
            raise RuntimeError("Camera is not stopping")
        # Only the SDK runtime advertises the V handshake. A restored vendor
        # script might have the same app id and different teardown semantics.
        if self.app_id != "camera" and not self.back_supported:
            return None
        import threading

        worker = threading.Thread(
            target=self._finish_camera, args=(alive,), name="camera-release", daemon=False
        )
        self.detached = True
        try:
            worker.start()
        except (RuntimeError, OSError):
            # No worker available. Keep dispatching the normal exit protocol.
            self.detached = False
            return None
        return worker

    def _finish_camera(self, alive):
        # No Gate, renderer, host closure or stale frame is held by the worker.
        # The existing 50 s camera grace covers the adapter's 45 s mux limit.
        try:
            while alive and not self.finished:
                alive = self.step(None, None, 1.0)
        except (OSError, ValueError, RuntimeError):
            # Peer failure must still release the mapping and reap its process.
            pass
        finally:
            self.close()

    def close(self):
        if self.sock is not None:
            self.sock.close()
            self.sock = None
        if self.buffer is not None:
            self.buffer.close()
            self.buffer = None
        if self.proc is not None:
            if (
                self.app_id not in RESOURCE_CLIENTS
                and self.proc.poll() is None
                and (self.finished or self.parked or not self.app_id)
            ):
                import threading

                threading.Thread(target=reap, args=(self.proc,), daemon=True).start()
            else:
                reap(self.proc)
            self.proc = None

    def __exit__(self, exc, *unused):
        if not self.detached and (exc or not self.parked):
            self.close()


def reap(proc):
    try:
        proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=1.5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2)


class Standby:
    """A parked chat replaces the unused interpreter. Never share its state."""

    def __init__(self):
        self.spare = None
        self.paused = None
        self.expires = 0
        self.hot = False
        self.reason = ""
        self.after = time.monotonic() + 0.45

    def park(self, client):
        if not client.parked or client.app_id != "minicpm_go":
            raise ValueError("Only cooperative chat sessions may pause")
        self.close()
        self.paused = client
        self.expires = time.monotonic() + 300
        self.after = 0

    def release_paused(self):
        if self.paused:
            self.paused.close()
            self.paused = None

    def chat_transition(self):
        # Keep a small parked Rust chat through a short camera handoff.
        # Resume normal reclamation after 40 s, or sooner under pressure.
        return (
            getattr(self.paused, "handoff63", False) is True
            and time.monotonic() < self.expires - 260
        )

    @staticmethod
    def memory():
        with open("/proc/meminfo") as fp:
            for line in fp:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) // 1024
        return 0

    def maintain(self, enabled=True):
        now = time.monotonic()
        if now < self.after:
            return
        self.after = now + 4
        try:
            memory = self.memory()
            temp = pacing.temperature()
            self.hot = temp is not None and temp >= (65 if self.hot else 72)
            self.reason = (
                "高温暂缓"
                if self.hot
                else ("低内存暂缓" if memory < (124 if self.spare else 193) else "")
            )
            if self.paused:
                if (
                    now >= self.expires
                    or memory < (72 if self.chat_transition() else 124)
                    or self.paused.proc.poll() is not None
                ):
                    self.release_paused()
                    self.after = now + 5
            elif self.spare:
                if self.spare.proc.poll() is not None or self.reason:
                    self.close()
                    self.after = now + 30
            elif enabled and not self.reason:
                self.spare = Session(None).__enter__()
        except (OSError, RuntimeError, ValueError):
            self.close()
            self.after = now + 30

    def take(self, name, *, managed=False):
        self.after = time.monotonic() + 0.6
        if self.paused and name == "minicpm_go":
            saved, self.paused = self.paused, None
            if time.monotonic() < self.expires:
                try:
                    return saved.resume()
                except (OSError, ValueError):
                    pass
            saved.close()
        if self.paused:
            keep = self.chat_transition() and name in SDK_PAGES
            if (name not in ALLOWED and not keep) or self.memory() < (72 if keep else 193):
                self.release_paused()
        if not managed and name in STUDIO_PAGES:
            # Keep an existing warm client off the opening path. Defer its
            # teardown until after the first frame to avoid launch contention.
            return Session(name, native=True)
        if self.spare and warmable(name):
            spare, self.spare = self.spare, None
            try:
                return spare.wake(name)
            except (OSError, ValueError):
                spare.close()
        if self.spare:
            self.spare.close()
            self.spare = None
        return Session(name)

    def close(self):
        self.release_paused()
        if self.spare:
            self.spare.close()
            self.spare = None
