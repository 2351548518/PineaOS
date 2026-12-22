"""One-shot edge integration test on an idle, known PineaDesk renderer. No captures or model calls."""

import os, sys, time, subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from verify_buddy import maintenance
from activate import idle, STATE, require
from device import only, state, lamp, counts, BUSY, PENDING, remaining
from gestures import DEVICE, path_for, dispatch, verify, pressed
from session import verified
from registry import list_apps


def exercise(apps, display=False):
    with maintenance():
        token = idle()
        pid = token[0]
        prefix = f"{pid} "
        require(verified("minicpm_go") and verified("benchmark"), "Application changed")
        require(
            "pineadesk.service" in Path("/proc", str(pid), "cgroup").read_text(),
            "Unmanaged session",
        )
        visible = 0

        def check():
            nonlocal visible
            require(not BUSY.exists() and not PENDING.exists() and not remaining(), "Activity")
            require(
                only("pinea_desk") == token and state().startswith(prefix), "Foreground changed"
            )
            require(lamp() > 0 and counts() > 0, "Display interrupted")
            visible += 1
            return True

        def wait(label):
            until = time.monotonic() + 6
            while time.monotonic() < until:
                check()
                if state() == prefix + label:
                    time.sleep(0.38)
                    check()
                    require(state() == prefix + label, "Unexpected change")
                    print(label, flush=True)
                    return
                time.sleep(0.06)
            raise RuntimeError("Expected " + label + ", saw " + state())

        def issue(source, row):
            check()
            require(state() == prefix + source, "Unexpected state")
            with open(DEVICE, "r+b", buffering=0) as f:
                fd = f.fileno()
                verify(fd)
                require(not pressed(fd), "User active")
                dispatch(
                    fd,
                    path_for(row),
                    0.16 if len(row) == 2 else 0.38,
                    lambda: state() == prefix + source
                    and not PENDING.exists()
                    and not BUSY.exists(),
                )
            time.sleep(0.26)

        names = [a["id"] for a in list_apps()]

        def jump(name):
            target = names.index(name)
            pg = STATE / "qa-page"

            def require_page(n):
                require(pg.read_text("ascii").strip() == f"{pid} {n}", "Wrong desktop page")

            values = pg.read_text("ascii").strip().split()
            require(len(values) == 2 and values[0] == str(pid), "Unverified page")
            current = int(values[1])
            if current > target // 8:
                issue("home", [322, 470, 321, 302])
                wait("home")
                require_page(0)
                current = 0
            for i in range(current, target // 8):
                issue("home", [576, 431])
                wait("home")
                require_page(i + 1)
            require_page(target // 8)
            require(names == [a["id"] for a in list_apps()], "Registry changed")
            issue("home", [87 + 155 * (target % 4), 170 + 137 * ((target % 8) // 4)])

        if display:
            # Only the inspected SDK page, only the Display mode, one result.
            import json
            from session import SDK_ROOT, sdk_ready

            require(sdk_ready("benchmark"), "No Rust benchmark")
            history = Path("/root/benchmark/pinea/history-v2.json")

            def latest():
                if not history.exists():
                    return {}
                require(
                    history.is_file()
                    and not history.is_symlink()
                    and history.stat().st_size < 262144,
                    "History changed",
                )
                rows = json.loads(history.read_text())
                return rows[0] if rows else {}

            previous = latest().get("id")
            label = "active benchmark"
            jump("benchmark")
            wait(label)
            try:
                so = str((SDK_ROOT / "benchmark/libapp.so").resolve())

                def resident():
                    for p in Path("/proc").glob("[0-9]*/maps"):
                        try:
                            if so in p.read_text():
                                return True
                        except (OSError, ValueError):
                            pass
                    return False

                for x, y in [(172, 113), (550, 433), (550, 367)]:
                    require(resident(), "Missing SDK benchmark page")
                    issue(label, [x, y])
                    wait(label)
                end = time.monotonic() + 38
                while time.monotonic() < end:
                    check()
                    require(state() == prefix + label, "Changed page")
                    result = latest()
                    if result.get("id") != previous:
                        require(
                            result.get("mode") == "display" and len(result["rows"]) == 6,
                            "Incomplete display test",
                        )
                        print(
                            "PASS display rows",
                            len(result["rows"]),
                            "ms",
                            result["ms"],
                            "checks",
                            visible,
                            flush=True,
                        )
                        return
                    time.sleep(0.06)
                raise RuntimeError("No display result")
            finally:
                if state() == prefix + label:
                    issue(label, [306, 469, 306, 298])
                    wait("home")
        if apps == ["--panels"]:
            from session import SDK_ROOT, sdk_ready
            from qa_resume import owner, UP, PULL
            from device import call

            selected = (
                "classifier",
                "detector",
                "gesture_classifier",
                "human_pose",
                "imu_ahrs",
                "local_chat",
            )
            issue("home", UP)
            wait("home")
            for name in selected:
                require(verified(name) and sdk_ready(name), "Unverified SDK app")
                require(
                    not any(j["state"] == "running" for j in call("background")["jobs"]),
                    "Tasks busy",
                )
                jump(name)
                label = "active " + name
                wait(label)
                time.sleep(1.8)
                library = str((SDK_ROOT / name / "libapp.so").resolve(strict=True))
                start = owner(pid, name, library)
                issue(label, PULL)
                wait("shade " + name)
                require(start == owner(pid, name, library), "Mapping changed while covered")
                issue("shade " + name, UP)
                wait(label)
                require(start == owner(pid, name, library), "Mapping changed on dismiss")
                issue(label, UP)
                wait("home")
                now = (STATE / "qa-page").read_text("ascii").strip()
                require(now == f"{pid} {names.index(name) // 8}", "Changed desktop page")
            issue("home", PULL)
            wait("settings")
            issue("settings", UP)
            wait("home")
            require(
                now == (STATE / "qa-page").read_text("ascii").strip(),
                "Lost page after desktop shade",
            )
            issue("home", UP)
            wait("home")
            require(idle() == token, "Lost desktop owner")
            print("PASS panels", len(selected), "more apps", visible, "display checks", flush=True)
            return
        if apps:
            from session import SDK_ROOT, SDK_REPLACED, SDK_CAMERAS

            inspected = [
                "app_store",
                "desktop_monitor",
                "face_recognizer",
                "face_tracking",
                "http_file_browser",
                "image_generation",
                "local_chat",
                "local_vlm",
                "maixhub",
                "map_ocr_cam2",
                "map_omni_cam2",
                "map_vision_cam2",
                "map_voxcpm_cam2",
                "modelbest_update",
                "mouse",
                "picoclaw",
                "rtmp_live",
                "rtsp_stream",
                "speech",
                "thermal_camera",
                "thermal160_camera",
                "thermal256_camera",
                "thermal256_night_vision",
                "tof_camera",
                "usb_hand_ctrl",
                "usb_pose_mario",
                "webrtc_stream",
            ]
            for name in apps:
                require(
                    name in inspected
                    or name in SDK_REPLACED
                    or name in SDK_CAMERAS
                    or name
                    in ("photos", "imu_ahrs", "scan_qrcode", "settings", "benchmark", "yoloworld"),
                    "Unexpected test target",
                )
                print("Launch", name, flush=True)
                jump(name)
                label = ("system " if name in ("settings", "photos") else "active ") + name
                wait(label)
                if name in ("photos", "settings"):
                    time.sleep(0.7)
                    require(
                        str((SDK_ROOT / name / "libapp.so").resolve())
                        in Path("/proc", str(pid), "maps").read_text(),
                        "Wrong library",
                    )
                if name == "settings":
                    # Inspect device info only. The SDK tests exercise other tiles without writes.
                    for i in [0]:
                        issue(label, [95 + 205 * (i % 3), 122 + 74 * (i // 3)])
                        wait(label)
                        issue(label, [6, 271, 171, 271])
                        wait(label)
                elif name == "imu_ahrs":
                    issue(label, [314, 430])
                    wait(label)
                elif name == "scan_qrcode":
                    issue(label, [306, 432])
                    wait(label)
                    issue(label, [510, 432])
                    wait(label)
                elif (
                    name in inspected
                    or name in SDK_REPLACED
                    or name in SDK_CAMERAS
                    or name == "yoloworld"
                ):
                    time.sleep(2.2)
                    check()
                    if name in inspected:
                        so = str((SDK_ROOT / name / "libapp.so").resolve())
                        for maps in Path("/proc").glob("[0-9]*/maps"):
                            try:
                                if (
                                    maps.with_name("stat").read_text().rsplit(")", 1)[1].split()[1]
                                    == str(pid)
                                    and so in maps.read_text()
                                ):
                                    break
                            except OSError:
                                continue
                        else:
                            raise RuntimeError("No Rust library mapped for " + name)
                issue(label, [306, 469, 306, 298])
                wait("home")
            issue("home", [322, 470, 321, 302])
            wait("home")
            print("PASS pages", len(apps), visible, "display checks", flush=True)
            return
        wait("home")
        # Start on page one even when the previous program was on another page.
        issue("home", [322, 470, 321, 302])
        wait("home")
        require(
            [a["id"] for a in list_apps()[:3]] == ["minicpm_go", "benchmark", "settings"],
            "Home changed",
        )
        # Pull a little, let go. Do not turn a cancelled drag into a tap.
        issue("home", [162, 9, 162, 58])
        wait("home")
        issue("home", [330, 9, 332, 143])
        wait("settings")
        issue("settings", [627, 219, 494, 220])
        wait("home")
        issue("home", [397, 174])
        wait("system settings")
        time.sleep(0.65)
        from session import SDK_ROOT

        require(
            str((SDK_ROOT / "settings/libapp.so").resolve())
            in Path("/proc", str(pid), "maps").read_text(),
            "Wrong library",
        )
        issue("system settings", [8, 198, 170, 192])
        wait("home")
        issue("home", [397, 174])
        wait("system settings")
        issue("system settings", [235, 6, 238, 143])
        wait("shade settings")
        issue("shade settings", [330, 469, 328, 322])
        wait("system settings")
        issue("system settings", [330, 469, 328, 322])
        wait("home")
        issue("home", [239, 178])
        wait("active benchmark")
        issue("active benchmark", [239, 126])
        wait("active benchmark")
        issue("active benchmark", [306, 469, 306, 298])
        wait("home")
        print("PASS settings + benchmark", visible, "display checks", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] != ["--idle-navigation"]:
        raise SystemExit("use --idle-navigation")
    exercise(sys.argv[2:], sys.argv[2:] == ["--display-once"])
