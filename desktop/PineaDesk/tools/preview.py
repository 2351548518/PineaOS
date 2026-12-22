"""Offline sample gallery for PineaDesk. No display, camera or touch hardware needed."""

from datetime import datetime
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
from desktop_ui import Desktop


def samples():
    sibling = ROOT.parents[1] / "agent" / "MiniCPM_Go" / "app" / "icon.png"
    entries = [
        ("minicpm_go", "MiniCPM Go"),
        ("benchmark", "跑分"),
        ("camera", "相机"),
        ("photos", "相册"),
        ("detector", "目标检测"),
        ("scan_qrcode", "扫码"),
        ("map_ocr_cam2", "文字识别"),
        ("settings", "设置"),
        ("imu_ahrs", "姿态解算"),
        ("face_tracking", "人脸追踪"),
        ("map_omni_cam2", "语音助手"),
        ("music", "音乐播放器"),
        ("map_vision_cam2", "视觉理解"),
        ("wifi", "网络设置"),
        ("terminal", "终端"),
        ("file_manager", "文件管理"),
        ("catalog", "应用中心"),
        ("timer", "时钟"),
    ]
    return [
        {
            "id": app_id,
            "name": name,
            "managed": i < 2,
            "icon": str(sibling) if i == 0 else "/missing/assets/" + app_id + ".json",
        }
        for i, (app_id, name) in enumerate(entries)
    ]


def frames():
    entries = samples()
    ui = Desktop()
    ui.clock = lambda: datetime(2026, 12, 19, 15, 28)
    yield "home", ui.draw(entries)
    yield "second", ui.draw(entries, 1)
    yield "last", ui.draw(entries, 2)
    ui.tap(586, 54)
    yield "settings", ui.draw(entries)
    ui.tap(48, 44)
    ui.clock = lambda: datetime(2026, 12, 19, 21, 35)
    yield "night", ui.draw(entries)
    yield "empty", ui.draw([])
    yield "loading", ui.transition(entries[0])
    yield "exclusive", ui.transition(entries[2], "exclusive")
    yield "stock", ui.transition({"id": "@stock"}, "exclusive")
    yield "error", ui.transition(entries[1], "error", "显示设备暂时不可用，请检查运行中的程序。")
    yield "returning", ui.transition(entries[1], "returning")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "preview")
    args = parser.parse_args()
    if args.output.name == "startup":
        import desktop_ui as ui

        icon = ui._generated("pine", "PineaDesk", "pinea_desk")
        icon.save(ROOT / "app" / "icon.png")
        frame = ui.Image.new("RGB", (640, 480), ui.PAGE)
        frame.paste(ui._panorama(1), (0, 356))
        frame.paste(icon, (256, 91), icon)
        label = ui.ImageDraw.Draw(frame)
        ui._center(label, 320, 263, "PineaDesk", 32, ui.INK, 310, True)
        ui._center(label, 320, 308, "正在打开松果桌面", 19, ui.MUTED)
        frame.save(ROOT / "app" / "startup.png")
        return
    args.output.mkdir(parents=True, exist_ok=True)
    for name, pic in frames():
        path = args.output / (name + ".png")
        pic.save(path)
        print(path)


if __name__ == "__main__":
    main()
