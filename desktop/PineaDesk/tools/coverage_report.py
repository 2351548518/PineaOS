"""Turn a saved application inventory into a human-readable device matrix."""

from pathlib import Path
import json, sys

NOTES = {
    "minicpm_go": "实测聊天首页、退出、长按挂起、跨应用恢复。",
    "benchmark": "实测菜单和返回。正式跑分请独占。",
    "imu_ahrs": "实测姿态显示和退出。未校准，未保存读数。",
    "settings": "亮度调节及硬件配置请选独占。托管已验证打开和返回。",
    "camera": "已测预览和返回。拍照、录像请独占。",
    "app_store": "首页与返回已测。安装与更新请独占。",
    "photos": "仅验证空白相册及返回，视频播放请独占。",
    "classifier": "已测相机连续出帧与返回。未核验分类准确率。",
    "detector": "已测相机连续出帧与返回。未核验检测结果。",
    "line_tracking": "已测叠加显示和返回，未接入外部控制。",
    "find_blobs": "已测叠加和左上角返回。未改阈值。",
    "thermal_camera": "仅验证静态页面，未确认热成像采集。",
    "tof_camera": "仅验证静态页面，未确认测距。",
    "desktop_monitor": "连接电脑监测服务，需实测局域网与配置读写。",
    "http_file_browser": "启动 HTTP 服务，需核验网络可见范围和退出。",
    "rtsp_stream": "会启用摄像头、麦克风和网络流，未开启。",
    "rtmp_live": "可能推流，未开启。",
    "mouse": "可能通过 USB 操作电脑，未开启。",
    "scan_qrcode": "使用独立串口通信协议，与桌面监听器可能冲突。",
    "webrtc_stream": "摄像及网络服务有单独生命周期。",
    "thermal160_camera": "包含垂直翻转和镜像，当前入口权限不符合托管要求。",
    "thermal256_camera": "热成像外设、相机及文件保存待实测。",
    "thermal256_night_vision": "热成像和夜视外设待实测。",
    "picoclaw": "程序操作背光，使用独立控制逻辑。",
    "usb_hand_ctrl": "USB 输入和图像传输设置，保持原启动流程。",
    "usb_pose_mario": "USB 输入和图像传输设置，保持原启动流程。",
    "yoloworld": "可能使用摄像头和麦克风，模型加载与资源释放待验证。",
}


def note(row):
    name = row["id"]
    if name in NOTES:
        return NOTES[name]
    if row["entry"] == "native":
        return "原生程序，未实现桌面共享显示协议。"
    if name in ("local_vlm", "local_chat", "image_generation", "speech"):
        return "该版本检查 4 GiB 物理内存，本板 1 GiB。"
    if "no-show" in row["risks"]:
        return "入口转交其他程序或模块，未发现直接显示调用。"
    if row["route"] == "trial":
        return "入口版本和接口已检查，相机及模型运行待实测。"
    return "保留原启动流程。"


def report(rows):
    result = [
        "# 板上应用兼容清单",
        "",
        "松果桌面 0.8.0，固件 1.1.12。清单依据本机注册表、入口源码及[原生托管测试](surface-0.8.0.json)生成。静态检查不能覆盖动态导入、辅助模块与完整业务功能。试用入口需要单次确认。",
        "",
        "| 应用 ID | 入口 | 桌面策略 | 测试或限制 |",
        "| --- | --- | --- | --- |",
    ]
    for r in sorted(rows, key=lambda x: ({"managed": 0, "trial": 1}.get(x["route"], 2), x["id"])):
        mode = {
            "managed": "托管",
            "trial": "可选托管",
            "exclusive": "独占",
            "unverified": "独占（待复核）",
        }[r["route"]]
        kind = "Python" if r["entry"] == "python" else "原生"
        result.append(f'| `{r["id"]}` | {kind} | {mode} | {note(r)} |')
    return "\n".join(result) + "\n"


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / "docs"
    rows = json.loads((root / "inventory.json").read_text("utf8"))
    (root / "COMPATIBILITY.md").write_text(report(rows), "utf8")
