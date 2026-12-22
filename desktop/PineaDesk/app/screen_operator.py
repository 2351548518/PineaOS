"""Bound foreground control. One leased Rust page, one fresh request at a time."""

import ctypes as C
import json
import os
import re
import sys
import time

import agent_bridge as ipc

# Static names, never dynamic text, media paths, OCR, network details or input.
_SAFE = frozenset(
    (
        "暂停",
        "继续",
        "暂停显示",
        "继续显示",
        "切换到设备坐标",
        "切换到镜头坐标",
        "暂停识别",
        "继续识别",
        "暂停检测",
        "继续检测",
        "暂停预览",
        "继续预览",
        "全屏",
        "适应屏幕",
        "切换视图",
        "显示标签",
        "隐藏标签",
    )
)
_SETTINGS = frozenset(
    ("显示", "设备信息", "关于", "声音", "日期与时间", "运行库", "语言", "AI ISP", "MaixPy")
)
_TABS = frozenset(("CV", "显示", "NPU", "稳态", "CPU", "切换模式"))
_STUDIO = frozenset(
    (
        "image_generation",
        "speech",
        "local_chat",
        "local_vlm",
        "map_ocr_cam2",
        "map_omni_cam2",
        "map_voxcpm_cam2",
        "map_vision_cam2",
    )
)
_MENU = {
    "app_store": "已安装",
    "modelbest_update": "版本记录",
    "picoclaw": "常用问题",
    "maixhub": "本机模型",
}
_SELECTORS = {
    "mouse": ("慢速", "标准", "快速"),
    "http_file_browser": ("交换目录", "全部照片", "全部录像"),
    "scan_qrcode": ("条形码", "二维码", "TAG36H11"),
    "desktop_monitor": ("切换设备", "返回本机"),
}
_RESOLUTION = {"rtmp_live", "rtsp_stream", "webrtc_stream"}
_STATIC = frozenset(
    """应用商店|性能测试|相机|AI 分类器|性能监视器|AI 检测器|表情识别|人脸关键点|人脸识别|人脸跟踪|色块识别|手势分类|手部关键点|文件共享|人体姿态|姿态分类|灵感画室|姿态解算|视觉巡线|随身问答|本地视觉|MaixHub|文档识别|实时对话|视觉问答|语音合成|面壁更新|单目深度|触控板|文字识别|PicoClaw|RTMP 直播|RTSP 推流|本地扫描|自学习分类|自学习跟踪|语音识别|热成像 160|热成像 256|夜视融合|热成像 32|深度测距|跟踪计数|手势触控|体感按键|WebRTC 视频|实例分割|旋转目标检测|目标检测|选择模式""".split(
        "|"
    )
)
_OPTIONS = frozenset(
    """本机助手|Qwen 0.5B|MiniCPM 5|物品与位置|画面文字|SmolVLM|InternVL|Qwen3-VL|MiniCPM-V|数字|普通话|唤醒词|SenseVoice|云端听写|山水画|照片转绘|文字生图|参考图生成|文档解析|识别并核验|本地文字|轻量问答|深入分析|本地物品|工具语音|视频对话|轻松聊|自然朗读|我的声音""".split(
        "|"
    )
)
_WATCH = "/run/minicpm-go-screen49"
_RADIUS = 12
_MAX_CONTROLS = 24
_DECIMAL = r"(?:0|[1-9][0-9]{0,2})"
_POINT = re.compile(r"@(" + _DECIMAL + r"),(" + _DECIMAL + r")")
_ID = re.compile(r"#[1-9][0-9]?")
_PAUSE = frozenset(("暂停", "暂停显示", "暂停识别", "暂停检测", "暂停预览", "定格"))
_RESUME = frozenset(("继续", "继续显示", "继续识别", "继续检测", "继续预览", "恢复"))


