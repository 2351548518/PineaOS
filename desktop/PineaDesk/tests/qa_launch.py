"""Idle-only PineaDesk keyboard -> MiniCPM Go -> camera preview -> Home check."""

import sys, time, os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
go = Path("/maixapp/apps/minicpm_go")
desktop = Path("/maixapp/apps/pinea_desk")
paired = sys.platform == "linux" and desktop.exists()
if not paired:
    go = ROOT.parents[1] / "agent/MiniCPM_Go/app"
    if not go.is_dir():
        go = ROOT.parent / "MiniCPM_Go/app"  # flat board fixture
    if not (go / "panel.py").is_file():
        raise SystemExit(
            "QA44 needs the historical Python panel. Use the native MiniCPM Go UI tests for this checkout."
        )
sys.path[:0] = [str(go), str(desktop), str(ROOT / "tests"), str(ROOT / "tools")]
from panel import Panel
import harness
from chat_ui import syllables


def compose():
    rows = ("qwertyuiop", "asdfghjkl", "zxcvbnm")
    points = []
    # Check every hit against an isolated local keyboard before sending events.
    panel = Panel(lambda *a, **kw: (_ for _ in ()).throw(RuntimeError("Unexpected request")))
    panel.handle("compose")
    for key, letter in (("da", "打"), ("kai", "开"), ("xiang", "相"), ("ji", "机")):
        for c in key:
            row = next(i for i, text in enumerate(rows) if c in text)
            points.append((36 + 31 * row + 63 * rows[row].index(c), 208 + row * 71))
            panel.render()
            panel.tap(*points[-1])
        i = syllables()[key].index(letter)
        assert i < 8
        points.append((137 + i * 57, 142))
        panel.render()
        panel.tap(*points[-1])
    assert panel.input_text == "打开相机" and not panel.pinyin
    print("PASS simulated keyboard", len(points), "contacts")
    return points


def run(points):
    from session import verified, sdk_ready, SDK_ROOT
    from registry import list_apps
    from qa_resume import ICONS, UP, owner, vin_rate
    from verify_buddy import maintenance
    from activate import idle, STATE
    from device import only, state, lamp, counts, remaining, call, BUSY, PENDING
    from gestures import DEVICE, path_for, dispatch, verify, pressed

    assert verified("minicpm_go") and verified("camera") and sdk_ready("camera")
    assert [a["id"] for a in list_apps()[:4]] == list(ICONS)
    assert harness.execution_mode(harness.call("timeline")["session"]["id"]) == "full"
    with maintenance(), open(DEVICE, "r+b", buffering=0) as screen:
        fd = screen.fileno()
        verify(fd)
        token = idle()
        pid = token[0]

        def label():
            actual = state()
            assert actual.startswith(f"{pid} ") and lamp() > 0 and counts() > 0
            return actual.split(" ", 1)[1]

        def tap(position, expected, delay=0.22):
            assert only("pinea_desk") == token and label() == expected and not pressed(fd)
            assert not (BUSY.exists() or PENDING.exists() or remaining())
            dispatch(
                fd,
                path_for(position),
                0.13 if len(position) == 2 else 0.34,
                lambda: label() == expected,
                lambda: None,
            )
            time.sleep(delay)
            assert not pressed(fd)

        def wait(dst, allowed, timeout=6):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                assert not pressed(fd)
                now = label()
                if now == dst:
                    return
                if now not in allowed:
                    raise AssertionError("Unexpected foreground " + now)
                time.sleep(0.025)
            raise AssertionError("Timed out before " + dst)

        assert not any(j["state"] == "running" for j in call("background")["jobs"])
        tap(UP, "home", 0.45)
        assert (STATE / "qa-page").read_text().strip() == f"{pid} 0"
        current = "active minicpm_go"
        target = "active camera"
        tap(ICONS["minicpm_go"], "home")
        wait(current, {"home", "loading minicpm_go"})
        time.sleep(0.85)
        original = owner(pid, "minicpm_go", None)
        tap((582, 425), current, 0.38)
        for point in points:
            tap(point, current)
        assert owner(pid, "minicpm_go", None) == original
        t = time.monotonic()
        tap((524, 425), current, 0.08)
        wait(target, {current, "returning", "home", "loading camera"}, 8)
        try:
            elapsed = time.monotonic() - t
            worker = owner(pid, "camera", str((SDK_ROOT / "camera/libapp.so").resolve(strict=True)))
            # Cold VIN can start updating several seconds before the driver
            # publishes a positive InFps. Instead count actual frame arrivals.
            from qa_camera_release import capture_count

            deadline = time.monotonic() + 6
            first = total = rate = None
            print("Camera selected, app active", round(elapsed, 3), "seconds, desktop PID", pid)
            while time.monotonic() < deadline and label() == target and not pressed(fd):
                total = capture_count()
                if total is not None and (first is None or total < first):
                    first = total
                    base = counts()
                rate = vin_rate()
                if total is not None and total - first >= 6 and counts() - base >= 3:
                    break
                time.sleep(0.12)
            assert (
                total is not None
                and total - first >= 6
                and counts() - base >= 3
                and worker[0] != original[0]
            )
            print(
                "PASS direct camera preview. No approval tap. Send to active seconds",
                round(elapsed, 3),
                "VIN frames",
                total - first,
                "VO updates",
                counts() - base,
                "same desktop PID",
                pid,
            )
        finally:
            if label() == target and not pressed(fd):
                tap(UP, target, 0.20)
                wait("home", {target, "returning"}, 7)
        time.sleep(0.35)
        assert idle() == token
        print("PASS back home after preview")


if __name__ == "__main__":
    assert __debug__
    points = compose()
    if sys.argv[1:] == ["--idle-preview"] and paired:
        run(points)
    elif sys.argv[1:]:
        raise SystemExit(2)
