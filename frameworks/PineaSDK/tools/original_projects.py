"""Generate independent original-app references from one immutable, pinned snapshot.

The application list comes from the manifest, never from untrusted CLI paths.
Only public metadata and the declared icon are copied by --generate. A private
single-app tar is produced only by an explicit --export-original.
"""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tarfile
import tempfile

PROJECTS = Path(__file__).resolve().parents[3] / "apps"
BACKUP = (
    Path(os.environ.get("PINEA_BACKUP_ROOT") or PROJECTS.parents[1] / "_backups").resolve()
    / "pre-rust-016"
)
ARCHIVE = "pineacam-apps-1.1.12.tar.gz"
MANIFEST_SHA = "fd09992f8ac02fbd8dd52bff0a955c6c59524a7f6e1204176060844e97401193"
PREFIX = "maixapp/apps/"
EXCLUDE = {"pinea_desk", "minicpm_go"}
LABELS = {
    "settings": "系统设置",
    "photos": "相册",
    "imu_ahrs": "姿态解算",
    "benchmark": "跑分",
    "mono_depth_estimation": "单目深度",
    "human_pose": "人体姿态",
    "human_pose_classifier": "姿态分类",
    "yolo11_seg": "实例分割",
    "yolo_obb": "旋转目标检测",
    "ocr": "文字识别",
    "hand_landmarks": "手部关键点",
    "app_store": "应用商店",
    "camera": "相机",
    "classifier": "图像分类",
    "desktop_monitor": "桌面监视器",
    "detector": "目标检测",
    "face_emotion": "表情识别",
    "face_landmarks": "人脸关键点",
    "face_recognizer": "人脸识别",
    "face_tracking": "人脸跟踪",
    "find_blobs": "色块检测",
    "gesture_classifier": "手势分类",
    "http_file_browser": "HTTP 文件浏览器",
    "image_generation": "图像生成",
    "line_tracking": "巡线",
    "local_chat": "本地对话",
    "local_vlm": "本地视觉语言模型",
    "maixhub": "MaixHub 客户端",
    "map_ocr_cam2": "MiniCPM 文档识别",
    "map_omni_cam2": "MiniCPM-O Harness",
    "map_vision_cam2": "MiniCPM 视觉理解",
    "map_voxcpm_cam2": "VoxCPM 语音合成",
    "modelbest_update": "ModelBest 更新",
    "mouse": "鼠标模拟器",
    "picoclaw": "PicoClaw",
    "rtmp_live": "RTMP 直播",
    "rtsp_stream": "RTSP 推流",
    "scan_qrcode": "二维码扫描",
    "self_learn_classifier": "自学习分类",
    "self_learn_tracker": "自学习跟踪",
    "speech": "语音识别",
    "thermal160_camera": "160 热成像",
    "thermal256_camera": "256 热成像",
    "thermal256_night_vision": "256 热成像夜视",
    "thermal_camera": "热成像",
    "tof_camera": "ToF 测距",
    "tracker_counter": "跟踪计数",
    "usb_hand_ctrl": "USB 手势控制",
    "usb_pose_mario": "USB 姿态控制",
    "webrtc_stream": "WebRTC 推流",
    "yoloworld": "YOLO-World 检测",
}


def digest(stream):
    value = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        value.update(block)
    return value.hexdigest()


def valid_name(name):
    return (
        name.isprintable()
        and "\\" not in name
        and ":" not in name
        and not any(s in ("", ".", "..") for s in name.split("/"))
    )