def parse51(raw):
    p = json.loads(raw.decode("utf8"), object_pairs_hook=ipc._fields)
    fields = {"owner", "tag", "app", "op", "node", "rev", "start"}
    if type(p) is dict and ipc.scoped(p):
        fields.update(("origin", "run"))
    if type(p) is not dict or set(p) != fields:
        raise ValueError("packet")
    if not all(
        isinstance(p[k], str) and re.fullmatch("[a-f0-9]{16}", p[k]) for k in ("tag", "owner")
    ):
        raise ValueError("id")
    if (
        type(p["start"]) not in (float, int)
        or not 0 <= time.monotonic() - p["start"] < 6
        or type(p["rev"]) is not int
        or not 0 <= p["rev"] < 1000
        or type(p["node"]) is not str
        or len(p["node"]) > 64
        or type(p["app"]) is not str
        or not re.fullmatch("[a-z0-9_]{1,42}", p["app"])
        or p["op"]
        not in (
            "open",
            "inspect",
            "tap",
            "back",
            "home",
            "screenshot",
            "shutter",
            "check_photo",
            "open_photo",
            "release",
            "chat",
            "brightness",
        )
    ):
        raise ValueError("invalid event")
    if p["op"] == "brightness" and (
        p["app"] != "settings"
        or not p["rev"]
        or not p.get("run")
        or not re.fullmatch(r"[1-9][0-9]|100", p["node"])
    ):
        raise ValueError("invalid level")
    if p["op"] in ("shutter", "open_photo", "check_photo"):
        if not re.fullmatch("[0-9a-f]{16}", p["node"]):
            raise ValueError("invalid photo")
        if p["op"] == "shutter":
            if p["app"] != "camera" or not p["rev"] or not p.get("run"):
                raise ValueError("invalid shutter")
        elif p["app"] != "photos" or p["rev"] or p["owner"] != p["tag"]:
            raise ValueError("invalid photo request")
    return p


def reply(r, status, *facts):
    ipc._publish(r["tag"], status, [], list(facts), 0)


def photos():
    from session import SDK_ROOT

    sdk = str(SDK_ROOT / "sdk")
    if sdk not in sys.path:
        sys.path.insert(0, sdk)
    import sdk_sequence

    return sdk_sequence


def check_photo(r):
    sdk = photos()
    try:
        _, proof = sdk.verify_photo(r["node"])
        reply(r, "done", _receipt(dict(app="photos", title="相册", **proof), 1))
    except sdk.PhotoError as error:
        reply(r, "stop:" + str(error))


class PhotoView:
    """The message card and agent share the same private one-photo surface."""

    def __init__(self, key, r=None, stamp=None):
        import session

        if not session.sdk_ready("photos") or not session.verified_port("photos"):
            raise RuntimeError("photos unavailable")
        self.r, self.stamp = r, stamp
        self.receipt, self.proof = photos().verify_photo(key, index=r is not None)
        if r and not self.proof["indexed"]:
            raise photos().PhotoError("photo_unindexed")
        self.armed = True

    def current(self):
        return "photos"

    def alive(self):
        return self.armed

    def cancel(self, reason):
        if self.armed and self.r:
            reply(self.r, "stop:closed")
        self.armed = False

    def advance(self, host):
        if (
            not self.armed
            or host.ending
            or host.error
            or host.touch.read()[2]
            or (self.r and self.stamp != ipc._current())
        ):
            self.cancel("cancelled")
            return False
        host.wait_lift = False
        try:
            host.choose("photos")
        finally:
            self.cancel("closed")
        return False

    def enter(self, page):
        if not self.armed or self.r and self.stamp != ipc._current():
            raise RuntimeError("photo view withdrawn")
        return photos().open_photo(page, self.receipt)

    def shown(self, name):
        if not self.armed or name != "photos":
            raise RuntimeError("photo view not visible")
        self.armed = False
        if self.r and self.stamp == ipc._current():
            reply(
                self.r,
                "done",
                _receipt(
                    dict(
                        app="photos",
                        title="相册",
                        displayed=True,
                        buttons=[],
                        controls=[],
                        **self.proof,
                    ),
                    1,
                ),
            )


