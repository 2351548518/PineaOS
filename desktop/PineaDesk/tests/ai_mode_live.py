"""Explicit one-target board test. Sends only the verified benchmark menu to the approved model."""

import json, os, sys, time, subprocess, signal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from verify_buddy import maintenance
from activate import idle, wait_home, STATE, require
from device import only, pressed, DEVICE_OPEN, PENDING
import operator_scope, background, gesture_runner

GOAL = "将跑分选择页中央的项目从 CV 切换到 Display。只点一次 Mode。中央已显示 Display 就完成。"
APP = Path("/maixapp/apps/minicpm_go")


def test():
    require(
        "选择页仅允许点按识别出的 Mode 按钮" in (APP / "goal_operator.py").read_text(),
        "Missing guard",
    )
    require(Path(background.__file__).parent == APP, "Use installed operator")
    with maintenance():
        start = idle()
        pin = operator_scope.pin("benchmark")
        operator_scope.grant(pin, GOAL)
        require(
            subprocess.call(["systemctl", "is-active", "--quiet", "minicpm-go-gesture"]) == 3,
            "Operator active",
        )
        service = (
            subprocess.check_output(["systemctl", "show", "-p", "MainPID", "--value", "pineadesk"])
            .strip()
            .decode()
        )
        subprocess.run(
            [sys.executable, "-I", "-B", "-c", "from maix import app;app.switch_app('benchmark')"],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
        )
        ticket = PENDING.read_bytes()
        require(
            b"/maixapp/apps/benchmark/" in ticket and len(ticket) < 256,
            "Unexpected launcher ticket",
        )
        try:
            with DEVICE_OPEN() as f:
                require(not pressed(f.fileno()) and only("pinea_desk") == start, "User active")
            (STATE / "inflight").unlink(missing_ok=True)
            os.kill(start[0], signal.SIGINT)
        except BaseException:
            if PENDING.exists() and PENDING.read_bytes() == ticket:
                PENDING.unlink()
            raise
        deadline = time.monotonic() + 14
        token = None
        while time.monotonic() < deadline:
            token = only("benchmark")
            if token:
                break
            time.sleep(0.2)
        require(token, "No benchmark menu")
        print("Official benchmark active", token[0], flush=True)
        bar = mapped = False
        report = {}
        try:
            with DEVICE_OPEN() as f:
                require(not pressed(f.fileno()), "Manual input")
            require(only("benchmark") == token, "User active")
            launched = time.time()
            background.start_gesture("benchmark", [], GOAL, pin)
            end = time.monotonic() + 126
            unit = Path("/sys/fs/cgroup/system.slice/minicpm-go-gesture.service/cgroup.procs")
            while time.monotonic() < end:
                time.sleep(0.15)
                if (
                    gesture_runner.REPORT.exists()
                    and gesture_runner.REPORT.stat().st_mtime >= launched
                ):
                    data = background.load(gesture_runner.REPORT)
                    if data and data != report:
                        require(
                            data.get("app") == "benchmark" and data.get("operator"),
                            "Unrelated operation",
                        )
                        report = data
                        print(report.get("status"), report.get("done"), flush=True)
                if (STATE / "activity.json").exists():
                    sample = background.load(STATE / "activity.json")
                    if sample and sample[1].get("ai"):
                        bar = True
                        mapped = mapped or "/dev/fb0" in Path("/proc", service, "maps").read_text()
                if not unit.exists() or not unit.read_text().strip():
                    break
            print("active status", bar, "exclusive layer reserved", mapped, flush=True)
        finally:
            time.sleep(0.8)
            if only("benchmark") == token and "接管" not in report.get("status", ""):
                with DEVICE_OPEN() as f:
                    if not pressed(f.fileno()) and only("benchmark") == token:
                        os.kill(token[0], signal.SIGINT)
                        new = wait_home(start)
                        print(
                            "home service",
                            Path("/proc", str(new[0]), "cgroup").read_text().strip(),
                            "activity cleared",
                            not (STATE / "activity.json").exists(),
                            flush=True,
                        )
        require(
            report.get("done") == 1
            and report["status"].startswith("模型复核达成")
            and "本机核验标题和指示点已变化" in report["steps"],
            "Not verified",
        )


if __name__ == "__main__" and sys.argv[1:] == ["--approved-one-menu-only"]:
    test()
