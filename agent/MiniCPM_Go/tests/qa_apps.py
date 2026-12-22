"""Board-only foreground regression. Run as root with python3 -IBu.

--isolated       Real SDK pages, synthetic passive adapter, no physical I/O.
--apps A,B       Subset by application ID. --batch 2/4 selects a contiguous slice.
--desk DIR       Staging desk (tools/activate.py + tests/device.py). Optional.
No screenshots, MAP calls, mic, app installation, file opening, or recording.
"""

import argparse
import ctypes as C
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import select
import stat
import sys
import time

SDK = Path("/opt/pineacam/apps16")
DESKTOP = Path("/maixapp/apps/pinea_desk")
REQUEST = Path("/var/lib/minicpm-go/desktop.request")
RESULT = Path("/run/minicpm-go-screen49/result")
# Reviewed initial screens only. New IDs cannot silently enter a live run.
PAGES = frozenset(
    """
settings photos imu_ahrs benchmark mono_depth_estimation human_pose human_pose_classifier
yolo11_seg yolo_obb ocr hand_landmarks face_landmarks face_emotion gesture_classifier
scan_qrcode tracker_counter yoloworld self_learn_tracker self_learn_classifier camera
classifier detector find_blobs line_tracking app_store desktop_monitor face_recognizer
face_tracking http_file_browser image_generation local_chat local_vlm maixhub map_ocr_cam2
map_omni_cam2 map_vision_cam2 map_voxcpm_cam2 modelbest_update mouse picoclaw rtmp_live
rtsp_stream speech thermal_camera thermal160_camera thermal256_camera thermal256_night_vision
tof_camera usb_hand_ctrl usb_pose_mario webrtc_stream
""".split()
)
MODELS = frozenset(
    """image_generation local_chat local_vlm map_ocr_cam2 map_omni_cam2
map_vision_cam2 map_voxcpm_cam2 speech""".split()
)
# Never touch the controls that enable devices, USB output, upload, networking,
# test loads or capture. Some preview headers change 暂停 to 继续预览.
PREVIEWS = frozenset(
    """
imu_ahrs mono_depth_estimation human_pose human_pose_classifier yolo11_seg yolo_obb
ocr hand_landmarks face_landmarks face_emotion gesture_classifier tracker_counter
yoloworld self_learn_tracker self_learn_classifier camera classifier detector find_blobs
line_tracking face_recognizer face_tracking thermal_camera thermal160_camera
thermal256_camera thermal256_night_vision tof_camera usb_hand_ctrl usb_pose_mario
""".split()
)
PAIRS = {
    "暂停": ("继续", "继续预览", "继续检测", "继续识别", "继续显示"),
    "暂停预览": ("继续预览", "继续"),
    "暂停显示": ("继续显示", "继续"),
    "暂停检测": ("继续检测", "继续"),
    "暂停识别": ("继续识别", "继续"),
    "定格": ("恢复",),
}
ACTIONS = set(PAIRS) | {b for pair in PAIRS.values() for b in pair} | {"选择模式"}
DETAILS = {
    "settings": "显示",
    "app_store": "已安装",
    "picoclaw": "常用问题",
    "modelbest_update": "版本记录",
}
SAMPLES = {
    "thermal_camera",
    "thermal160_camera",
    "thermal256_camera",
    "thermal256_night_vision",
    "tof_camera",
}
STREAM = {"rtmp_live", "rtsp_stream", "webrtc_stream"}
LOCAL = {
    "mouse": {"慢速", "标准", "快速"},
    "photos": {"最新优先", "最早优先"},
    "http_file_browser": {"交换目录", "全部录像", "全部照片"},
    "scan_qrcode": {"条形码", "二维码", "TAG36H11"},
    "desktop_monitor": {"切换设备", "返回本机"},
    "maixhub": {"上一页", "下一页"},
}
RENAME_NOREPLACE = 1


class Stop(Exception):
    pass


def check(ok, code):
    if not ok:
        raise Stop(code)


def emit(**data):
    print(json.dumps(data, ensure_ascii=False, separators=(",", ":")), flush=True)


def validate(obs, name):
    check(type(obs) is dict and obs.get("app") == name, "unexpected-app")
    buttons = obs.get("buttons")
    check(type(buttons) is list and all(type(s) is str for s in buttons), "bad-controls")
    check(obs.get("image") in (None, "full", "masked"), "bad-image-policy")
    allowed = ACTIONS.copy()
    if name in DETAILS:
        allowed.add(DETAILS[name])
    if name in SAMPLES:
        allowed.add("查看模拟样图")
    if name == "benchmark":
        allowed.update(("CV", "NPU"))
    if name in STREAM:
        allowed.add("切换视频尺寸")
    allowed.update(LOCAL.get(name, ()))
    return set(buttons) & allowed


