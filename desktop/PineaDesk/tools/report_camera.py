"""Recheck the paired board's archived A/B measurements. Offline and read-only."""

from pathlib import Path
import hashlib
import json
import re
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "docs/system28"
ARTIFACTS = ROOT / "build/system28"
SNAP = ARTIFACTS / "before/desktop28-wis9jph6"
LAST = ARTIFACTS / "before/desktop28-r54_hbpn"


def read(name):
    return (DATA / (name + ".log")).read_text("utf-8")


def sha(path):
    if path.resolve() != path or not path.is_file() or not path.is_relative_to(ARTIFACTS):
        raise ValueError(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    index = json.loads((ARTIFACTS / "deployment-sha256.json").read_bytes())
    assert index and all(sha(ARTIFACTS / name) == value for name, value in index.items())
    info = json.loads((SNAP / "release.json").read_bytes())
    later = json.loads((LAST / "release.json").read_bytes())
    assert info["new"] == later["old"]
    assert len(info["old"]) == 28 and info["old"].keys() == info["new"].keys()
    diff = 0
    for n, h in info["old"].items():
        assert sha(SNAP / n) == h
        assert sha(LAST / n) == later["old"][n]
        if info["new"][n] != h:
            assert sha(ARTIFACTS / "preload" / n) == info["new"][n]
        if later["new"][n] != h:
            assert sha(ARTIFACTS / "current" / n) == later["new"][n]
            diff += 1
    assert diff == 7
    assert "Verified rollback 1 snapshots 28 files" in read("verify")
    assert "18125ec4f7a71df52920fe7373dd8d9779b6a9899b20465aa703a70877df6b20" in read("verify")
    assert "PASS 4 apps" in read("back") and "PASS 5 cases" in read("resume")
    assert "cancel same_camera True" in read("cancel") and "PASS preview" in read("cancel")
    assert "PASS renderer_pid" in read("camera-post")
    assert "OK" in read("unit") and "OK" in read("camunit")
    assert "after_close" in read("pet-live")
    assert "Verified rollback 2 snapshots 28 files" in read("verify-cache")
    assert "18125ec4f7a71df52920fe7373dd8d9779b6a9899b20465aa703a70877df6b20" in read(
        "verify-cache"
    )
    assert "PASS 4 apps" in read("back-cache") and "PASS 5 cases" in read("resume-cache")
    assert "cancel same_camera True" in read("cancel-cache") and "PASS preview" in read(
        "cancel-cache"
    )
    assert "PASS renderer_pid" in read("camera-cache") and "OK" in read("unit-cache")
    assert "after_close" in read("pet-cache")
    print("Verified", len(index), "files including both rollback snapshots and 7 replacements")


def med(data, pattern, rows):
    values = re.findall(pattern, data, re.M)
    assert len(values) == rows, pattern
    return [round(statistics.median(map(float, a)), 3) for a in zip(*values)]


def report():
    for phase, period in (("pre", "base"), ("post", "post"), ("cache", "cache")):
        timing = read("timing-" + phase)
        assert "PASS preview counter rounds 3" in timing
        # Exclude the first opening. The following three are immediate reopens.
        starts = timing.split("home_to_press_ms")
        assert len(starts) == 4
        repeated = "\n".join(starts[1:])
        print(phase)
        print(
            "  first warm launch after tap",
            re.search(r"^open ms_after_lift (\d+)", timing, re.M)[1],
        )
        print(
            "  immediate reopen median app, moving VIN, next VO (ms), submissions, total and renderer PSS (KiB)",
            med(
                repeated,
                r"^observed_ms app vin_moving next_vo (\d+) (\d+) (\d+) vo_frames (\d+) pss_total_kib (\d+) parts \[(\d+),",
                3,
            ),
        )
        homes = re.findall(
            r"^home ms_after_lift (\d+) frames \d+ old_alive_at_press 1", timing, re.M
        )
        assert len(homes) == 4
        print("  camera to home median ms", statistics.median(map(int, homes)))
        print(
            "  static panel median desktop %, display thread %, schedules/s",
            med(
                read("panel-" + phase),
                r"^static panel desktop_pct vo_pct schedules_per_sec flips ([\d.]+) ([\d.]+) ([\d.]+) ",
                3,
            ),
        )
        page = json.loads(re.search("^repeat (.+)$", read("page-" + period), re.M)[1])
        print("  repeated drag fps, P95 ms", page["drag_fps"], page["gap_p95_ms"])
        status = json.loads(read("status-" + period).splitlines()[0])
        assert not any(
            status[k]
            for k in ("failed_units", "kernel_fault_matches", "graphics_errors", "npu_error_delta")
        )
        assert not any(status["restarts"].values())
        steady = read("steady-" + period)
        for line in steady.splitlines():
            if line.startswith(
                ("desktop CPU", "companion CPU", "isp CPU", "desk_pss_mib", "hz n ")
            ):
                print(" ", line)


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) > 1:
        raise SystemExit("Use python -IB tools/report_camera.py")
    verify()
    report()
