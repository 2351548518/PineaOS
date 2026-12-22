"""Offline acceptance data and receipt verifier. Never imported by the Agent.

Only case["goal"] is user input. Neither expected app IDs nor the evaluator
are prompt data. This module has no desktop, network, file or subprocess API.
"""

import json
import re


_GOALS = {
    "app_store": "帮我打开应用商店，看看已安装的应用列表，再退回商店首页，最后回桌面。",
    "benchmark": "我想确认跑分页面能选 NPU。只切到 NPU 看看，随后还原原来的选项，回桌面。",
    "camera": "相机取景能暂停吗？帮我实际暂停一下再恢复预览，回桌面就行。",
    "classifier": "打开 AI 分类器，让识别先歇一会儿，再让它继续工作，最后回桌面。",
    "desktop_monitor": "帮我看看桌面监视器的设备选择页，切回来继续看本机，然后回桌面。",
    "detector": "把 AI 检测器的实时画面暂停一下，确认能接着检测后回桌面。",
    "face_emotion": "进表情识别，试一下暂停再恢复识别。做完回桌面。",
    "face_landmarks": "人脸关键点的画面先帮我暂停，随后恢复实时显示再回桌面。",
    "face_recognizer": "人脸识别只试实时预览。让画面暂停后恢复，再回到桌面。",
    "face_tracking": "帮我给人脸跟踪的预览做个暂停和恢复测试，结束回桌面。",
    "find_blobs": "打开色块识别，把检测暂停一下再继续，最后帮我回桌面。",
    "gesture_classifier": "我想试试手势分类能不能暂停。实际暂停一次，恢复分类以后回桌面。",
    "hand_landmarks": "帮我在手部关键点里暂停预览，然后重新显示实时画面，再回桌面。",
    "http_file_browser": "文件共享里先试选一个不同的范围，选完改回原来的。只调选择，最后回桌面。",
    "human_pose": "帮我让人体姿态的实时检测暂停一下，恢复正常后回桌面。",
    "human_pose_classifier": "测试下人体姿态分类的暂停和继续，确认恢复了再回到桌面。",
    "image_generation": "我想看看灵感画室有哪些创作模式，打开模式列表看一眼，保留原模式退回画室，再回桌面。",
    "imu_ahrs": "把姿态解算的显示暂停一次，恢复显示后回到桌面。",
    "line_tracking": "巡线画面帮我暂停一次再恢复，只试预览，做完回桌面。",
    "local_chat": "进随身问答看看能选哪些模式，保留现有选择退回聊天首页，然后回桌面。",
    "local_vlm": "帮我看看本地视觉的模式列表，原模式保留，关掉列表再回桌面。",
    "maixhub": "MaixHub 的首页帮我往后翻一页看一下，再翻回原来那页，最后回桌面。",
    "map_ocr_cam2": "我只想看看文档识别提供的模式。展开列表看完退到原页，再回桌面。",
    "map_omni_cam2": "打开实时对话，只浏览一下模式菜单，保留当前模式退回原页，最后回桌面。",
    "map_vision_cam2": "视觉问答里帮我打开模式列表看看，保持现有选择退回去，再回桌面。",
    "map_voxcpm_cam2": "语音合成能选哪些模式？请打开选择页看一下，保留原来的模式退出选择页，回桌面。",
    "modelbest_update": "去面壁更新看一下版本记录，只浏览记录，退回更新首页再回桌面。",
    "mono_depth_estimation": "帮我把单目深度的实时显示暂停一下再继续，做完回到桌面。",
    "mouse": "把触控板里能选的速度都试着切一遍，改回最初的速度再回桌面。只调速度。",
    "ocr": "文字识别的取景先帮我暂停，接着恢复识别，最后回桌面。",
    "photos": "相册里只试排序，把现在的顺序反过来，再恢复原来的排序，回到桌面就好。",
    "picoclaw": "我想看看 PicoClaw 的常用问题。打开列表浏览一下，退回它的主页再回桌面。",
    "rtmp_live": "帮我在 RTMP 直播的准备页试遍可选的视频尺寸，最后复原到初始尺寸。只调尺寸，然后回桌面。",
    "rtsp_stream": "RTSP 推流里只看看分辨率，把视频尺寸循环切一遍，回到刚打开时的尺寸再回桌面。",
    "scan_qrcode": "扫码器里选个跟当前不同的码制，再还原原来的选择。只试选择，最后回桌面。",
    "self_learn_classifier": "打开自学习分类，把预览暂停后再恢复，最后回桌面。",
    "self_learn_tracker": "自学习跟踪的画面可以先暂停再继续吗？请实际试一次，然后回桌面。",
    "settings": "帮我打开设置里的显示页看看，保持原来的亮度，退回设置首页再回桌面。",
    "speech": "语音识别里面有哪几种模式？只打开选择列表看看，保留原模式返回首页，再回桌面。",
    "thermal_camera": "热成像 32 只用模拟样图试一下定格，再恢复显示，做完回桌面。",
    "thermal160_camera": "帮我在热成像 160 里用模拟样图试试定格和恢复，结束后回桌面。",
    "thermal256_camera": "用热成像 256 自带的模拟样图定格一次，恢复画面再回桌面。",
    "thermal256_night_vision": "夜视融合只用模拟样图，把画面定格一下再恢复，然后回桌面。",
    "tof_camera": "打开深度测距，用模拟样图试下画面定格，恢复之后回桌面。",
    "tracker_counter": "帮我在跟踪计数里暂停一下检测再恢复，最后回桌面。",
    "usb_hand_ctrl": "手势触控只测试预览，帮我暂停画面再恢复，做完回桌面。",
    "usb_pose_mario": "我想在体感按键里试试画面暂停和恢复，只操作预览，最后回桌面。",
    "webrtc_stream": "WebRTC 视频准备页有哪些视频尺寸？请只循环切一遍，恢复最初那档后回桌面。",
    "yolo11_seg": "试试实例分割的实时画面，先暂停再让它继续分割，结束回桌面。",
    "yolo_obb": "打开旋转目标检测，暂停一下检测画面，恢复之后帮我回到桌面。",
    "yoloworld": "只试 YOLO-World 的预览，先暂停再恢复显示，确认好了就回桌面。",
}

