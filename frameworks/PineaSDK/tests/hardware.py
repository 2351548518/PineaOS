"""On-device ARM64 local check. Suppress SDK output. No persistent frames or results."""

import os, sys, time, subprocess, json, statistics
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [
    str(BASE / "candidate/sdk"),
    str(BASE.parent / "desk/tools"),
    str(BASE.parent / "desk/app"),
]
from pinea_runtime import Application, CLIENTS, CAMERAS


def sample(name):
    assert name in CAMERAS or name in ("imu_ahrs", "benchmark", "settings", "scan_qrcode")
    stat = {"app": name}
    start = time.monotonic()
    with Application(name) as page:
        assert len(page.frame()) == 921600 and page.labels > 0
        stat["ui_ms"] = round((time.monotonic() - start) * 1000)
        draws = []
        until = start + 14
        sample_count = 6 if name in CAMERAS else 90 if name == "imu_ahrs" else 0
        while page.frames < sample_count and time.monotonic() < until:
            item = page.poll()
            if getattr(page.adapter, "error", None):
                break
            if page.dirty:
                before = time.monotonic()
                page.frame()
                if page.frames:
                    draws.append((time.monotonic() - before) * 1000)
            if name not in CAMERAS:
                time.sleep(0.008)
        stat.update(
            frames=page.frames,
            media=page.media_count,
            errors=page.errors,
            driver=getattr(page.adapter, "error", None),
        )
        if draws:
            stat.update(draw_ms=round(statistics.median(draws), 2), draws=len(draws))
        if name in CAMERAS and page.frames:
            page.event(1, 512, 36)
            before = page.frames
            page.poll()
            assert before == page.frames
            page.event(1, 512, 36)
            for _ in range(5):
                page.poll()
                if page.frames > before:
                    break
            assert page.frames > before
            if name == "self_learn_tracker":
                page.touch(250, 195, True)
                page.touch(365, 280, True)
                page.touch(365, 280, False)
                assert page.adapter.active
                for _ in range(4):
                    item = page.poll()
                    assert item and item[0] == "frame" and len(item[1].split()) == 5
                    page.frame()
                page.event(1, 520, 443)
                assert not page.adapter.active
                stat["tracked_frames"] = 4
        page.event(4)
        stat["ok"] = (
            page.frames >= sample_count
            and not page.errors
            and (name not in CAMERAS or page.media_count >= sample_count)
            and page.result == "home"
        )
    return stat


def main(names):
    from verify_buddy import maintenance, idle

    with maintenance():
        token = idle()
        result = True
        for name in names:
            assert idle() == token
            with os.fdopen(os.dup(1), "wb") as dest:
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", __file__, "--child", name, str(dest.fileno())],
                    pass_fds=(dest.fileno(),),
                    timeout=28,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                if proc.returncode:
                    print(name, "failed", proc.returncode, flush=True)
                result &= proc.returncode == 0
        if not result:
            raise SystemExit(1)


if __name__ == "__main__":
    if sys.argv[1] == "--child":
        try:
            result = sample(sys.argv[2])
        except Exception as e:
            import traceback

            result = {
                "ok": False,
                "app": sys.argv[2],
                "error": type(e).__name__,
                "locations": [
                    (Path(t.filename).name, t.lineno) for t in traceback.extract_tb(e.__traceback__)
                ],
            }
        os.write(int(sys.argv[3]), (json.dumps(result) + "\n").encode())
        sys.exit(int(not result["ok"]))
    elif sys.argv[1] == "--idle-local":
        main(sys.argv[2:])
