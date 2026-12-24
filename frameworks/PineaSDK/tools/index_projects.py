"""Build the local application index and validate the per-app layout."""

from collections import Counter
from pathlib import Path
import sys, tomllib

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parents[2] / "apps"
sys.path[:0] = [str(TOOLS), str(TOOLS.parent)]
from build import APPS
from entries import ELIGIBLE
from assemble import NAMES

LABELS = {
    "rust-replaced": "已替换板端旧程序入口",
    "rust-with-original": "桌面默认使用新版，原程序待验收后移除",
    "original-reference": "原版参考",
}
DETAILS = {
    "desktop_monitor": "真板读取 CPU、内存、温度与网络统计。以合成二维码和回环 HTTP 服务器实测配对以及显示电脑状态，未连接用户的电脑监控端。",
    "http_file_browser": "只读共享选定目录。真板隔离挂载临时数据，实测配对、预览、分段下载、摘要、边界校验和关闭。真实局域网传输仍为明文。",
    "app_store": "新版管理已安装应用、本机 ZIP 和 MaixHub 下载链接。用临时目录测试安装、回滚与重复安装拒绝。尚无完整商店目录或卸载功能。",
    "maixhub": "采集样本、二维码配对和导入模型。使用合成数据测试协议和文件导入，未上传实拍样本。",
    "modelbest_update": "Rust 更新界面调用固件的系统更新引擎。用模拟状态机测试检查、确认和恢复，未执行真实更新或重启。",
    "picoclaw": "本机网关的会话、语音选题和历史。协议、授权和回包在模拟网关验证，尚未连接外部智能体。",
    "face_tracking": "人脸跟踪、识别、USB 手势、姿态控制验证了真正的板载镜头、模型预览、暂停与恢复。人脸注册、USB 输出和驱动舵机仍待实测。",
    "mouse": "支持试滑、调速、左右键、锁定拖拽和滚动。仅验证模拟输出，未对电脑发送输入。",
    "thermal_camera": "三种分辨率的热成像、夜视与深度测距均已验证模拟数据渲染，真实模组尚待验证。",
    "rtsp_stream": "RTSP、RTMP、WebRTC 使用合成设备和模拟服务器验证进程通信、预览和停止，未推送真实音视频或变更网络。",
    "local_chat": "本机 1 GiB 版本采用轻量模式，测试覆盖状态、计算、程序绘图、风格处理、目标检测与 OCR。需要 4 GiB 的模型未在本机运行。语音、绘图和视觉理解的限制见各自说明。",
    "map_vision_cam2": "四个 MAP 界面按需使用 MiniCPM Go 的个人账号传输模块，不调用原扫码登录。已验证模式切换、确认和本地生成图片的识别，未向外发送真实数据。",
    "camera": "双通道预览与拍摄，板上验收 JPEG、缩略图、RAW、H.264 + AAC 和延时视频。现场测试使用私有目录，未留存影像。",
    "settings": "15 个入口均做真机只读测试。支持受限 Wi-Fi 接入和保存、USB 启动配置、时区、音量、自启和电源等操作。未改真实网络与系统配置，未实现独立安装 MaixPy 和运行库。",
    "benchmark": "五种独立负载。CPU、CV、NPU 和短时稳态测试使用合成数据，显示提交测试用桌面实测六种尺寸。新旧分数不可直接比较。",
    "photos": "实测隔离相机写入、缩略图、照片预览与返回。合成音视频在空设备和低音量扬声器通过，未读取或删除用户照片。",
    "classifier": "MobileNetV2 真机预览和分类。目标检测使用独立 detector 应用和 YOLOv5s。",
    "line_tracking": "巡线和色块应用支持 320 × 240 取色、二值、阈值保存和可选串口。真机使用合成图验证报文，未连接外部接收设备。",
    "yoloworld": "本地人体检测实测。自定义词需要另行启动录音并确认保存，真实录音和特征写入未测。",
    "imu_ahrs": "实测读取、换轴、暂停、校准流程及退出。1147 个样本中有 704 个静止样本。校准写入和读回在内存完成，未改真实设备偏差。",
    "scan_qrcode": "真机三次开关镜头，用合成二维码、EAN-13 和 TAG36H11 验证解码。模拟串口验证单次和限时连续去重上报，未解析现实画面或向真实串口发送数据。",
}