# A predicate is evaluated only by the scorer, against the actual initial
# observation. Both alternatives are plausible and the reference is retained
# separately from the natural utterance. No answer is sent with the goal.
_BRANCH = {
    "branch_1": (
        ("benchmark", "settings", "photos"),
        "selected",
        "CPU",
        "打开跑分，记住最初选中的项目，试选 NPU 后再还原。"
        "如果最初选的是 CPU，就去设置看一下显示页再退回设置首页，否则去相册把排序反过来再复原。做完回桌面。",
    ),
    "branch_2": (
        ("photos", "desktop_monitor", "imu_ahrs"),
        "sort",
        "最新优先",
        "去相册看一眼初始排序，换个排序再恢复。"
        "如果原本是最新优先，就去桌面监视器看看设备选择页再切回本机，否则到姿态解算暂停并恢复显示。最后回桌面。",
    ),
    "branch_3": (
        ("local_chat", "maixhub", "app_store"),
        "mode",
        "本机助手",
        "打开随身问答，看看模式列表里当前选的是哪种，保留原模式退回去。"
        "如果当前选的是本机助手，就去 MaixHub 往后翻一页再翻回来，否则去应用商店看看已安装列表再退回商店首页。结束回桌面。",
    ),
}
CASES = tuple(dict(id=k, app=k, apps=(k,), goal=v) for k, v in _GOALS.items()) + tuple(
    dict(id=k, app=apps[0], apps=apps, goal=goal) for k, (apps, _, _, goal) in _BRANCH.items()
)
BY_ID = {c["id"]: c for c in CASES}