class Neutral:
    def request(self, *_):
        raise Stop("unexpected-device-request")

    def media(self, *_):
        return None

    def close(self):
        pass


def isolated(names, desk):
    sys.path[:0] = [str(SDK / "sdk"), str(DESKTOP), str(desk / "app")]
    import pinea_runtime as rt
    import operator51
    import session

    check(Path(rt.__file__).resolve().parent == (SDK / "sdk").resolve(), "wrong-sdk")
    rt.ROOT = SDK.resolve(strict=True)
    check(
        PAGES == session.SDK_PAGES == {p.parent.name for p in rt.ROOT.glob("*/libapp.so")},
        "sdk-list",
    )
    counts = {"masked": 0, "full": 0, "blocked": 0}
    for name in names:
        started = time.monotonic()
        emit(stage="start", app=name, isolated=True)
        with rt.Application(name, adapter=Neutral()) as page:
            if name == "photos":
                # Drop pending roots before any tick. No real thumbnails.
                page.event(5, data=b"single_capture\n1")
            elif name in {"app_store", "modelbest_update", "maixhub", "picoclaw"}:
                row = operator51._MENU[name] or "Offline"
                page.event(5, data=("sheet\nroot\tDemo\tOffline\n" + row + "\tOffline").encode())
            elif name in MODELS:
                page.event(5, data=b"ready\nlocal\n")
            tag = secrets.token_hex(8)
            live = operator51.Live(
                dict(app=name, owner=tag, tag=tag, start=started, rev=0, op="open", node=""), None
            )
            live.attach(page)
            frame = page.frame()
            check(len(frame) == 640 * 480 * 3 and page.labels and not page.errors, "frame")
            obs, items = live.snapshot()
            buttons = validate(obs, name)
            live.before = (obs, items)
            policy = obs.get("image") or "blocked"
            counts[policy] += 1
            if policy != "blocked":
                # Offscreen test only. Never request pixels from a real session.
                pixels = live.pixels() if policy == "masked" else page.frame()
                check(
                    isinstance(pixels, (bytes, bytearray, memoryview))
                    and len(pixels) == len(frame),
                    "rgb",
                )
                check(len(set(bytes(pixels[::251]))) > 1, "empty-mask")
                if policy == "full":
                    check(pixels == frame, "full-mismatch")
                del pixels
            del frame
            check(not page.errors and not page.result, "sdk-error")
        check(not page.handle, "page-still-open")
        emit(
            stage="ok",
            app=name,
            ms=round(1000 * (time.monotonic() - started)),
            controls=sorted(buttons),
            policy=policy,
        )
    emit(isolated=True, passed=len(names), images=counts)


def publish(msg, account):
    # A normal rename could replace another worker's packet. Atomic exclusive
    # rename preserves any existing request; hard links are rejected by IPC.
    rename = C.CDLL(None, use_errno=True).renameat2
    rename.argtypes = (C.c_int, C.c_char_p, C.c_int, C.c_char_p, C.c_uint)
    rename.restype = C.c_int
    tmp = REQUEST.with_name(".qa52-" + msg["tag"])
    with tmp.open("x", encoding="ascii") as fd:
        try:
            fd.write(json.dumps(msg, separators=(",", ":")))
            fd.flush()
            os.fchown(fd.fileno(), account.pw_uid, account.pw_gid)
            os.fchmod(fd.fileno(), 0o600)
            ino = os.fstat(fd.fileno())
            check(
                rename(-100, bytes(tmp), -100, bytes(REQUEST), RENAME_NOREPLACE) == 0,
                "request-conflict",
            )
            return ino
        finally:
            if tmp.exists() and os.path.samestat(os.fstat(fd.fileno()), tmp.lstat()):
                tmp.unlink()


