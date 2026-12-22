"""Compare generated strings on the target. No framebuffer or device access.

python3 -IB font_compare.py ./font_probe [path/to/legacy/sdk]
"""

import argparse
from pathlib import Path
import statistics
import struct
import subprocess
import sys
import time


def cases():
    for size in (12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 26, 28, 32, 40):
        for s in (
            "蓝牙",
            "状态正常",
            "AB中文123",
            "系统设置",
            "USB 网卡 1",
            "Wi-Fi 地址",
            "手机和电脑",
            "摄像头 AI ISP",
            "v1.2.3 • SDK",
            "中文 9 键  T9",
            "℃°（示例）",
            "−10",
            "—",
            "……",
            " ",
            "  前后空格 ",
            "12:34:56",
            "99%",
            "192.0.2.1",
            "-64 dBm",
            "+17 ℃",
            "0.05 ms",
            "100/200",
            "0°",
            "“示例” · 本地",
            "a_x.gif",
            "AVmWfljy",
            "示例→⚙",
            "会话_2025-12-24.json",
        ):
            yield ("basic", s, 512, size)
    for width in (8, 20, 31, 60, 85, 110, 125, 160, 199, 254):
        for s in (
            "选择 Wi-Fi：这是一个很长的标题",
            "USB 3.0 连接速度测试",
            "应用切换仍保留…",
            "100/200",
            "9999999.999 ℃",
            "q" * 150,
        ):
            yield ("clip", s, width, 18)
    for n in range(0, 101):
        yield ("number", f"{n}%", 136, 26)
    for n in range(0, 50):
        yield ("number", f"2026-05-01  09:20:{n:02d}", 289, 20)
    # Exercise LRU pressure, then compose the same digits in different rows.
    for start in range(0x4E00, 0x4E00 + 750, 15):
        yield ("unicode", "".join(chr(n) for n in range(start, start + 15)), 500, 26)
    for n in range(0, 64):
        yield ("warm", f"显示亮度 {n}%  音量 {64 - n}%", 350, 20)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("probe", type=Path)
    p.add_argument("sdk", type=Path, nargs="?", default=Path("/opt/pineacam/apps16/sdk"))
    args = p.parse_args()
    sys.path.insert(0, str(args.sdk.resolve(strict=True)))
    import pinea_runtime as sdk
    from PIL import features

    batch = list(cases())
    data = "".join(f"{width}\t{size}\t{s}\n" for _, s, width, size in batch).encode()
    output = subprocess.check_output([str(args.probe.resolve(strict=True))], input=data, timeout=25)
    pos = 0
    sizes = errors = changed = total = 0
    warm = []
    elapsed = []
    for group, s, width, size in batch:
        w, h, ns = struct.unpack_from("<iiQ", output, pos)
        pos += 16
        assert 0 <= w <= 1280 and 0 <= h <= 256
        raw = output[pos : pos + w * h]
        pos += w * h
        start = time.perf_counter_ns()
        rw, rh, ref = sdk._label(s, width, size)
        us = (time.perf_counter_ns() - start) / 1000
        if group == "warm":
            warm.append(ns / 1000)
            elapsed.append(us)
        if (w, h) != (rw, rh):
            if sizes < 6:
                print("dimensions", group, repr(s[:28]), width, size, (rw, rh), "->", (w, h))
            sizes += 1
        elif raw != ref:
            diff = [abs(a - b) for a, b in zip(raw, ref) if a != b]
            if errors < 6:
                print("mask", group, repr(s[:28]), width, size, len(diff), max(diff))
            changed += len(diff)
            errors += 1
        total += len(ref)
    assert pos == len(output)
    print(
        "Pillow FreeType",
        features.version("freetype2"),
        "vectors",
        len(batch),
        "identical",
        len(batch) - sizes - errors,
        "shape_errors",
        sizes,
        "mask_errors",
        errors,
        "pixels_differing_same_shape",
        changed,
        "pixels_total",
        total,
    )
    print(
        "warm synthetic label median us",
        "SDK",
        round(statistics.median(elapsed), 2),
        "native",
        round(statistics.median(warm), 2),
    )
    if errors or sizes:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