def dispatch(host, raw, stamp):
    r = parse51(raw)
    if r["start"] <= ipc._watermark or r["tag"] in ipc._tags:
        return False
    ipc._tags.append(r["tag"])
    ipc._watermark = r["start"]
    if r["op"] == "check_photo":
        check_photo(r)
        return False
    if r["op"] not in ("open", "open_photo", "chat") or r["owner"] != r["tag"] or r["rev"]:
        reply(r, "stop:lease")
        return False
    if ipc._busy(host) or host.touch.read()[2] or ("run" in r and not ipc.controls(r["run"])):
        reply(r, "stop:busy")
        return False
    if r["op"] == "chat":
        if r["app"] != "minicpm_go" or not ipc.controls(r.get("run")):
            reply(r, "stop:lease")
            return False
        return ipc.return_chat(host, r)
    import session

    key = r["app"]
    verify = session.verified_port if key in ("settings", "photos") else session.verified
    if (
        key not in session.SDK_PAGES
        or key not in host.index
        or not session.sdk_ready(key)
        or not verify(key)
        or (key not in ("photos", "settings", "benchmark") and not host.index[key].get("managed"))
    ):
        reply(r, "stop:application")
        return False
    if r["op"] == "open_photo":
        sdk = photos()
        try:
            host.flow = PhotoView(r["node"], r, stamp)
        except sdk.PhotoError as error:
            reply(r, "stop:" + str(error))
            return False
        ipc.release()
    else:
        host.flow = Live(r, stamp)
    host.queued = "@sequence"
    return True


def _scan(name, data):
    """Use Rust node order, including untrusted entries, for mask offsets.

    Rust writes LF delimiters. str.splitlines() would turn a U+2028 in a
    dynamic label into an extra node, shifting every subsequent mask bit.
    Only approved static strings may leave this function.
    """
    result = {}
    title = ""
    bits = 0
    meta = {}
    positions = {}
    rows = []
    occupied = set()
    overlap = set()
    headers = 0
    lines = data.removesuffix("\n").split("\n") if data else []
    if len(lines) > 64:
        raise ValueError("incomplete control tree")
    for index, line in enumerate(lines):
        role, x, y, on, label = line.split(" ", 4)
        if (
            on not in ("0", "1")
            or not x.isascii()
            or not x.isdecimal()
            or not y.isascii()
            or not y.isdecimal()
        ):
            raise ValueError("invalid control tree")
        x, y = int(x), int(y)
        if not 0 <= x < 640 or not 0 <= y < 480:
            continue
        if role == "header":
            headers += 1
            if headers > 1:
                raise ValueError("ambiguous page")
            if name == "photos":
                # Never return the count embedded in the gallery header.
                title = "相册"
            elif (
                label in (_SETTINGS | {"设置"} if name == "settings" else _STATIC)
                or name == "desktop_monitor"
                and label == "选择设备"
            ):
                title = label
                bits |= 1 << index
            continue
        if (x, y) in occupied:
            overlap.add((x, y))
        occupied.add((x, y))
        if name == "photos":
            if (
                role != "button"
                or label not in ("最新优先", "最早优先")
                or not (448 <= x < 624 and 16 <= y < 80)
            ):
                continue
            meta["sort"] = label
        elif name in _SELECTORS:
            if role != "button" or label not in _SELECTORS[name]:
                continue
            if name == "scan_qrcode" and title != "本地扫描":
                continue
        elif name in _RESOLUTION:
            if role != "resolution" or label not in (
                "640 × 480",
                "1280 × 720",
                "1920 × 1080",
                "2560 × 1440",
            ):
                continue
            meta["resolution"] = label
            label = "切换视频尺寸"
        elif name == "settings":
            if role != "tile" or label not in _SETTINGS:
                continue
        elif name in _STUDIO:
            if role == "button" and label.endswith("  ›") and label[:-3] in _OPTIONS:
                meta["mode"] = label[:-3]
                label = "选择模式"
            elif not (role == "option" and title == "选择模式" and label in _OPTIONS):
                continue
        elif name in _MENU:
            if role == "index" and re.fullmatch(r"[1-9][0-9]{0,3} / [1-9][0-9]{0,3}", label):
                if "position" in meta or int(label.split()[0]) > int(label.split()[2]):
                    raise ValueError("ambiguous page index")
                meta["position"] = label
                bits |= 1 << index
                continue
            if not (
                role == "menu"
                and label == _MENU[name]
                or role == "button"
                and label in ("上一页", "下一页")
            ):
                continue
        elif name.startswith("thermal") or name == "tof_camera":
            if role != "button" or label not in ("定格", "恢复", "查看模拟样图"):
                continue
        elif role != "button" or label not in (_TABS if name == "benchmark" else _SAFE):
            continue
        rows.append((label, x, y))
        if len(rows) > _MAX_CONTROLS:
            raise ValueError("too many controls")
        if label in result:
            result[label] = None
        else:
            result[label] = (
                x,
                y,
                on == "1"
                and (
                    role == "option"
                    or name in ("scan_qrcode", "http_file_browser")
                    or name == "benchmark"
                    and label != "切换模式"
                ),
            )
            positions[label] = index
    if "position" in meta:
        now, last = map(int, meta["position"].split(" / "))
        if now <= 1:
            result.pop("上一页", None)
        if now >= last:
            result.pop("下一页", None)
    elif name in _MENU:
        # Without a verified page index a dynamic string such as 下一页
        # in a live sheet is not evidence of a navigation control.
        result.pop("上一页", None)
        result.pop("下一页", None)
    items = {k: v for k, v in result.items() if v is not None and v[:2] not in overlap}
    for k in items:
        bits |= 1 << positions[k]
    for field, key in (
        ("sort", meta.get("sort")),
        ("resolution", "切换视频尺寸"),
        ("mode", "选择模式"),
    ):
        if key not in items:
            meta.pop(field, None)
    # "on" is also used as a cosmetic accent by the SDK. Only explicit
    # mutually exclusive groups above are selections. Keep selected names
    # in legacy buttons, while suppressing redundant taps in every form.
    controls = [[k, x, y, int(k in items and not items[k][2])] for k, x, y in rows]
    return title, items, bits, meta, controls