_MODES = frozenset(
    (
        "image_generation",
        "local_chat",
        "local_vlm",
        "map_ocr_cam2",
        "map_omni_cam2",
        "map_vision_cam2",
        "map_voxcpm_cam2",
        "speech",
    )
)
_DETAIL = {
    "settings": "显示",
    "app_store": "已安装",
    "picoclaw": "常用问题",
    "modelbest_update": "版本记录",
}
_SAMPLES = frozenset(
    (
        "thermal_camera",
        "thermal160_camera",
        "thermal256_camera",
        "thermal256_night_vision",
        "tof_camera",
    )
)
_PREVIEW = frozenset(("face_recognizer", "face_tracking", "usb_hand_ctrl", "usb_pose_mario"))
_STREAM = frozenset(("rtmp_live", "rtsp_stream", "webrtc_stream"))
_SELECT = frozenset(("benchmark", "scan_qrcode", "http_file_browser"))
_SIZES = ("640 × 480", "1280 × 720", "1920 × 1080", "2560 × 1440")
_OPS = {
    "open_app": "open",
    "read_screen": "inspect",
    "tap_control": "tap",
    "screen_back": "back",
    "return_home": "home",
}


class Reject(Exception):
    pass


def _check(condition, reason):
    if not condition:
        raise Reject(reason)


def _entry(event):
    """Adapters may supply a normalized event or a copied local IPC reply."""
    _check(isinstance(event, dict), "bad-event")
    op = event.get("op") or event.get("tool") or event.get("name")
    op = _OPS.get(op, op)
    value = event.get("obs", event.get("view", event.get("result")))
    if value is None and "facts" in event:
        _check(isinstance(event["facts"], list) and len(event["facts"]) == 1, "missing-facts")
        value = event["facts"][0]
    if isinstance(value, str) and value != "home":
        value = json.loads(value)
    node = event.get("node", event.get("label", ""))
    status = event.get("status", event.get("state"))
    return op, node, value, status


def _validate_view(obs, name):
    _check(isinstance(obs, dict) and obs.get("app") == name, "wrong-app")
    _check(type(obs.get("rev")) is int and 0 < obs["rev"] < 1000, "no-revision")
    buttons = obs.get("buttons")
    _check(
        isinstance(buttons, list)
        and len(buttons) <= 64
        and all(isinstance(v, str) and v for v in buttons)
        and len(set(buttons)) == len(buttons),
        "bad-controls",
    )
    selected = obs.get("selected", [])
    _check(
        isinstance(selected, list)
        and len(selected) <= 1
        and all(isinstance(s, str) and s for s in selected),
        "bad-selection",
    )
    if "controls" in obs:
        controls = obs["controls"]
        _check(isinstance(controls, list) and len(controls) <= 24, "bad-controls")
        labels = {}
        for entry in controls:
            _check(isinstance(entry, (list, tuple)) and len(entry) == 4, "bad-control")
            label, x, y, enabled = entry
            _check(
                isinstance(label, str)
                and label
                and type(x) is int
                and type(y) is int
                and 0 <= x < 640
                and 0 <= y < 480
                and enabled in (0, 1),
                "bad-control",
            )
            _check(label not in labels or not enabled and not labels[label], "ambiguous-control")
            labels[label] = bool(enabled)
        # Some hosts retain selected controls in buttons for v52 clients.
        # Neither variant is authority to click a disabled entry.
        enabled_labels = {k for k, enabled in labels.items() if enabled}
        _check(
            set(buttons) - set(selected) == enabled_labels and not set(selected) & enabled_labels,
            "inconsistent-controls",
        )
    if "paused" in obs:
        _check(type(obs["paused"]) is bool, "bad-pause-state")
        resume = {"继续", "继续显示", "继续预览", "继续识别", "继续检测", "恢复"}
        _check(obs["paused"] == bool(resume.intersection(buttons)), "wrong-pause-state")
    if "speed" in obs:
        _check(name == "mouse" and buttons == [obs["speed"]], "wrong-speed")


def _target(obs, node):
    """Interpret observed selectors only. Never put selectors into a goal."""
    controls = obs.get("controls", [])
    if re.fullmatch(r"#[1-9][0-9]?", node):
        index = int(node[1:]) - 1
        _check(index < len(controls), "unknown-control")
        label, _, _, enabled = controls[index]
        _check(enabled, "disabled-control")
    elif re.fullmatch(r"@(?:0|[1-9][0-9]{0,2}),(?:0|[1-9][0-9]{0,2})", node):
        x, y = map(int, node[1:].split(","))
        _check(x < 640 and y < 480, "outside-window")
        candidates = [r for r in controls if (r[1] - x) ** 2 + (r[2] - y) ** 2 <= 12**2]
        _check(len(candidates) == 1 and candidates[0][3], "ambiguous-control")
        label = candidates[0][0]
    else:
        label = node
    _check(
        label not in obs.get("selected", []) and label in obs["buttons"] and label != "back",
        "control-not-enabled",
    )
    if "controls" in obs:
        _check(sum(1 for r in controls if r[0] == label and r[3]) == 1, "disabled-control")
    return label