def snapshot():
    raw = (BACKUP / "manifest.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA:
        raise ValueError("备份清单与已核验版本不一致")
    manifest = json.loads(raw)
    ids = {
        k[len(PREFIX) :]
        for k, v in manifest["files"].items()
        if k.startswith(PREFIX) and k.count("/") == 2 and v == "dir"
    }
    if ids - EXCLUDE != set(LABELS) or not EXCLUDE <= ids:
        raise ValueError("应用目录清单与当前版本不一致")
    return manifest


def public_info(app, raw):
    # Read a strict subset. Never copy YAML templates, credentials or config.
    text = raw.decode("utf-8-sig")
    data = {}
    for field, pattern in (
        ("id", r"[a-z0-9_]+"),
        ("name", r"[A-Za-z0-9 ._-]{1,64}"),
        ("version", r"\d+\.\d+\.\d+"),
        ("icon", r"[A-Za-z0-9_./-]{1,128}\.(?:png|json)"),
    ):
        found = re.search(r"(?m)^" + field + r":[ \t]*(" + pattern + r")[ \t]*\r?$", text)
        if found:
            data[field] = found.group(1).strip()
    if data.get("id") != app or not {"version", "name"} <= data.keys():
        raise ValueError("应用基本信息校验失败")
    if "icon" in data and not valid_name(data["icon"]):
        raise ValueError("图标路径异常")
    return data


def tar_write(target, entry, stream):
    # Discard source path extensions, names and xattrs. Preserve mode and mtime.
    clone = tarfile.TarInfo(entry.name)
    clone.type = tarfile.DIRTYPE if entry.isdir() else tarfile.REGTYPE
    clone.mode = entry.mode & 0o777
    clone.mtime = int(entry.mtime)
    clone.size = 0 if entry.isdir() else entry.size
    target.addfile(clone, stream)


def verify(manifest, ids, target=None):
    """Hash the archive and every selected file. Never unpack onto the host."""
    if not ids or not set(ids) <= LABELS.keys() or (target and len(ids) != 1):
        raise ValueError("应用范围无效")
    expected = {}
    for key, value in manifest["files"].items():
        if key.startswith(PREFIX) and key.split("/")[2] in ids:
            expected[key] = value
    if any(
        expected.get(PREFIX + app) != "dir" or PREFIX + app + "/app.yaml" not in expected
        for app in ids
    ):
        raise ValueError("应用目录或元数据缺失")
    summary = {a: dict(files=0, size=0) for a in ids}
    with (BACKUP / ARCHIVE).open("rb") as fp:
        if os.fstat(fp.fileno()).st_size != manifest["length"] or digest(fp) != manifest["sha256"]:
            raise ValueError("整包长度或 SHA-256 校验失败")
        fp.seek(0)
        with tarfile.open(fileobj=fp, mode="r|gz") as ar:
            for entry in ar:
                name = entry.name
                if not name.startswith(PREFIX) or name.split("/")[2] not in ids:
                    continue
                app = name.split("/")[2]
                want = expected.pop(name, None)
                if want is None or not valid_name(name):
                    raise ValueError("重复或越界的归档条目")
                if entry.isdir():
                    if want != "dir":
                        raise ValueError("目录校验失败")
                    if target is not None:
                        tar_write(target, entry, None)
                    continue
                if not entry.isfile() or entry.issparse():
                    raise ValueError("不支持链接或特殊文件")
                info = summary[app]
                info["files"] += 1
                info["size"] += entry.size
                with ar.extractfile(entry) as src:
                    if target is not None:
                        # Stream large files directly to the restricted output.
                        checked = HashReader(src)
                        tar_write(target, entry, checked)
                        actual = checked.sha.hexdigest()
                    elif name == PREFIX + app + "/app.yaml" and entry.size <= 65536:
                        raw = src.read()
                        actual = hashlib.sha256(raw).hexdigest()
                        info.update(public_info(app, raw))
                    else:
                        actual = digest(src)
                if actual != want:
                    raise ValueError("应用文件摘要校验失败")
    if expected or any(not info["files"] for info in summary.values()):
        raise ValueError("应用文件不完整")
    return summary


class HashReader:
    def __init__(self, stream):
        self.stream = stream
        self.sha = hashlib.sha256()

    def read(self, size):
        block = self.stream.read(size)
        self.sha.update(block)
        return block


def icons(manifest, summary):
    """Return only declared application icons, independently hash-checked."""
    wanted = {
        PREFIX + app + "/" + info["icon"]: app for app, info in summary.items() if "icon" in info
    }
    result = {}
    with tarfile.open(BACKUP / ARCHIVE, "r|gz") as ar:
        for entry in ar:
            if entry.name not in wanted:
                continue
            app = wanted.pop(entry.name)
            if not entry.isfile() or not 0 < entry.size <= 512 * 1024:
                raise ValueError("图标格式或大小异常")
            with ar.extractfile(entry) as src:
                blob = src.read()
            if hashlib.sha256(blob).hexdigest() != manifest["files"][entry.name]:
                raise ValueError("图标摘要校验失败")
            if entry.name.endswith(".json"):
                if not {"v", "w", "h", "layers"} <= json.loads(blob).keys():
                    raise ValueError("无效的 Lottie 图标")
            elif not blob.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("无效的 PNG 图标")
            result[app] = blob
    if wanted:
        raise ValueError("缺少图标资源")
    return result


def project_files(app, info, icon):
    label = LABELS[app]
    if info.get("id") != app:
        raise ValueError("缺少应用元数据")
    yaml = {k: info[k] for k in ("id", "name", "version")}
    files = {}
    if icon is not None:
        yaml["icon"] = "icon" + Path(info["icon"]).suffix
        files["reference/" + yaml["icon"]] = icon
    files["reference/app.yaml"] = "".join(
        f"{k}: {json.dumps(v)}\n" for k, v in yaml.items()
    ).encode()
    files["project.toml"] = f'''[project]
id = "{app}"
label = "{label}"
name = "{info['name']}"
version = "{info['version']}"
status = "original-reference"

[backup]
snapshot = "pre-rust-016"
directory = "{PREFIX}{app}"
manifest_sha256 = "{MANIFEST_SHA}"
files = {info['files']}
bytes = {info['size']}
'''.encode()
    files["build.py"] = f'''"""Verify or privately export {app} from the local backup."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    project = Path(__file__).resolve().parent
    sys.path.insert(0, str(project.parents[1] / "frameworks" / "PineaSDK" / "tools"))
    from original_projects import main
    main("{app}", project)
'''.encode()
    icon_text = "和原始图标" if icon is not None else "，原程序未声明图标"
    files["README.md"] = f'''# {label}

原版应用 \x60{app}\x60，版本 {info['version']}，尚未迁移到 Rust。
原始备份中有 {info['files']} 个文件，共 {info['size']:,} 字节。
\x60reference/\x60 仅含筛选后的基本信息{icon_text}。

## 校验本应用

在本目录运行 \x60python build.py --verify\x60。脚本校验电脑上 \x60_backups/pre-rust-016\x60 中的清单、整包摘要和 \x60{PREFIX}{app}/\x60 下的每个文件。无需连接开发板。

## 导出原版

运行 \x60python build.py --export-original\x60，在电脑的 \x60_backups/\x60 下新建仅当前用户可读取的目录，生成独立的 \x60{app}.tar\x60。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
'''.encode()
    return files


def generate(manifest, summary):
    new_apps = {a: info for a, info in summary.items() if not os.path.lexists(PROJECTS / a)}
    if not new_apps:
        return 0
    artwork = icons(manifest, new_apps)
    for app in sorted(new_apps):
        files = project_files(app, new_apps[app], artwork.get(app))
        root = PROJECTS / app
        root.mkdir(exist_ok=False)
        (root / "reference").mkdir()
        for name, data in files.items():
            with (root / name).open("xb") as fp:
                fp.write(data)
    return len(new_apps)


def private_directory(root):
    """Create a fresh directory. Never write archive data before locking it down."""
    path = Path(tempfile.mkdtemp(prefix="original-", dir=root))
    try:
        if os.name == "nt":
            system = Path(os.environ["SystemRoot"]) / "System32"
            out = subprocess.check_output([system / "whoami.exe", "/user", "/fo", "csv", "/nh"])
            sid = next(csv.reader([out.decode(errors="replace").strip()]))[-1]
            if not re.fullmatch(r"S-\d+(?:-\d+)+", sid):
                raise ValueError("无法核验本机用户")
            subprocess.run(
                [
                    system / "icacls.exe",
                    path,
                    "/inheritance:r",
                    "/grant:r",
                    "*" + sid + ":(OI)(CI)F",
                ],
                check=True,
                capture_output=True,
            )
        else:
            path.chmod(0o700)
        return path
    except Exception:
        path.rmdir()
        raise


def export(manifest, app):
    if app not in LABELS:
        raise ValueError("应用范围无效")
    root = private_directory(BACKUP.parent)
    output = root / (app + ".tar")
    try:
        with os.fdopen(
            os.open(
                output, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600
            ),
            "wb",
        ) as fp:
            with tarfile.open(fileobj=fp, mode="w|") as target:
                verify(manifest, {app}, target)
        return output
    except Exception:
        output.unlink(missing_ok=True)
        root.rmdir()
        raise


def main(app=None, project=None):
    parser = argparse.ArgumentParser(description="校验、整理本机原版应用备份")
    actions = parser.add_mutually_exclusive_group(required=True)
    actions.add_argument("--verify", action="store_true", help="逐文件校验备份")
    if app is None:
        actions.add_argument("--generate", action="store_true", help="仅创建尚不存在的项目")
    else:
        actions.add_argument(
            "--export-original", action="store_true", help="导出本应用的私有 tar 归档"
        )
    args = parser.parse_args()
    try:
        if not (BACKUP / "manifest.json").is_file():
            parser.error("请将 PINEA_BACKUP_ROOT 指向原始 _backups 目录")
        manifest = snapshot()
        if app is not None and (app not in LABELS or project != PROJECTS / app):
            raise ValueError("项目路径与应用 ID 不一致")
        if app and args.export_original:
            print(export(manifest, app))
            return
        summary = verify(manifest, {app} if app else set(LABELS))
        print(
            "verified",
            app or str(len(summary)) + " apps",
            sum(row["files"] for row in summary.values()),
            "files",
        )
        if not app and args.generate:
            print("created", generate(manifest, summary), "new projects")
    except (OSError, ValueError, tarfile.TarError, subprocess.SubprocessError) as exc:
        parser.error(str(exc) if isinstance(exc, ValueError) else "本机备份校验或写入失败")


if __name__ == "__main__":
    main()
