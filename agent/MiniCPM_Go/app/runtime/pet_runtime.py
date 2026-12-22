"""Device-local companion profile, awards, timer and precompiled sprite data.

The foreground Rust client owns controls, composition and touch handling.
All six companions share v53's profile and the desktop's skin preference.
"""

import json
import os
from pathlib import Path
import re
import struct
import tempfile
import time
import zlib

import background

ATLAS = Path(__file__).with_name("companion54.rgbz")
CAT, YUEXIN, NAIWA = 3, 4, 5
NAMES = ("榛果", "白露", "薄荷", "团子", "月薪喵", "奶娃")
_COUNT = len(NAMES)
POSES = (
    "idle",
    "tilt",
    "angry",
    "blink",
    "wink",
    "wave",
    "highfive",
    "hug",
    "heart",
    "shy",
    "stretch",
    "nod",
    "surprise",
    "dance",
    "busy",
    "talk",
    "nap",
    "wake",
    "done",
    "joy",
    "sleep",
    "eat",
    "error",
    "review",
    "play",
)
# Permanent medal IDs. Never reuse indices when changing categories.
ORDER = (
    "hand",
    "face",
    "pose",
    "smile",
    "hunt",
    "guess",
    "count",
    "color",
    "track",
    "depth",
    "segment",
    "super",
    "obb",
    "ocr",
    "qr",
    "barcode",
    "tag",
    "world",
    "memory",
    "cat",
    "qr_npu",
    "peek",
)
MEALS = {YUEXIN: "小鱼", NAIWA: "面包"}
CATCH_FOOD = 5
CATCH_ENERGY = 10


def _catch_hint(s, now):
    if s["rest"] > now:
        return "我在休息，醒了再玩吧"
    hungry = s["food"] < CATCH_FOOD
    tired = s["energy"] < CATCH_ENERGY
    if hungry and tired:
        return "又饿又累，吃饱再歇歇"
    if hungry:
        return "肚子饿啦，先喂我吧"
    if tired:
        return "有点累，歇会儿再玩吧"
    return ""


REACTIONS = (
    ("tilt", "歪头"),
    ("angry", "气鼓鼓"),
    ("wink", "眨单眼"),
    ("wave", "挥手"),
    ("heart", "比心"),
    ("dance", "跳舞"),
    ("stretch", "伸懒腰"),
    ("surprise", "惊喜"),
    ("shy", "害羞"),
    ("highfive", "击掌"),
    ("nod", "点头"),
    ("hug", "抱抱"),
    ("joy", "欢呼"),
    ("play", "玩耍"),
    ("nap", "打个盹"),
    ("eat", "开饭"),
)
REACTION_TITLES = {
    YUEXIN: {"stretch": "举爪", "joy": "吐舌", "play": "扑鱼", "nap": "趴平", "eat": "吃鱼"},
    NAIWA: {
        "heart": "送花",
        "joy": "比耶",
        "nap": "侧躺",
        "play": "抱球",
        "wink": "飞吻",
        "eat": "吃面包",
    },
}


def get_skin(path, default=0):
    """Read the tiny shared preference. The caller may supply a legacy fallback."""
    try:
        p = Path(path)
        if not p.is_symlink() and p.is_file() and p.stat().st_size <= 128:
            with p.open("rb") as f:
                data = json.loads(f.read(129))
            value = data.get("skin") if isinstance(data, dict) else None
            if type(value) is int and 0 <= value < _COUNT:
                return value
    except (OSError, ValueError, RecursionError):
        pass
    return default


def set_skin(path, skin):
    """Update only the selected species. Never overwrite parked Go progress."""
    if type(skin) is not int or not 0 <= skin < _COUNT:
        return False
    p = Path(path)
    tmp = None
    try:
        if p.is_symlink():
            return False
        with tempfile.NamedTemporaryFile(
            mode="w", dir=p.parent, prefix=".skin-", delete=False
        ) as f:
            tmp = Path(f.name)
            json.dump({"skin": skin}, f, separators=(",", ":"))
        os.replace(tmp, p)
        return True
    except OSError:
        if tmp:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
        return False