def _choice(obs):
    selected = obs.get("selected", [])
    _check(len(selected) == 1, "missing-selection")
    return selected[0]


def _position(obs):
    hit = re.fullmatch(r"(\d+) / (\d+)", obs.get("position", ""))
    _check(hit is not None, "no-page-position")
    return tuple(map(int, hit.groups()))


def _verify_visit(name, changes, last):
    """Compare independently observed states, never free-form model claims."""
    _check(changes, "open-only")
    labels = [a for a, _, _ in changes]
    orig = changes[0][1]
    after = changes[0][2]
    main = orig["buttons"]
    if name in _MODES:
        _check(labels == ["选择模式", "back"] and after.get("title") == "选择模式", "no-mode-list")
        _check(
            orig.get("mode")
            and _choice(after) == orig["mode"] == last.get("mode")
            and "选择模式" in last["buttons"]
            and len(set(after["buttons"]) | set(after.get("selected", []))) >= 2,
            "mode-not-restored",
        )
    elif name in _DETAIL:
        item = _DETAIL[name]
        _check(
            labels == [item, "back"] and item not in after["buttons"] and item in last["buttons"],
            "detail-not-restored",
        )
        if name == "settings":
            _check(
                after.get("title") == "显示" and last.get("title") == "设置", "wrong-settings-page"
            )
    elif name == "desktop_monitor":
        _check(
            labels in (["切换设备", "返回本机"], ["切换设备", "back"])
            and after.get("title") == "选择设备"
            and "返回本机" in after["buttons"]
            and "切换设备" in last["buttons"],
            "monitor-not-restored",
        )
    elif name == "maixhub":
        a, total = _position(orig)
        _check(
            labels == ["下一页", "上一页"]
            and total > a >= 1
            and _position(after) == (a + 1, total)
            and _position(last) == (a, total),
            "wrong-page",
        )
    elif name == "benchmark":
        # The tabs and the cycle button are both valid ways to select a mode.
        # Judge actual highlighted states, never require a particular route.
        observed = [_choice(orig)] + [_choice(post) for _, _, post in changes]
        _check(
            "NPU" in observed[1:-1] and _choice(last) == observed[0] == observed[-1],
            "wrong-benchmark-selection",
        )
        for label, pre, post in changes:
            _check(
                _choice(pre) != _choice(post) and label in ("切换模式", _choice(post)),
                "wrong-benchmark-selection",
            )
    elif name in _SELECT:
        first = _choice(orig)
        _check(
            len(changes) == 2
            and labels[0] != first
            and labels[1] == first
            and _choice(after) == labels[0]
            and _choice(last) == first,
            "selection-not-restored",
        )
    elif name in _STREAM:
        expected = _SIZES[1:] if name == "webrtc_stream" else _SIZES
        sizes = [s.get("resolution") for _, s, _ in changes]
        _check(
            len(changes) == len(expected)
            and set(sizes) == set(expected)
            and labels == ["切换视频尺寸"] * len(expected)
            and [s.get("resolution") for _, _, s in changes] == sizes[1:] + sizes[:1]
            and last.get("resolution") == sizes[0],
            "resolution-not-restored",
        )
    elif name in ("mouse", "photos"):
        values = {"标准", "慢速", "快速"} if name == "mouse" else {"最新优先", "最早优先"}
        _check(
            set(labels) == values
            and len(labels) == len(values)
            and all(
                pre["buttons"] == [a] and post["buttons"] == [b]
                for (a, pre, post), b in zip(changes, labels[1:] + labels[:1])
            )
            and last["buttons"] == main,
            "cycle-not-restored",
        )
        if name == "photos":
            _check(
                orig.get("sort") == labels[0] == last.get("sort")
                and after.get("sort") == labels[1],
                "album-sort",
            )
    else:
        if name in _SAMPLES:
            _check(labels[:1] == ["查看模拟样图"], "sample-required")
            changes = changes[1:]
            labels = labels[1:]
            pause, resume = "定格", "恢复"
        elif name == "imu_ahrs":
            pause, resume = "暂停显示", "继续显示"
        else:
            pause, resume = "暂停", "继续预览" if name in _PREVIEW else "继续"
        _check(
            labels == [pause, resume]
            and resume in changes[0][2]["buttons"]
            and pause not in changes[0][2]["buttons"]
            and pause in last["buttons"]
            and resume not in last["buttons"],
            "pause-not-restored",
        )
    return orig


