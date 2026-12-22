"""Exercise installed libraries via the same managed Session as the desktop.
Only count shared-buffer frames. No snapshots, model outputs or saved media.
"""

import sys, time
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(BASE.parent / "desk/tools"), str(BASE.parent / "desk/app")]
from verify_buddy import maintenance
from activate import idle
from session import Session, SDK_ROOT, verified

ALLOWED = [
    "benchmark",
    "imu_ahrs",
    "mono_depth_estimation",
    "human_pose",
    "human_pose_classifier",
    "yolo11_seg",
    "yolo_obb",
    "ocr",
    "hand_landmarks",
    "face_landmarks",
    "face_emotion",
    "gesture_classifier",
    "tracker_counter",
    "yoloworld",
    "self_learn_tracker",
    "self_learn_classifier",
    "camera",
    "classifier",
    "detector",
    "find_blobs",
    "line_tracking",
]

QUIET = [
    "app_store",
    "desktop_monitor",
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
    "webrtc_stream",
]
ALLOWED += ["face_recognizer", "face_tracking", "usb_hand_ctrl", "usb_pose_mario"] + QUIET


def exercise(name, warm=False, link=False):
    assert name in ALLOWED and verified(name)
    with Session(None if warm else name) as current:
        if warm:
            while not current.warmed:
                assert current.step(None, None)
            current.wake(name)
        marks = []
        taps = []

        class Touch:
            def read(self):
                return taps.pop(0) if taps else (0, 0, False)

        touch = Touch()

        def display(op, data):
            assert op == b'R' and len(data) == 640 * 480 * 3
            marks.append(time.monotonic())

        def until(n):
            end = time.monotonic() + 16
            while current.frames < n:
                assert time.monotonic() < end, (name, "timeout", current.frames)
                assert current.step(display, touch), (name, "early exit")

        def tap(x, y):
            taps.extend([(x, y, True), (x, y, False)])
            n = current.frames
            while taps:
                assert time.monotonic() - current.started < 28
                assert current.step(display, touch)
            until(max(current.frames, n + 1))

        until(1)
        lib = (SDK_ROOT / name / "libapp.so").resolve()
        assert str(lib) in Path("/proc", str(current.proc.pid), "maps").read_text()
        if name in QUIET:
            # Let the first adapter poll complete. Do not send any action.
            end = time.monotonic() + 0.65
            while time.monotonic() < end:
                assert current.step(display, touch), (name, "unexpected exit")
        elif name == "benchmark":
            tap(172, 113)
        elif name == "imu_ahrs":
            until(4)
            tap(320, 430)
            tap(545, 43)
            tap(545, 43)
        else:
            until(8)
            tap(522, 45)
            tap(522, 45)
            until(current.frames + 2)
        before = time.monotonic()
        if link:
            assert name == "camera"
            # The child must release the ISP and send a gallery request.
            # Do not open or index user media in this isolated test.
            taps.extend([(394, 420, True), (394, 420, False)])
        else:
            current.request_stop()
        while current.step(display, touch):
            assert time.monotonic() - before < 10
        assert current.finished
        if link:
            assert current.open_gallery and not taps and not current.stopping
        print(
            name,
            "UI",
            round(1000 * (marks[0] - current.started)),
            "ms / third",
            round(1000 * (marks[2] - current.started)) if len(marks) > 2 else None,
            "ms /",
            current.frames,
            "frames / close",
            round(1000 * (time.monotonic() - before)),
            "ms",
            flush=True,
        )


def main(names, warm=False, link=False):
    with maintenance():
        token = idle()
        for name in names:
            assert token == idle()
            exercise(name, warm, link)


if __name__ == "__main__":
    if sys.argv[1:] == ["--idle-link"] and __debug__:
        main(["camera"], link=True)
        print("PASS camera to gallery request")
        raise SystemExit(0)
    if sys.argv[1] not in ("--idle-local", "--idle-warm") or not __debug__:
        raise SystemExit(2)
    main(sys.argv[2:] or ALLOWED, sys.argv[1] == "--idle-warm")