def _describe(name, data):
    return _scan(name, data)[:4]


def _safe_rows(name, data):
    return _describe(name, data)[:2]


def _target(node, frame):
    """Resolve a selector against the same admitted nodes as a label tap.

    Coordinates are a hint only. Never deliver the caller's coordinates.
    Disabled and ambiguous nodes participate in the distance check.
    """
    obs, items = frame
    controls = obs.get("controls", ())
    if _ID.fullmatch(node):
        index = int(node[1:]) - 1
        if index >= len(controls):
            return None
        label, x, y, enabled = controls[index]
    elif point := _POINT.fullmatch(node):
        a, b = map(int, point.groups())
        if not (0 <= a < 640 and 0 <= b < 480):
            return None
        near = [row for row in controls if (row[1] - a) ** 2 + (row[2] - b) ** 2 <= _RADIUS**2]
        if len(near) != 1:
            return None
        label, x, y, enabled = near[0]
    else:
        if node not in items:
            return None
        x, y, selected = items[node]
        label, enabled = node, not selected
        if controls and [label, x, y, 1] not in controls:
            return None
    if not enabled or items.get(label) != (x, y, False):
        return None
    return label, x, y


def _semantic(obs):
    # Layout changes invalidate old coordinates. They are not proof that a
    # command succeeded. Never use local hardware readings as such proof.
    return (
        obs["title"],
        frozenset(obs["buttons"]),
        frozenset(obs.get("selected", ())),
        obs.get("position"),
        obs.get("sort"),
        obs.get("mode"),
        obs.get("resolution"),
    )


def _changed(old, new, action):
    if _semantic(old) == _semantic(new):
        return False
    if not action:
        return True
    app = new["app"]
    if app == "settings":
        return new["title"] == action
    if app == "benchmark" or app in ("scan_qrcode", "http_file_browser"):
        selected = new.get("selected", [])
        if action == "切换模式":
            return len(selected) == 1 and selected != old.get("selected")
        return selected == [action]
    if action in _PAUSE:
        return bool(_RESUME.intersection(new["buttons"]))
    if action in _RESUME:
        return bool(_PAUSE.intersection(new["buttons"]))
    if action == "选择模式":
        return new["title"] == "选择模式"
    if app in _STUDIO:
        return new.get("mode") == action
    if action in ("上一页", "下一页"):
        if not old.get("position") or not new.get("position"):
            return False
        a, total = old["position"].split(" / ")
        b, remaining = new["position"].split(" / ")
        return total == remaining and int(b) - int(a) == (1 if action == "下一页" else -1)
    if action == "切换视频尺寸":
        return bool(new.get("resolution")) and new["resolution"] != old.get("resolution")
    if app == "photos":
        return bool(new.get("sort")) and new["sort"] != old.get("sort")
    if app in ("mouse", "desktop_monitor"):
        return action not in new["buttons"] and any(k in new["buttons"] for k in _SELECTORS[app])
    if action in ("切换到设备坐标", "切换到镜头坐标"):
        return ("切换到镜头坐标" if action == "切换到设备坐标" else "切换到设备坐标") in new[
            "buttons"
        ]
    return action not in new["buttons"] and bool(new["title"] or new["buttons"])