class Foreground:
    def __init__(self, desk, touch, idle, device):
        self.touch, self.idle, self.device = touch, idle, device
        self.token = idle()
        self.pid = str(self.token[0]) + " "
        self.account = pwd.getpwnam("minicpm-go")
        info = REQUEST.parent.lstat()
        check(
            stat.S_ISDIR(info.st_mode)
            and info.st_uid == self.account.pw_uid
            and self.account.pw_uid != 0
            and not info.st_mode & 0o022,
            "ipc-directory",
        )
        self.owner = self.name = ""
        self.rev = self.calls = 0
        self.before = device.lamp()
        check(self.before > 0, "backlight")
        self.buttons = set()
        self.home_ready()

    def poll(self):
        # No grabbing, injection or reading of coordinates. Abort even on a
        # short tap whose press and release both fell between polling ticks.
        check(
            not select.select([self.touch], [], [], 0)[0]
            and not self.device.pressed(self.touch.fileno()),
            "physical-interaction",
        )
        state = self.device.state()
        check(state.startswith(self.pid), "owner-changed")
        value = state[len(self.pid) :]
        check(
            value
            in {
                "home",
                "returning",
                "loading " + self.name,
                "active " + self.name,
                "surface " + self.name,
                "system " + self.name,
            },
            "foreground-changed",
        )
        return value

    def home_ready(self):
        check(self.poll() == "home" and not os.path.lexists(REQUEST), "desktop-busy")
        check(self.idle() == self.token and self.poll() == "home", "desktop-changed")
        check(self.device.lamp() == self.before, "backlight-changed")

    def wait_home(self):
        end = time.monotonic() + 5
        while time.monotonic() < end:
            if self.poll() == "home":
                time.sleep(0.28)
                if self.poll() == "home":
                    self.owner, self.rev = "", 0
                    return
            time.sleep(0.06)
        raise Stop("home-timeout")

    def act(self, event, node="", *, retry=True):
        tag = secrets.token_hex(8)
        state = self.poll()
        if event == "open":
            check(not self.owner and state == "home", "not-home")
            self.owner = tag
        else:
            check(self.owner and state not in ("home", "returning"), "lease-lost")
        check(event in ("open", "inspect", "tap", "back", "home"), "unsafe-event")
        if event == "tap":
            check(node in self.buttons, "control-unavailable")
        start = time.monotonic()
        msg = dict(
            owner=self.owner, tag=tag, rev=self.rev, app=self.name, node=node, op=event, start=start
        )
        identity = publish(msg, self.account)
        self.calls += 1
        reply = None
        try:
            while time.monotonic() - start < 12:
                time.sleep(0.045)
                self.poll()
                check(os.path.samestat(identity, REQUEST.lstat()), "request-replaced")
                try:
                    info = RESULT.lstat()
                except FileNotFoundError:
                    continue
                check(
                    stat.S_ISREG(info.st_mode)
                    and info.st_uid == 0
                    and info.st_nlink == 1
                    and info.st_size <= 16384
                    and not info.st_mode & 0o022,
                    "bad-reply",
                )
                candidate = json.loads(RESULT.read_bytes())
                if candidate.get("tag") == tag:
                    reply = candidate
                    break
        finally:
            if os.path.lexists(REQUEST) and os.path.samestat(identity, REQUEST.lstat()):
                REQUEST.unlink()
        check(reply is not None, "reply-timeout")
        status = reply.get("status")
        if status in ("stop:stale", "stale") and retry and event in ("tap", "home", "back"):
            # No retry on ambiguous or cancelled execution. Only a rejected
            # stale revision may be re-observed, still under the same lease.
            fresh = self.act("inspect", retry=False)
            check(event != "back" or fresh.get("title") == "选择模式", "changed-dialog")
            return self.act(event, node, retry=False)
        if status != "done":
            raise Stop(
                status
                if isinstance(status, str) and re.fullmatch(r"stop:[a-z-]{1,32}", status)
                else "unexpected-status"
            )
        facts = reply["facts"]
        if event == "home":
            check(facts == ["home"], "home-rejected")
            self.wait_home()
            return {}
        check(len(facts) == 1 and facts != ["home"], "unexpected-close")
        obs = json.loads(facts[0])
        self.buttons = validate(obs, self.name)
        check(type(obs.get("rev")) is int and obs["rev"] >= max(1, self.rev), "revision-regressed")
        check(event not in ("tap", "back") or obs["rev"] > self.rev, "stalled-action")
        self.rev = obs["rev"]
        return obs

    def exercise(self, name):
        self.name = name
        self.home_ready()
        emit(stage="start", app=name, isolated=False)
        started = time.monotonic()
        self.act("open")
        opened_ms = round(1000 * (time.monotonic() - started))
        delay = time.monotonic() + 0.75
        while time.monotonic() < delay:
            self.poll()
            time.sleep(0.055)
        obs = self.act("inspect")
        actions = []
        if name in SAMPLES and "查看模拟样图" in self.buttons:
            self.act("tap", "查看模拟样图")
            actions.append("查看模拟样图")
            time.sleep(0.45)
            obs = self.act("inspect")
        if name in PREVIEWS:
            for _ in range(4):
                if set(PAIRS) & self.buttons:
                    break
                time.sleep(0.24)
                obs = self.act("inspect")
        policy = obs.get("image") or "blocked"
        first = next((a for a in PAIRS if a in self.buttons), None)
        if name in STREAM:
            original = obs.get("resolution")
            check(original and self.buttons == {"切换视频尺寸"}, "missing-size")
            sizes = {original}
            for _ in range(4):
                nxt = self.act("tap", "切换视频尺寸").get("resolution")
                actions.append("切换视频尺寸")
                if nxt == original:
                    break
                check(nxt and nxt not in sizes, "size-selection")
                sizes.add(nxt)
            check(nxt == original and len(sizes) >= 3, "size-restore")
        elif name in ("scan_qrcode", "http_file_browser"):
            current = obs.get("selected", [])
            check(len(current) == 1 and current[0] in self.buttons, "missing-selection")
            new = next(x for x in sorted(self.buttons) if x != current[0])
            check(self.act("tap", new).get("selected") == [new], "selection")
            check(self.act("tap", current[0]).get("selected") == current, "selection-restore")
            actions.extend([new, current[0]])
        elif name in ("mouse", "photos"):
            check(len(self.buttons) == 1, "unexpected-switch")
            old = self.buttons.copy()
            for _ in range(3 if name == "mouse" else 2):
                (label,) = self.buttons
                self.act("tap", label)
                actions.append(label)
            check(self.buttons == old and len(set(actions)) == len(actions), "switch-restore")
        elif name in ("maixhub", "desktop_monitor"):
            forward, inverse = (
                ("下一页", "上一页") if name == "maixhub" else ("切换设备", "返回本机")
            )
            self.act("tap", forward)
            self.act("tap", inverse)
            check(forward in self.buttons, "menu-restore")
            actions.extend([forward, inverse])
        elif name in DETAILS and DETAILS[name] in self.buttons:
            child = self.act("tap", DETAILS[name])
            if name == "settings":
                check(
                    child.get("title") == "显示" and child.get("image") == "masked",
                    "settings-child",
                )
            self.act("back")
            check(DETAILS[name] in self.buttons, "back-failed")
            actions.extend([DETAILS[name], "back"])
        elif name == "benchmark" and obs.get("selected") == ["CV"]:
            check(self.act("tap", "NPU").get("selected") == ["NPU"], "mode-failed")
            check(self.act("tap", "CV").get("selected") == ["CV"], "mode-restore-failed")
            actions.extend(["NPU", "CV"])
        elif first and name in PREVIEWS:
            self.act("tap", first)
            actions.append(first)
            inverse = next((b for b in PAIRS[first] if b in self.buttons), None)
            check(inverse is not None, "no-inverse")
            self.act("tap", inverse)
            actions.append(inverse)
            check(first in self.buttons, "resume-failed")
        elif name in MODELS and "选择模式" in self.buttons:
            chooser = self.act("tap", "选择模式")
            check(chooser.get("title") == "选择模式", "unexpected-dialog")
            self.act("back")
            check("选择模式" in self.buttons, "mode-return")
            actions.extend(["选择模式", "back"])
        self.act("inspect")
        started = time.monotonic()
        self.act("home")
        emit(
            stage="ok",
            app=name,
            open_ms=opened_ms,
            home_ms=round(1000 * (time.monotonic() - started)),
            actions=actions,
            policy=policy,
        )
        return bool(actions)


