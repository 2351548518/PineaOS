"""On-device, single-use visual operation. No voice or remote target expansion."""

import configparser
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

from gestures import PROFILES

ROOT = Path("/maixapp/apps")
ACTIVE = ContextVar("touch_authorization", default=None)
# A registry entry can only join the one-shot visual flow. Never enable these
# targets for recorded gestures, the service, voice, or the pet.
DENY = set(
    """
basic launcher settings app_store modelbest_update camera photos scan_qrcode
face_recognizer http_file_browser desktop_monitor mouse maixhub minicpm_go
pinea_desk picoclaw self_learn_classifier self_learn_tracker speech usb_hand_ctrl
usb_pose_mario webrtc_stream rtsp_stream rtmp_live image_generation local_vlm
local_chat yoloworld
""".split()
)
SENSORS = {
    "thermal160_camera": "热成像相机",
    "thermal256_camera": "热成像相机",
    "thermal256_night_vision": "夜视相机",
    "thermal_camera": "热成像相机",
    "tof_camera": "深度相机",
}


def trusted(path, directory=False):
    st = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if (
        not kind(st.st_mode)
        or st.st_uid
        or st.st_mode & 0o002
        or (st.st_mode & 0o020 and st.st_gid)
    ):
        raise ValueError("目标权限或类型不匹配")
    if not directory and st.st_nlink != 1:
        raise ValueError("目标存在硬链接")
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def catalog():
    info = ROOT / "app.info"
    cfg = configparser.ConfigParser(interpolation=None, delimiters=("=",), strict=True)
    try:
        trusted(ROOT, True)
        if trusted(info)[2] > 512000:
            return {}
        cfg.read_string(info.read_text("utf8"))
        if cfg.defaults():
            return {}
    except (configparser.Error, ValueError, OSError):
        return {}
    result = {}
    for target in cfg.sections():
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", target):
            continue
        low = target.lower()
        if low in DENY or low.startswith(("map_", "usb_", "modelbest_")):
            continue
        if low != target and (low in PROFILES or low in SENSORS):
            continue
        rec = cfg[target]
        entry = rec.get("exec", "")
        if entry not in ("main.py", target):
            continue
        base = ROOT / target
        try:
            trusted(base, True)
            meta = trusted(base / entry)
            if not 1 <= meta[2] <= 64 * 1024 * 1024:
                continue
        except (OSError, ValueError):
            continue
        name = rec.get("name[zh]", rec.get("name", target))
        if not name.isprintable() or not name:
            name = target
        label, sensor, notice = PROFILES.get(
            target, (name[:32], SENSORS.get(target, "自装应用"), "")
        )
        result[target] = dict(
            name=label, entry=entry, sensor=sensor, notice=notice, meta=list(meta)
        )
    return result


def pin(target):
    item = catalog().get(target)
    if not item:
        raise ValueError("应用已移除或不支持本次操作")
    path = ROOT / target / item["entry"]
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(131072), b""):
            digest.update(block)
    if list(trusted(path)) != item["meta"]:
        raise ValueError("应用正在更新")
    return dict(item, target=target, sha256=digest.hexdigest())


def current(target):
    item = ACTIVE.get()
    return item if item and item["target"] == target else None


def check_entry(target):
    item = current(target)
    if item is None:
        raise ValueError("缺少本次操作授权")
    path = ROOT / target / item["entry"]
    trusted(path.parent, True)
    if list(trusted(path)) != item["meta"]:
        raise ValueError("应用已变化，停止执行")


@contextmanager
def allowed_scope(item):
    if type(item) != dict or item != pin(item.get("target")):
        raise ValueError("应用与确认时不符")
    token = ACTIVE.set(dict(item))
    try:
        yield
    finally:
        ACTIVE.reset(token)


def grant(item, goal):
    with allowed_scope(item):
        from goal_operator import validate_goal

        validate_goal(item["target"], goal)
    return json.dumps(dict(app=item, goal=goal, issued=time.monotonic()), ensure_ascii=False)


def consume(data, target):
    try:
        obj = json.loads(data)
        if (
            obj["app"]["target"] != target
            or type(obj["goal"]) != str
            or not 0 <= time.monotonic() - obj["issued"] < 20
        ):
            raise ValueError()
        return obj["app"], obj["goal"]
    except (TypeError, KeyError, ValueError, RecursionError):
        raise ValueError("授权已过期或目标不符") from None