def sprite(skin, pose, night):
    """Read one compressed RGB frame, no GUI or imaging runtime on the board."""
    count = len(POSES) * len(NAMES)
    index = (count if night else 0) + skin * len(POSES) + POSES.index(pose)
    with ATLAS.open("rb") as stream:
        if stream.read(4) != b"PCA1":
            raise ValueError("宠物图集版本错误")
        stream.seek(4 + 8 * index)
        offset, size = struct.unpack("<II", stream.read(8))
        if not 1 <= size <= 77000:
            raise ValueError("宠物精灵数据长度无效")
        stream.seek(4 + 16 * count + offset)
        codec = zlib.decompressobj()
        raw = codec.decompress(stream.read(size), 160 * 160 * 3 + 1)
    if len(raw) != 160 * 160 * 3 or not codec.eof or codec.unused_data:
        raise ValueError("宠物表情资源不完整")
    return raw


class Pet:
    """Single board profile. Time advances lazily, so no daemon or timer is needed."""

    def __init__(self, path=None, clock=time.time):
        self.path = Path(path) if path is not None else None
        self.clock = clock
        now = int(clock())
        self.data = dict(
            skin=0,
            size=1,
            quiet=False,
            visible=True,
            overlay=False,
            exclusive=False,
            until=0,
            food=70,
            energy=85,
            xp=0,
            medals=0,
            rest=0,
            at=now,
            pat=0,
            record=0,
            treats=0,
            tasks=0,
            seen=-1,
            rounds=0,
            theme=0,
            focus_id=0,
            focus_sid=0,
            focus_due=0,
            focus_runs=0,
            desk_total=0,
        )
        if self.path:
            try:
                if (
                    self.path.is_file()
                    and not self.path.is_symlink()
                    and self.path.stat().st_size <= 4096
                ):
                    with self.path.open("rb") as stream:
                        raw = json.loads(stream.read(4096))
                    if isinstance(raw, dict):
                        for k, v in self.data.items():
                            new = raw.get(k)
                            lim = {
                                "skin": len(NAMES) - 1,
                                "size": 2,
                                "theme": 2,
                                "record": 10,
                                "energy": 100,
                                "food": 100,
                            }.get(k, 10**11)
                            if type(new) is type(v) and 0 <= new <= lim:
                                self.data[k] = new
            except (ValueError, OSError, RecursionError):
                pass  # Missing or partial settings must not block chat.
        self.selection = self.path.with_name("pet-skin.json") if self.path else None
        self._sync_skin()
        self.skin_failed = False
        self.notice = None
        self.last_touch = now
        self.status = "idle"
        self.write_failed = False

    def _sync_skin(self):
        if self.selection and not getattr(self, "skin_failed", False):
            self.data["skin"] = get_skin(self.selection, self.data["skin"])

    def _select_skin(self, skin):
        self.data["skin"] = skin
        self.skin_failed = bool(self.selection and not set_skin(self.selection, skin))
        self._save()

    def _save(self):
        if self.path is None:
            return
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", dir=self.path.parent, encoding="ascii", prefix=".companion-", delete=False
            ) as f:
                tmp = Path(f.name)
                json.dump(self.data, f, separators=(",", ":"))
            os.replace(tmp, self.path)
            self.write_failed = False
        except OSError:
            self.write_failed = True
            if tmp:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _update(self, now):
        # Quantize to minute ticks. Sleep lasts 10 minutes or until woken.
        s = self.data
        if s["at"] > now:
            s.update(at=now, rest=0, pat=0, until=0)
        elapsed = (now - s["at"]) // 60
        if elapsed <= 0:
            return
        before = s["at"] // 60
        after = before + elapsed
        napping = min(elapsed, max(0, (s["rest"] - s["at"]) // 60))
        s["food"] = max(0, s["food"] - (after // 12 - before // 12))
        s["energy"] = max(
            0, min(100, s["energy"] + napping * 5) - (after // 18 - (before + napping) // 18)
        )
        s["at"] += elapsed * 60

    @property
    def level(self):
        return 1 + self.data["xp"] // 50

    def _popup(self, pose, msg, duration=4):
        self.notice = (pose, msg, self.clock() + duration)

    def collect_desktop(self):
        # Use a monotonically increasing counter so a parked Go instance can
        # pick up rewards on resume without racing the desktop for pet.json.
        if self.path is None:
            return
        path = self.path.with_name("buddy-points.json")
        try:
            if not path.is_file() or path.is_symlink() or path.stat().st_size > 256:
                return
            raw = json.loads(path.read_bytes())
        except (OSError, ValueError, RecursionError):
            return
        total = raw.get("total") if isinstance(raw, dict) else None
        if type(total) is not int or not self.data["desk_total"] < total <= 10**9:
            return
        gain = total - self.data["desk_total"]
        self.data["desk_total"] = total
        self.data["xp"] += gain
        self._save()
        self._popup("joy", "桌面亲密 +" + str(gain), 6)

    def observe(self, timeline):
        """Use only numeric IDs, kinds and job states. Never retain chat or user content."""
        now = int(self.clock())
        self._update(now)
        self._sync_skin()
        self.collect_desktop()
        state = self.data
        previous = state["seen"]
        jobs = timeline.get("jobs") or []
        if any(j.get("state") == "review" for j in jobs):
            self.status = "review"
        elif any(j.get("state") == "pc_wait" for j in jobs):
            self.status = "pc"
        elif any(
            j.get("state") == "running"
            or (j.get("state") == "queued" and int(j.get("due") or 0) <= now)
            for j in jobs
        ):
            self.status = "busy"
        else:
            self.status = "idle"
        kinds = []
        for e in timeline.get("events") or []:
            try:
                event = int(e.get("id", -1))
            except (TypeError, ValueError):
                continue
            if event <= previous:
                continue
            state["seen"] = max(event, state["seen"])
            # The first launch starts from the current high-water mark.
            if previous >= 0:
                kinds.append(e.get("kind"))
        if previous == -1 and state["seen"] < 0:
            state["seen"] = 0
        done = sum(k in ("assistant", "result", "file") for k in kinds)
        if done:
            state["xp"] += done * 2
            state["tasks"] += done
            self.last_touch = now
        if "error" in kinds:
            self._popup("error", "任务未完成", 7)
        elif done:
            self._popup("done", "有新结果", 5)
        if state["seen"] != previous:
            self._save()

    def mood(self):
        now = self.clock()
        if self.notice and now >= self.notice[2]:
            self.notice = None
        if self.status == "review":
            return "review", "待确认"
        if self.status == "pc":
            return "review", "等电脑"
        if self.notice:
            return self.notice[:2]
        if self.status == "busy":
            return "busy", "工作中"
        if self.data["rest"] > now:
            return "sleep", "休息中"
        if now - self.last_touch > 180:
            return "nap", "打个盹"
        return "idle", NAMES[self.data["skin"]]

    def visible(self):
        return self.data["visible"] and self.data["until"] <= self.clock()

    def interact(self, action, arg, now):
        s = self.data
        if action == "feed":
            if s["food"] >= 95:
                self._popup("joy", "已经吃饱啦")
                return
            s["food"] = min(100, s["food"] + 30)
            s["treats"] += 1
            s["xp"] += 4
            self._popup("eat", MEALS.get(s["skin"], "松子") + "真香！")
        elif action == "touch":
            if s["rest"] > now:
                s["rest"] = 0
                self._popup("wake", "睡醒啦")
            elif not s["pat"] or now - s["pat"] >= 60:
                s["pat"] = now
                s["xp"] += 2
                self._popup("joy", "亲密度 +2")
            else:
                self._popup(("tilt", "wink", "heart", "nod", "hug")[now % 5], "喜欢摸摸")
                return
        elif action == "rest":
            if s["rest"] > now:
                s["rest"] = 0
                self._popup("wake", "起来活动啦")
            else:
                s.update(rest=now + 600, at=now)
                self._popup("sleep", "小憩十分钟")
        elif action == "score":
            part = re.fullmatch("([a-z_]+):([0-9]{1,2})", arg)
            if not part:
                raise ValueError("请重新开始游戏")
            mode, points = part[1], int(part[2])
            if mode == "catch" and points <= 10:
                reason = _catch_hint(s, now)
                if reason:
                    raise ValueError(reason)
                s["food"] -= CATCH_FOOD
                s["energy"] -= CATCH_ENERGY
                s["rounds"] += 1
                s["record"] = max(s["record"], points)
                points *= 2
            elif mode in ORDER and points <= 12:
                if points:
                    s["medals"] |= 1 << ORDER.index(mode)
            else:
                raise ValueError("游戏成绩无效")
            s["xp"] += points
            self._popup("joy" if points else "idle", f"本轮亲密度 +{points}")
        else:
            raise ValueError("未知宠物互动")
        self._save()


def _row(label, action, arg="", hint="", **fields):
    return dict(label=label, op="pet." + action, arg=str(arg), hint=hint, **fields)


def _page(pet, title, rows, body, pose, refresh="home", arg=""):
    s = pet.data
    night = s["theme"] == 2 or (
        s["theme"] == 0 and not 6 <= time.localtime(pet.clock()).tm_hour < 18
    )
    screen = dict(title=title, rows=rows, body=body, refresh="pet." + refresh, refresh_arg=arg)
    try:
        screen["_pixels"] = sprite(s["skin"], pose, night)
    except (OSError, ValueError, zlib.error, struct.error):
        screen["body"] += "\n宠物图集暂不可用"
    return screen


def _settings(pet, action, arg, text, confirmed):
    now = int(pet.clock())
    s = pet.data
    if action == "question":
        if not text.strip() or len(text) > 96 or not text.isprintable():
            raise ValueError("请输入 1 至 96 字的单行问题")
        background.save(background.UI / "screen-goal.json", {"goal": text.strip()})
    elif action != "settings":
        if action == "visible":
            s["until"] = 0
        elif action == "snooze":
            s.update(visible=True, until=now + 3600)
        elif action in ("size", "theme"):
            if arg not in ("", "0", "1", "2"):
                raise ValueError("无效的伙伴光线或悬浮尺寸选项")
            # Legacy menu rows cycle. The native picker selects a value directly.
            s[action] = int(arg) if arg else (s[action] + 1) % 3
        elif action in ("quiet", "overlay", "exclusive"):
            if action == "exclusive" and confirmed is not True:
                raise ValueError("请先核对独占悬浮提示")
            s[action] = not s[action]
            if action == "overlay" and s[action]:
                s["until"] = 0
        else:
            raise ValueError("未知陪伴选项")
        pet._save()
    mins = max(0, (s["until"] - now + 59) // 60)
    switch = {True: "开", False: "关"}
    config = background.load(background.UI / "screen-goal.json")
    question = config.get("goal") if isinstance(config, dict) else ""
    if not isinstance(question, str) or len(question) > 96 or not question.isprintable():
        question = ""
    rows = [
        _row("安静模式", "quiet", hint=switch[s["quiet"]]),
        _row("伙伴光线", "theme", hint=("随时间", "日间", "夜间")[s["theme"]]),
        _row("跨应用悬浮", "overlay", hint=switch[s["overlay"]]),
        _row("恢复悬浮", "visible", hint=f"还剩 {mins} 分钟")
        if mins
        else _row("暂时隐藏悬浮", "snooze", hint="一小时"),
        _row("悬浮尺寸", "size", hint=("小", "标准", "大")[s["size"]]),
        _row(
            "独占应用悬浮",
            "exclusive",
            hint=switch[s["exclusive"]],
            confirm="切换独占悬浮？仅在支持的应用显示，触摸会传给下方应用。",
        ),
        _row(
            "悬浮读屏问题",
            "question",
            hint=question or "仅保存问题，不读取屏幕",
            input="输入读屏问题",
            prefill=question,
        ),
    ]
    body = f'喂食 {s["treats"]} 次 · 完成 {s["tasks"]} 项\n游戏 {s["rounds"]} 局 · 最佳 {s["record"]} 颗'
    # A reload can echo a stale snapshot. Only the local profile supplies stats.
    meta = f'v2:{s["skin"]}:{pet.level}:{s["treats"]}:{s["tasks"]}:{s["rounds"]}:{s["record"]}'
    # The native settings card owns its avatar. Keep the ordinary row list
    # usable by older clients without pushing a redundant 76,800-byte frame.
    return dict(title="宠物设置", rows=rows, body=body, refresh="pet.settings", refresh_arg=meta)


def _focus(pet, sid, action, arg, confirmed, call):
    s = pet.data
    now = int(pet.clock())
    message = ""
    if action == "timer":
        if s["focus_id"]:
            raise ValueError("已有一轮专注，请刷新进度")
        if arg not in ("5", "15", "25", "45"):
            raise ValueError("请选择专注时长")
        delay = int(arg) * 60
        job = call(
            "tasks",
            op="add",
            kind="reminder",
            _sid=sid,
            text=arg + " 分钟专注结束，起来活动一下吧",
            delay=delay,
        )
        s.update(focus_id=int(job["id"]), focus_sid=int(sid), focus_due=now + delay)
        pet._save()
    elif action == "detach":
        if confirmed is not True or arg != str(s["focus_id"]):
            raise ValueError("请核对专注编号")
        s.update(focus_id=0, focus_sid=0, focus_due=0)
        pet._save()
    elif s["focus_id"]:
        if s["focus_sid"] != int(sid):
            message = f'请在会话 #{s["focus_sid"]} 查看'
        else:
            try:
                job = call("tasks", op="get", _sid=sid, id=s["focus_id"])
                state = job["state"]
                if (
                    job["kind"] != "reminder"
                    or str(job.get("sid", sid)) != sid
                    or int(job.get("id", 0)) != s["focus_id"]
                ):
                    message = "原提醒已变化"
                elif state in ("done", "cancelled", "failed"):
                    if state == "done":
                        s["focus_runs"] += 1
                        s["xp"] += 10
                        message = "专注完成 · 亲密度 +10"
                    else:
                        message = "本轮已停止"
                    s.update(focus_id=0, focus_sid=0, focus_due=0)
                    pet._save()
                elif state == "paused":
                    message = "任务已暂停"
                else:
                    s["focus_due"] = int(job["due"])
            except (OSError, ValueError, KeyError, RuntimeError):
                message = "请在任务中心核对"
    if s["focus_id"]:
        minutes, seconds = divmod(max(0, s["focus_due"] - now), 60)
        rows = [
            _row("刷新进度", "focus"),
            dict(label="查看任务", op="tasks"),
            _row(
                "解除显示",
                "detach",
                s["focus_id"],
                confirm="解除后提醒仍保留，本轮不再结算亲密度。",
            ),
        ]
        body = (message or f"剩余 {minutes:02d}:{seconds:02d}") + "\n在任务中心暂停或取消"
    else:
        rows = [_row(str(m) + " 分钟", "timer", m) for m in (5, 15, 25, 45)]
        body = (message or "到点生成本地提醒，不响铃") + f'\n已完成 {s["focus_runs"]} 次'
    return _page(pet, "专注陪伴", rows, body, "busy" if s["focus_id"] else "done", "focus")


def _handle(pet, sid, action, arg, text, confirmed, call):
    s = pet.data
    now = int(pet.clock())
    pet._update(now)
    pet.collect_desktop()
    if action in ("focus", "timer", "detach"):
        return _focus(pet, sid, action, arg, confirmed, call)
    if action in (
        "settings",
        "exclusive",
        "overlay",
        "quiet",
        "theme",
        "size",
        "visible",
        "snooze",
        "question",
    ):
        return _settings(pet, action, arg, text, confirmed)
    if action == "skins":
        return _page(
            pet,
            "选择伙伴",
            [
                _row(name, "skin", i, "当前伙伴" if i == s["skin"] else "")
                for i, name in enumerate(NAMES)
            ],
            "切换后桌面同步生效",
            "wave",
            "skins",
        )
    if action == "skin":
        if arg not in tuple(map(str, range(_COUNT))):
            raise ValueError("没有这个伙伴")
        pet._select_skin(int(arg))
        pet._popup(
            "wave", {YUEXIN: "今天准点下班喵", NAIWA: "给你比个耶！"}.get(s["skin"], "你好呀")
        )
    elif action in ("reactions", "show"):
        labels = dict(REACTIONS)
        labels.update(REACTION_TITLES.get(s["skin"], {}))
        pose = arg if action == "show" else "tilt"
        if pose not in labels:
            raise ValueError("没有这个表情")
        if action == "reactions":  # Also serve clients built before the single-page picker.
            rows = [
                _row(title, "show", key, "当前表情" if pose == key else "")
                for key, title in labels.items()
            ]
            return _page(
                pet, "表情与动作", rows, NAMES[s["skin"]] + "\n" + labels[pose], pose, "show", pose
            )
        pet._popup(pose, labels[pose])
    elif action == "home":
        try:
            timeline = call("timeline", _sid=sid)
            if str(timeline["session"]["id"]) == sid:
                pet.observe(timeline)
        except (KeyError, OSError, ValueError, RuntimeError):
            pass
    else:
        pet.interact(action, arg, now)
    meal = MEALS.get(s["skin"], "松子")
    pose, msg = pet.mood()
    if not pet.notice and pose == "idle":
        if s["food"] < 25:
            pose, msg = "eat", "来点" + meal + "？"
        else:
            msg = {YUEXIN: "陪你一起摸鱼喵", NAIWA: "来，笑一个！"}.get(s["skin"], "摸摸我的头")
    body = f'饱腹 {s["food"]} · 活力 {s["energy"]}\n亲密 {s["xp"] % 50}/50'
    if not s["quiet"] or pet.notice:
        body += " · " + msg
    # An unavailable game never aliases a care action. Wake the view only
    # at the next full minute of sleep or at the end of the nap.
    reason = _catch_hint(s, now)
    if reason:
        delay = min(s["at"] + 60, s["rest"]) - now if s["rest"] > now else ""
        catch = _row("接松果", "catch_hint", delay, reason)
    else:
        catch = _row("接松果", "catch", hint="20 秒挑战 · 最多 10 颗")
    rows = [
        _row("摸摸头", "touch"),
        _row("喂" + meal, "feed"),
        _row("叫醒" if s["rest"] > now else "休息", "rest"),
        _row("换伙伴", "skins", hint="桌面同步"),
        _row("表情与动作", "reactions", hint="16 种反应"),
        _row("探索乐园", "lab", hint=f'图鉴 {bin(s["medals"]).count("1")}/{len(ORDER)}'),
        catch,
        _row("专注进度" if s["focus_id"] else "专注陪伴", "focus"),
        _row("宠物设置", "settings"),
    ]
    # Preserve the legacy menu actions for older clients. The native pet page
    # renders the choices directly and never pushes another page for a reaction.
    rows.extend(
        _row(name, "skin", i, "当前伙伴" if i == s["skin"] else "") for i, name in enumerate(NAMES)
    )
    labels = dict(REACTIONS)
    labels.update(REACTION_TITLES.get(s["skin"], {}))
    rows.extend(
        _row(label, "show", key, "当前表情" if action == "show" and key == arg else "")
        for key, label in labels.items()
    )
    night = s["theme"] == 2 or (s["theme"] == 0 and not 6 <= time.localtime(now).tm_hour < 18)
    # A versioned, compact snapshot used by the Rust renderer. The server
    # ignores it on reload and always reconstructs status from local storage.
    meta = f'v1:{s["skin"]}:{int(night)}:{s["food"]}:{s["energy"]}:{s["xp"] % 50}'
    return _page(pet, NAMES[s["skin"]] + f" · Lv.{pet.level}", rows, body, pose, arg=meta)


def handle(sid, op, arg, text, confirmed, call):
    sid = str(sid)
    if not re.fullmatch("[1-9][0-9]{0,17}", sid) or not op.startswith("pet."):
        raise ValueError("请先选择会话")
    pet = Pet(background.UI / "pet.json", time.time)
    result = _handle(pet, sid, op[4:], arg, text, confirmed, call)
    if pet.write_failed or pet.skin_failed:
        raise ValueError("未能保存伙伴进度，请检查存储")
    return result