def run_live(names, desk):
    sys.path[:0] = [str(desk / "tools"), str(desk / "tests"), "/maixapp/apps/minicpm_go"]
    from activate import idle
    import device

    with device.DEVICE_OPEN() as touch:
        actor = Foreground(desk, touch, idle, device)
        actions = sum(actor.exercise(name) for name in names)
        actor.home_ready()
        emit(isolated=False, passed=len(names), roundtrips=actions, requests=actor.calls, home=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--isolated", action="store_true")
    p.add_argument("--apps", help="ID,ID,...")
    p.add_argument("--batch", help="e.g. 1/4")
    p.add_argument("--desk", type=Path)
    args = p.parse_args()
    check(sys.platform == "linux" and os.geteuid() == 0, "run-as-root-on-board")
    candidates = [*Path(__file__).resolve().parents, Path("/root/pinea-v022-session/desk")]
    desk = args.desk or next(
        (d for d in candidates if (d / "tools/activate.py").is_file()), candidates[-1]
    )
    names = args.apps.split(",") if args.apps else sorted(PAGES)
    check(
        len(PAGES) == 51 and names and len(set(names)) == len(names) and set(names) <= PAGES,
        "unknown-app",
    )
    if args.batch:
        check(re.fullmatch(r"\d{1,2}/\d{1,2}", args.batch), "invalid-batch")
        i, total = map(int, args.batch.split("/"))
        check(1 <= i <= total <= len(names), "bad-batch")
        names = names[(i - 1) * len(names) // total : i * len(names) // total]
    if args.isolated:
        isolated(names, desk)
    else:
        run_live(names, desk)


if __name__ == "__main__":
    try:
        main()
    except Exception as err:
        # Deliberately suppress raw exceptions containing dynamic UI strings.
        emit(ok=False, reason=str(err) if isinstance(err, Stop) else type(err).__name__)
        raise SystemExit(1)