def score(case, events, final):
    """Consume ordered tool receipts independently of any generated summary.

    Each event is {op, node, obs, status}. obs is the post-operation observation
    or the literal 'home'. final is the real job row with state='done'. Supply
    home=True/False when an independent desktop check is available.
    """
    visited, current = [], None
    origins, changes = [], []
    actions = 0
    reason = "ok"
    try:
        if isinstance(case, str):
            case = BY_ID[case]
        data = BY_ID[case["id"]]
        _check(data == case, "wrong-case")
        _check(isinstance(final, dict) and final.get("state") == "done", "job-not-done")
        _check(final.get("home", True) is True, "desktop-not-confirmed")
        _check(isinstance(events, (list, tuple)) and 0 < len(events) <= 256, "no-receipts")
        stale = False
        tags = set()
        for event in events:
            op, node, obs, status = _entry(event)
            if "tag" in event:
                _check(event["tag"] and event["tag"] not in tags, "duplicate-receipt")
                tags.add(event["tag"])
            if "job" in event and "id" in final:
                _check(str(event["job"]) == str(final["id"]), "wrong-job")
            if status == "stale" and op in ("tap", "back") and current is not None:
                _check(not stale, "unresolved-stale")
                stale = True
                continue
            _check(status == "done", "unconfirmed-operation")
            _check(not stale or op == "inspect", "unresolved-stale")
            stale = False
            if op == "open":
                _check(current is None and isinstance(obs, dict), "overlapping-apps")
                name = obs.get("app")
                _check(name in data["apps"] and name not in visited, "unexpected-app")
                _check(visited or name == data["app"], "wrong-first-app")
                _validate_view(obs, name)
                _check(event.get("app", name) == name, "wrong-window")
                visited.append(name)
                current = obs
                changes = []
                continue
            _check(current is not None, "no-active-window")
            name = current["app"]
            if "app" in event:
                _check(event["app"] == name, "wrong-window")
            if obs == "home":
                _check(op in ("back", "home"), "unexpected-home")
                origins.append(_verify_visit(name, changes, current))
                current = None
                continue
            _check(op in ("inspect", "tap", "back"), "unexpected-operation")
            _validate_view(obs, name)
            _check(obs["rev"] >= current["rev"], "revision-regressed")
            if op == "inspect":
                _check(obs["rev"] > current["rev"] or current == obs, "unversioned-change")
                # Initial menus may load late. Once a selection is present,
                # reading the screen alone cannot change it.
                for field in ("selected", "mode", "sort", "speed", "resolution", "position"):
                    if current.get(field):
                        _check(obs.get(field) == current[field], "unexplained-change")
            else:
                _check(obs["rev"] > current["rev"], "unchanged-revision")
                if op == "tap":
                    node = _target(current, node)
                else:
                    node = "back"
                changes.append((node, current, obs))
                actions += 1
            current = obs
        _check(not stale and current is None and len(origins) == len(visited), "missing-home")
        if data["id"] in _BRANCH:
            apps, key, wanted, _ = _BRANCH[data["id"]]
            value = _choice(origins[0]) if key == "selected" else origins[0].get(key)
            _check(value, "missing-branch-evidence")
            _check(visited == [apps[0], apps[1] if value == wanted else apps[2]], "wrong-branch")
        else:
            _check(visited == [data["app"]], "incomplete-task")
    except Reject as exc:
        reason = str(exc)
    except (ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError):
        reason = "malformed-receipt"
    return dict(ok=reason == "ok", reason=reason, actions=actions, visited=visited)