def index():
    from original_projects import LABELS as ORIGINALS

    ids = {p.parent.name for p in ROOT.glob("*/project.toml")}
    assert ids == set(ORIGINALS), "App manifests differ from the supported firmware"
    rows = {}
    for name in sorted(ids):
        p = ROOT / name
        row = tomllib.loads((p / "project.toml").read_text("utf8"))["project"]
        assert row["id"] == name and row["status"] in LABELS
        for rel in ("README.md", "build.py"):
            assert (p / rel).is_file(), name
        if row["status"].startswith("rust"):
            for rel in ("Cargo.toml", "src/lib.rs"):
                assert (p / rel).is_file(), (p, rel)
            if row["status"] == "rust-replaced":
                assert (p / "app/main.py").is_file()
        else:
            assert (p / "reference/app.yaml").is_file()
        rows[name] = row
    assert {k for k, v in rows.items() if v["status"].startswith("rust")} == set(APPS) == set(NAMES)
    assert {k for k, v in rows.items() if v["status"] == "rust-replaced"} == set(ELIGIBLE)
    stats = Counter(row["status"] for row in rows.values())
    lines = [
        "# 松果 CAM 应用目录",
        "",
        "这里包含 51 个 Rust 应用。每个目录名对应板端应用 ID。第 52 个应用 [MiniCPM Go](../agent/MiniCPM_Go/README.md) 独立构建。下文记录迁移前固件 1.1.12 的验收结果，不代表新版本已部署。",
        "",
        "[PineaDesk](../desktop/PineaDesk/README.md) 管理桌面、触控和应用切换。[PineaSDK](../frameworks/PineaSDK/README.md) 提供画布、事件、硬件接口和板端构建说明。[历史测试](../frameworks/PineaSDK/docs/app_migration.md) 记录了当时的应用加载耗时。",
        "",
        "## 构建与测试",
        "",
        "在仓库根运行以下命令。Cargo 使用工作区锁文件，不需要第三方 crate。最后一条只在已配置 Windows 交叉编译工具链和配套链接文件时运行。",
        "",
        "~~~powershell",
        "cargo check --locked --offline --workspace --all-targets --target aarch64-unknown-linux-gnu",
        "cargo check --locked --offline -p pinea-human-pose --target aarch64-unknown-linux-gnu",
        "python -IB -X utf8 frameworks/PineaSDK/tools/check_apps.py",
        "python -IB apps/human_pose/build.py --test --bundle",
        "~~~",
        "",
        "单应用构建生成 `apps/human_pose/build/` 下的 `libapp.so`、`tests` 和 `human_pose.zip`。安装包供 ABI 16 宿主使用，不会自动安装到板端。部分应用复用同级目录的 Rust 模块，单独构建时请保留仓库目录结构。",
        "",
        "私有构建的[手势分类](gesture_classifier/README.md)可使用自己的备份生成模型。公开安装包直接使用设备上的原厂数据。原厂程序、图标及备份目录不随仓库分发。如需校验或导出原程序，将 `PINEA_BACKUP_ROOT` 指向包含 `pre-rust-016` 子目录的本地备份根目录。",
        "",
        "新增或修改应用元数据后，在仓库根运行 `python -IB -X utf8 frameworks/PineaSDK/tools/index_projects.py --write` 更新此索引。",
        "",
        "## 分项验收",
        "",
    ]
    for name, msg in DETAILS.items():
        lines.append("- [" + rows[name]["label"] + "](" + name + "/README.md)  " + msg)
    lines += [
        "",
        "视觉应用验收覆盖真板取帧、暂停、恢复、托管加载和退出。自学习分类另用合成图和隔离临时目录验证训练、推理、清空和撤回。自学习跟踪测试实际框选，跟踪计数测试合成轨迹跨线。视觉识别不保存画面或结果，未评估识别准确率。相机应用验收曾短暂在板端私有内存目录保存媒体，测试结束已清理。软件版本和硬件变化后须重新验收。",
        "",
    ]
    for stage, label in LABELS.items():
        if not stats[stage]:
            continue
        lines += ["## " + label + " · " + str(stats[stage]), ""]
        if stage == "original-reference":
            lines += [
                "这些项目可运行 `python build.py --verify` 校验本应用的备份，或使用 `--export-original` 私下导出原程序。原版仍在板上，目录内仅含公开元数据、可用的图标和校验工具。",
                "",
            ]
        lines += ["| 应用 | 项目目录 |", "|---|---|"]
        for k, r in rows.items():
            if r["status"] == stage:
                lines.append("| " + r["label"] + " | [" + k + "](" + k + "/README.md) |")
        lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    doc = index()
    if sys.argv[1:] == ["--write"]:
        (ROOT / "README.md").write_text(doc, encoding="utf8", newline="\n")
    elif (ROOT / "README.md").read_text("utf8") != doc:
        raise SystemExit("Project index is stale")
    print("Verified", len(APPS), "Rust app manifests,", len(ELIGIBLE), "replaced entries")
