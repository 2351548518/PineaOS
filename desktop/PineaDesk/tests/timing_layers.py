"""Thread CPU timings using generated RGB/RGBA images. No access to hardware."""

import statistics
import sys
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "native"), str(ROOT / "app")]
import native_blit as blit
import overlay
import system_bar as sb


def measure(repeats=32):
    assert hasattr(blit._lib, "pinea_compose_ui"), "New native ABI unavailable"
    pet = overlay.Overlay({"skin": 3, "size": 2, "quiet": True})
    pet.enter("benchmark")
    bar = sb.SystemBar()
    bar._label = ("ai", "AI")
    for op, channels in ((b"R", 3), (b"Q", 4)):
        data = bytes(range(256)) * (640 * 480 * channels // 256)
        for mode in ["pet", "pet+bar", "header+bar"] if channels == 3 else ["pet", "pet+bar"]:
            _, _, sprite = pet.layers(op, data)
            if mode == "header+bar":
                sprite = None
            head = data[: 640 * 122 * 3][::-1] if mode == "header+bar" else None
            status = bar if "+" in mode else None

            def previous():
                result = data
                if head:
                    result = b"".join((head, memoryview(data)[len(head) :]))
                if sprite:
                    result = sb._over(result, *sprite)
                if status:
                    result = sb._over(result, 0, sb._spans(status._label, channels, False))
                return result

            def fused():
                return sb.compose(op, data, status, header=head, pet=sprite)

            assert previous() == fused()
            samples = {f: [] for f in (previous, fused)}
            # Alternate the measurement order. Exclude artwork and font warmup.
            for i in range(repeats):
                for fn in (previous, fused) if i % 2 else (fused, previous):
                    start = time.thread_time_ns()
                    frame = fn()
                    finish = time.thread_time_ns()
                    samples[fn].append((finish - start) / 1000)
                    del frame
            med = [round(statistics.median(samples[f]), 1) for f in (previous, fused)]
            print(
                op.decode(),
                mode,
                "CPU us/frame before",
                med[0],
                "after",
                med[1],
                "pixels equal",
                previous() == fused(),
                flush=True,
            )


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] != ["--synthetic"]:
        raise SystemExit("use --synthetic")
    measure()