def _receipt(obs, revision):
    if not 0 < revision < 1000:
        raise ValueError("expired frame")
    payload = json.dumps(dict(obs, rev=revision), ensure_ascii=False, separators=(",", ":"))
    # It will be JSON-encoded again as the only facts[] string. Leave room
    # for tag/status/trace; the native reader rejects files >= 4096 bytes.
    if len(json.dumps(payload, ensure_ascii=False).encode("utf8")) > 3900:
        raise ValueError("oversized frame")
    return payload


class Live:
    interactive51 = True

    def __init__(self, r, stamp):
        self.start = time.monotonic()
        self.name = r["app"]
        self.owner = r["owner"]
        self.run = r.get("run")
        self.stamp = stamp
        self.pending = r
        self.last = r["start"]
        self.active = True
        self.until = self.start + (38.0 if self.run else 22.0)
        self.waiting_frame = False
        self.page = None
        self.rev = 0
        self.before = None
        self.action = None
        self.next_poll = 0.0
        self.seen = {r["tag"]}
        self.image = None
        self.bits = 0

    def ticket(self):
        # Only the child may acknowledge the open after it has shown a frame.
        self.pending = None
        return bytes.fromhex(self.owner)

    @classmethod
    def join(cls, name, owner):
        stamp = ipc._current()
        r = parse51(ipc._read(stamp))
        if r["owner"] != owner or r["tag"] != owner or r["app"] != name or r["op"] != "open":
            raise ValueError("owner changed")
        return cls(r, stamp)

    def current(self, offset=0):
        return "" if offset else self.name

    def detach(self):
        self.active = False
        self._clear_image()
        if self.page is not None and self.page.handle:
            self.page.lib.pd_watch51(self.page.handle, 0)

    def cancel(self, reason):
        if not self.active:
            return
        self.detach()
        if reason == "touch":
            ipc.release()
        elif self.page is not None:
            self.page.result = "home"
        if self.pending:
            reply(self.pending, "stop:" + reason)
            self.pending = None

    def alive(self):
        if time.monotonic() >= self.until:
            self.cancel("timeout")
        return self.active

    def advance(self, host):
        if (
            not self.alive()
            or host.ending
            or host.error
            or host.touch.read()[2]
            or ipc._current() != self.stamp
        ):
            self.cancel("cancelled")
            return False
        host.wait_lift = False
        # The normal launcher, system/child lifecycle and device hand-off still apply.
        ipc.release()
        host.choose(self.name)
        self._clear_image()
        stamp = ipc._current()
        if not stamp:
            return False
        r = parse51(ipc._read(stamp))
        if r["owner"] != self.owner or self.run != r.get("run"):
            return False
        ipc._consumed = stamp
        ipc._watermark = max(ipc._watermark, r["start"])
        if r["op"] == "chat" and self.active:
            ipc.return_chat(host, r)
        elif (
            r["op"] in ("home", "back")
            and self.active
            and not (
                host.ending
                or host.error
                or host.queued
                or host.current
                or host.ui.settings
                or host.touch.read()[2]
            )
        ):
            if self.run:
                ipc.hold(self.run)
            reply(r, "done", "home")
        elif r["op"] != "release":
            reply(r, "stop:closed")
        return False

    def attach(self, page):
        self.page = page
        if page.name != self.name:
            raise ValueError("different app")
        page.lib.pd_watch51.argtypes = [C.c_void_p, C.c_int]
        page.lib.pd_watch51.restype = None
        page.lib.pd_tree51.argtypes = [C.c_void_p, C.POINTER(C.c_void_p)]
        page.lib.pd_tree51.restype = C.c_size_t
        page.lib.pd_watch51(page.handle, 1)

    def enter(self, page):
        self.attach(page)
        return page.frame()

    def shown(self, name):
        if self.name != name:
            raise ValueError("different window")
        self.rendered()

    def snapshot(self):
        page = self.page
        p = C.c_void_p()
        size = page.lib.pd_tree51(page.handle, C.byref(p))
        if size > 3900 or (size and not p.value) or page.errors or page.result or not page.handle:
            raise ValueError("bad frame")
        tree = C.string_at(p, size).decode("utf8") if size else ""
        title, items, self.bits, meta, controls = _scan(self.name, tree)
        obs = {
            "app": self.name,
            "title": title,
            "buttons": list(items),
            "controls": controls,
            **meta,
        }
        active = [k for k, (_, _, on) in items.items() if on]
        if len(active) > 1:
            raise ValueError("ambiguous selection")
        if active:
            obs["selected"] = active
        # A benchmark history/details view is not the public selector.
        # In particular, never send full Settings pixels with the local level.
        if (
            self.name == "benchmark"
            and title == "性能测试"
            and items.keys() == _TABS
            and len(active) == 1
            and len(controls) == 6
            and len(tree.split("\n")) == 10
            and "button 535 47 0 测试历史\n" in tree
            and tree.endswith("button 520 430 1 开始测试\n")
        ):
            obs["image"] = "full"
        elif self.bits and hasattr(page.lib, "pd_mask52"):
            obs["image"] = "masked"
        if self.name == "mouse" and len(items) == 1:
            obs["speed"] = next(iter(items))
        if self.name == "imu_ahrs":
            if "切换到设备坐标" in items:
                obs["axes"] = "镜头"
            elif "切换到镜头坐标" in items:
                obs["axes"] = "设备"
        if items.keys() & _PAUSE:
            obs["paused"] = False
        elif items.keys() & _RESUME:
            obs["paused"] = True
        if self.name == "camera":
            obs["preview"] = bool(
                type(page.frames) is int
                and page.frames >= 3
                and page.media_count >= 3
                and not page.errors
                and page.adapter.frame is not None
                and not page.adapter.paused
            )
        if title == "显示" and self.name == "settings" and page._display_level is not None:
            import sdk_controls

            obs["local"] = str(sdk_controls.enter_display(page)) + "%"
        return obs, items

    def rendered(self):
        if not self.active:
            return
        try:
            obs, items = self.snapshot()
            fingerprint = (obs, items)
            previous = self.before
            changed = fingerprint != previous
            if changed:
                self.rev += 1
            self.before = fingerprint
            if self.pending:
                p = self.pending
                if ipc._current() != self.stamp:
                    self.cancel("withdrawn")
                    return
                if p["op"] == "open":
                    # A Rust preview draws its header before the dual-buffer
                    # detector has returned a frame. It ignores taps until then.
                    adapter = getattr(self.page, "adapter", None)
                    # The first render even precedes Event::Tick, at which
                    # point the adapter has not selected a method yet.
                    warming = (
                        "暂停" in items
                        and hasattr(adapter, "_method")
                        and getattr(adapter, "_frame", False) is None
                        and not getattr(adapter, "error", None)
                    )
                    if self.name == "camera":
                        warming = not obs.get("preview")
                    incomplete = not items and not obs.get("position")
                    if (warming or incomplete) and time.monotonic() - self.start < 3.6:
                        self.waiting_frame = True
                        return
                    self.waiting_frame = False
                    if warming:
                        self.cancel("no-preview")
                        return
                if p["op"] in ("tap", "back") and (
                    not changed or not previous or not _changed(previous[0], obs, self.action)
                ):
                    self.cancel("no-change")
                    return
                if p["op"] == "brightness":
                    if obs.get("title") != "显示" or obs.get("local") != p["node"] + "%":
                        self.cancel("brightness")
                        return
                    if not changed:
                        self.rev += 1
                    obs = dict(obs, verifiedLevel=True)
                reply(p, "done", _receipt(obs, self.rev))
                self.pending = None
                self.action = None
                self.until = time.monotonic() + (38.0 if self.run else 23.0)
        except (OSError, ValueError, RuntimeError, AttributeError):
            self.cancel("render")

    def _clear_image(self):
        if self.image:
            try:
                os.unlink(self.image)
            except OSError:
                pass
            self.image = None

    def pixels(self):
        if not self.bits:
            return None
        dst = C.create_string_buffer(640 * 480 * 3)
        mask = self.page.lib.pd_mask52
        mask.argtypes = [C.c_void_p, C.c_uint64, C.c_void_p, C.c_size_t]
        mask.restype = C.c_int
        if mask(self.page.handle, self.bits, dst, len(dst)) != 1:
            return None
        return dst.raw

    def screenshot(self, p):
        kind = self.before[0].get("image")
        raw = self.page.frame() if kind == "full" else self.pixels() if kind == "masked" else None
        if not raw:
            self.cancel("private")
            return
        if self.before != self.snapshot() or ipc._current() != self.stamp:
            self.cancel("withdrawn")
            return
        import pwd
        from PIL import Image

        image = os.path.join(_WATCH, "view-" + p["tag"])
        fd = os.open(image, os.O_WRONLY | os.O_NOFOLLOW | os.O_CREAT | os.O_EXCL, 0o600)
        self.image = image  # clean up only paths created by this lease
        with os.fdopen(fd, "wb") as f:
            Image.frombytes("RGB", (640, 480), raw).save(f, "JPEG", quality=78)
            f.flush()
            os.fchown(fd, 0, pwd.getpwnam("minicpm-go").pw_gid)
            os.fchmod(fd, 0o640)
        self.rendered()

    def tick(self, page, down):
        if not self.active:
            return
        if down:
            self.cancel("touch")
            return
        now = time.monotonic()
        if not self.alive() or now < self.next_poll:
            return
        self.next_poll = now + 0.042
        if self.waiting_frame and now - self.start >= 3.6:
            self.rendered()
            return
        stamp = ipc._current()
        if not stamp or stamp == self.stamp:
            if not stamp:
                self._clear_image()
            return
        try:
            r = parse51(ipc._read(stamp))
            self._clear_image()
            self.stamp = stamp
            if r["op"] == "check_photo" and not self.pending:
                check_photo(r)
                self.until = time.monotonic() + (38.0 if self.run else 23.0)
                return
            if (
                page is not self.page
                or self.pending
                or r["tag"] in self.seen
                or r["owner"] != self.owner
                or r["app"] != self.name
                or r.get("run") != self.run
                or r["start"] <= self.last
                or len(self.seen) > 64
                or page.press
            ):
                self.cancel("lease")
                return
            self.seen.add(r["tag"])
            self.pending = r
            self.action = None
            self.last = r["start"]
            op = r["op"]
            if op == "inspect":
                self.rendered()
                return
            if op in ("home", "chat"):
                page.result = "home"
                return
            if not self.before or r["rev"] != self.rev or self.before != self.snapshot():
                self.pending = None
                reply(r, "stale")
                return
            if ipc._current() != self.stamp:
                self.cancel("withdrawn")
                return
            if op == "screenshot":
                self.screenshot(r)
                return
            if op == "brightness":
                import sdk_controls

                obs = self.before[0]
                if obs.get("title") != "显示" or not obs.get("local"):
                    self.cancel("target")
                    return
                target = int(r["node"])
                verify = obs["local"] == r["node"] + "%"
                action = sdk_controls.verify_brightness if verify else sdk_controls.set_brightness
                if action(page, target) != target:
                    self.cancel("brightness")
                    return
                if not page.dirty:
                    self.rendered()
                return
            if op == "release" and self.name != "benchmark":
                self.detach()
                self.pending = None
                ipc.release()
                reply(r, "done", _receipt(dict(self.before[0], released=True), self.rev))
                return
            if op == "shutter":
                sdk = photos()
                self.pending = None
                self.until = time.monotonic() + (38.0 if self.run else 23.0)
                try:
                    proof = sdk.shutter(page, r["node"])
                    self.rev += 1
                    if ipc._current() == stamp:
                        reply(r, "done", _receipt(dict(self.before[0], **proof), self.rev))
                except sdk.PhotoError as error:
                    if ipc._current() == stamp:
                        reply(r, "stop:" + str(error))
                return
            if op == "back":
                page.back()
            elif op == "tap" and (resolved := _target(r["node"], self.before)):
                self.action, x, y = resolved
                page.touch(x, y, True)
                page.touch(x, y, False)
            else:
                self.cancel("target")
                return
            if not page.dirty and not page.result:
                self.cancel("no-change")
        except (OSError, RuntimeError, TypeError, KeyError, ValueError, AttributeError):
            self.cancel("invalid")
