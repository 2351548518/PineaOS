"""In-app workbench, background queue and one-shot screen controls."""

from datetime import datetime
import json

from chat_ui import CARD, MINT, TINT, TEXT, TEAL, GOLD, MUTE, BG, RED
import background
from gestures import PRESETS, PROFILES, TARGETS, validate

FEATURES = [
    ("后台任务", "任务与语音", "stats", "后台中心"),
    ("AI 操作", "看屏完成目标", "tools", "屏幕操作"),
    ("宠物小屋", "探索与养成", "go", "pet:open"),
    ("本机终端", "命令与代码", "key", "终端"),
    ("目标与计划", "拆分和推进", "tasks", "目标与计划"),
    ("自动化", "定时与重复", "stats", "自动化"),
    ("技能库", "常用指令", "note", "技能库"),
    ("全局搜索", "查找对话", "chat", "全局搜索"),
    ("工作区", "文件与记录", "folder", "工作区"),
    ("语音模式", "视频与轻聊", "mic", "更多"),
    ("拍照分析", "视觉与文档", "camera", "拍照"),
    ("扩展中心", "团队 · 插件 · SSH", "plus", "lab:home"),
]
STATES = {
    "queued": "待执行",
    "running": "运行中",
    "paused": "已暂停",
    "pc_wait": "等电脑",
    "review": "待确认",
    "done": "完成",
    "cancelled": "已取消",
    "failed": "失败",
}
JOB_NAMES = {
    "inventory": "盘点文件",
    "export": "导出会话",
    "status": "系统检查",
    "chat": "模型问答",
    "pc": "电脑操作",
    "terminal": "终端",
    "file": "文件",
    "gesture": "屏幕操作",
    "app": "打开应用",
    "reminder": "提醒",
}


def gesture_label(k):
    return PRESETS.get(k, ("未知操作",))[0]


def job_title(job, apps):
    # Background summaries may contain only the first 160 chars of a JSON task.
    kind = job["kind"]
    value = job["text"]
    if kind == "gesture":
        value = gesture_label(value)
    elif kind == "app":
        value = apps.get(value, value)
    elif value.startswith("{"):
        try:
            value = json.loads(value).get("name", "")
        except (ValueError, AttributeError):
            value = ""
    return (
        "#"
        + str(job["id"])
        + "  "
        + JOB_NAMES.get(kind, "任务")
        + "  "
        + " ".join(str(value).split())
    )


def receipt_text(report):
    if not isinstance(report, dict) or not report.get("status"):
        return "最近结果", "暂无操作记录。完成一次 AI 操作或固定手势后，可在这里查看过程和结果。"
    app = str(report.get("app") or "应用")
    label = TARGETS.get(app, app)
    try:
        stamp = datetime.fromtimestamp(int(report["ts"])).strftime("  ·  %m/%d %H:%M")
    except (KeyError, ValueError, TypeError, OverflowError, OSError):
        stamp = ""
    # For AI runs count is a safety limit, not a planned number of steps.
    mode = "AI 看屏操作" if report.get("operator") else "固定手势"
    status = str(report["status"])
    trail = report.get("steps")
    lines = [s for s in trail if isinstance(s, str)] if isinstance(trail, list) else []
    if lines and lines[-1] == status:
        lines.pop()
    summary = [mode + stamp + "  ·  已执行 " + str(report.get("done", 0)) + " 步", status]
    if lines:
        summary += ["操作过程  ·  最近一步在前"] + lines[::-1]
    return label + " · 最近结果", "\n".join(summary)


def gesture_text(row):
    if len(row) == 2:
        return "点按   (%d, %d)" % tuple(row)
    return "滑动   (%d, %d)  →  (%d, %d)" % tuple(row)


def read_paths():
    value = background.load(background.UI / "paths.json")
    if not isinstance(value, dict):
        return {}
    clean = {}
    for target, rows in value.items():
        try:
            validate(target, rows)
        except ValueError:
            continue
        clean[target] = rows
    return clean


class ToolsCenter:
    def center_content(self):
        p = self.page
        if p == "功能":
            self.feature_grid()
        elif p == "后台中心":
            self.jobs_panel()
        elif p in ("屏幕操作", "自主操作"):
            self.operator_list()
        elif p == "固定手势":
            self.gestures_panel()
        elif p == "目标应用":
            self.choose_target()
        elif p == "手势编排":
            self.canvas()
        elif p == "操作确认":
            self.review()
        elif p == "后台语音":
            self.background_notice()
        elif p in ("文件操作", "消息操作"):
            self.text(22, 93, self.item["title"], 22, MUTE, 360 if p == "消息操作" else 593)
            if p == "消息操作":
                self.button((390, 69, 621, 114), "作为屏幕目标", "center:from_message", TINT, 18)
            options = [("引用到对话", ("quote", self.item["body"])), ("另存副本", "center:export")]
            if p == "文件操作":
                options += [
                    ("重命名", "center:rename"),
                    ("追加内容", "center:append"),
                    ("归档文件", "center:archive"),
                ]
            else:
                options += [("加入计划", "center:addstep"), ("复制到输入框", "center:copy")]
            options.append(("交给智能团队", "lab:delegate"))
            if p == "消息操作":
                options.append(("交给长期角色", "agents:message"))
            for i, (title, key) in enumerate(options):
                x, y = 18 + i % 2 * 307, 126 + i // 2 * 111
                self.button((x, y, x + 296, y + 98), title, key, CARD, 22)
        else:
            return False
        return True

    def feature_grid(self):
        for i, (title, desc, icon, key) in enumerate(FEATURES):
            x, y = 17 + i % 3 * 205, 74 + i // 3 * 100
            tint, accent = [
                (TINT, MINT),
                ("#E7EDFE", "#3A5FB3"),
                ("#FCECD7", "#A25610"),
                ("#F0EBFF", "#7054BE"),
            ][(i + i // 3) % 4]
            self.box((x, y, x + 194, y + 91), key, CARD, 17)
            self.box((x + 10, y + 18, x + 50, y + 59), None, tint, 13)
            self.glyph(icon, x + 30, y + 38, accent, 24)
            self.text(x + 60, y + 30, title, 21, TEXT, 131)
            self.text(x + 60, y + 62, desc, 15, MUTE, 127)

    def jobs_panel(self):
        data = self.call("background")
        # Back from details restores the tab and page, but always fetches fresh jobs.
        if self.item is None:
            recent, self.pos, parent = getattr(self, "_jobs_view", (False, 0, "首页"))
            self.item = dict(recent=recent, back=parent)
        recent = bool(self.item.get("recent"))
        self._jobs_view = (False, 0, "首页")
        jobs = data["recent" if recent else "jobs"]
        self.item["rows"] = jobs
        running = sum(j["state"] == "running" for j in data["jobs"])
        review = sum(j["state"] == "review" for j in data["jobs"])
        voice = self.background_seconds
        active = voice or running
        title = f"{running} 项任务运行中" if running else "暂无任务运行"
        if voice:
            title = f"语音 {voice // 60}:{voice % 60:02d}  ·  " + title
        elif review:
            title += f"  ·  {review} 项待确认"
        hint = (
            "回桌面后继续通话"
            if voice
            else "回桌面后继续执行"
            if running
            else "回桌面后会按时执行已授权任务"
        )
        self.box((18, 71, 622, 145), None, TINT if active else CARD)
        self.d.ellipse(
            (33, 88, 45, 100), fill=RED if voice else MINT if running else GOLD if review else MUTE
        )
        self.text(57, 94, title, 21, TEAL if active else TEXT, 330)
        self.text(
            33, 123, hint + f'  ·  引擎 {int(data["memory_kb"]) / 1024:.1f} MiB', 16, MUTE, 360
        )
        self.button(
            (394, 80, 612, 136),
            "结束后台语音" if voice else "开启后台语音",
            "end-bg" if voice else "center:talk",
            RED if voice else MINT,
            19,
        )
        self.button(
            (18, 153, 315, 201),
            "待处理  " + str(len(data["jobs"])),
            "center:current",
            CARD if recent else MINT,
            19,
        )
        self.button((325, 153, 622, 201), "最近结果", "center:recent", MINT if recent else CARD, 19)
        self.pos = min(self.pos, max(0, (len(jobs) - 1) // 3))
        for i, j in enumerate(jobs[self.pos * 3 : self.pos * 3 + 3]):
            y = 209 + i * 62
            self.box((18, y, 622, y + 56), "center:job:" + str(i), CARD, 13)
            tone = {"running": TEAL, "review": GOLD, "failed": RED}.get(j["state"], MUTE)
            self.text(32, y + 26, STATES.get(j["state"], "未知"), 17, tone, 86)
            self.text(122, y + 16, job_title(j, self.apps), 18, TEXT, 455)
            due = datetime.fromtimestamp(int(j["due"])).strftime("%m/%d %H:%M")
            self.text(122, y + 40, j["name"] + " · " + due, 15, MUTE, 455)
            self.glyph("arrow", 600, y + 27, MUTE, 17)
        if not jobs:
            self.text(39, 263, "暂无最近结果" if recent else "所有会话都没有待处理任务", 22, TEXT)
            self.text(39, 306, "可在此查看定时任务、模型问答和待确认的操作。", 18, MUTE, 560)
        if len(jobs) > 3:
            self.pager((len(jobs) + 2) // 3)
        else:
            self.button((18, 403, 315, 467), "新建定时任务", "自动化", CARD, 20)
            self.button(
                (325, 403, 622, 467), "回桌面继续" if active else "回到桌面", "home-os", MINT, 20
            )

    def background_notice(self):
        self.box((18, 82, 622, 376), None, CARD, 20)
        self.glyph("mic", 61, 130, MINT, 37)
        self.text(102, 128, "后台语音  ·  最长 3 分钟", 25, TEXT)
        for i, line in enumerate(
            [
                "确认后自动回到桌面，继续收音和播放。",
                "声音和近期上下文发往 MAP，按个人 Key 计费。",
                "摄像头关闭。与录音、播放类应用互斥。",
                "随时打开 Go → 后台任务，点「结束后台语音」。",
            ]
        ):
            self.text(41, 191 + 44 * i, line, 20, GOLD if i == 1 else MUTE, 556)
        self.button((18, 393, 216, 465), "取消", "后台中心")
        self.button((226, 393, 622, 465), "开麦并回桌面  ·  3 分钟", "start-bg", MINT)

    def operator_tabs(self, manual=False):
        self.button(
            (18, 71, 214, 120),
            "AI 看屏操作",
            "center:auto" if manual else "noop",
            CARD if manual else MINT,
            19,
        )
        self.button(
            (222, 71, 418, 120),
            "固定手势",
            "noop" if manual else "center:manual",
            MINT if manual else CARD,
            19,
        )
        self.button((426, 71, 622, 120), "最近结果", "center:receipt", CARD, 19)

    def gestures_panel(self):
        self.operator_tabs(manual=True)
        self.text(24, 139, "手动模式  ·  按预设坐标操作，执行前可核对每一步", 18, MUTE, 595)
        for i, (k, (name, target, steps)) in enumerate(PRESETS.items()):
            y = 158 + 78 * i
            self.box((18, y, 622, y + 70), "center:preset:" + k, CARD)
            self.glyph("tasks" if i == 0 else "arrow" if i == 1 else "stats", 51, y + 34, MINT, 27)
            self.text(82, y + 22, name, 21, TEXT)
            self.text(82, y + 50, gesture_text(steps[0]) + "  ·  返回桌面", 16, MUTE, 490)
            self.glyph("arrow", 591, y + 34, MUTE, 22)
        self.button((18, 403, 315, 467), "编排坐标", "center:choose", TINT, 20)
        self.button((325, 403, 622, 467), "仅打开应用", "应用", CARD, 20)

    def operator_list(self):
        # Load once on entry. Pin and verify the same executable again on selection.
        if self.item is None:
            self.item = {}
        if "items" not in self.item:
            import operator_scope

            self.item["items"] = operator_scope.catalog()
        items = self.item["items"]
        ids = sorted(
            items,
            key=lambda t: (t not in PROFILES, list(PROFILES).index(t) if t in PROFILES else t),
        )
        pages = max(1, (len(ids) + 5) // 6)
        self.pos = min(max(self.pos, 0), pages - 1)
        self.operator_tabs()
        if self.item.get("draft"):
            self.text(24, 139, "选择应用  ·  目标  " + self.item["draft"], 18, TEAL, 595)
        else:
            self.text(24, 139, "选应用 → 写目标 → 授权后 AI 逐步看屏、操作并核验", 18, MUTE, 595)
        if not ids:
            self.text(36, 224, "未找到可核验的应用入口", 22, TEXT)
            self.text(36, 265, "请检查应用安装情况，或重新加载列表。", 18, MUTE)
        for i, target in enumerate(ids[self.pos * 6 : self.pos * 6 + 6]):
            record = items[target]
            x, y = 18 + 307 * (i % 2), 158 + 78 * (i // 2)
            self.box((x, y, x + 297, y + 70), "center:auto-target:" + target, CARD, 15)
            self.text(x + 17, y + 21, record["name"], 21, TEXT, 236)
            self.glyph("arrow", x + 272, y + 34, MUTE, 17)
            hint = record.get("notice", "").split("，", 1)[0] or target
            self.text(
                x + 17,
                y + 49,
                record["sensor"] + "  ·  " + hint,
                16,
                GOLD if target not in ("benchmark", "imu_ahrs") else TEAL,
                246,
            )
        if pages > 1:
            self.pager(pages)
        else:
            self.text(24, 435, "仅在确认后启动应用并上传画面", 17, MUTE, 370)
            self.button((426, 403, 622, 467), "刷新列表", "center:refresh", CARD, 19)

    def operator_goal(self, value):
        import operator_scope
        from goal_operator import validate_goal

        if self.page not in ("屏幕操作", "自主操作") or not (self.item or {}).get("selected"):
            raise ValueError("请先选择应用")
        item = self.item["selected"]
        target = item["target"]
        goal = value.strip()
        with operator_scope.allowed_scope(item):
            validate_goal(target, goal)
        custom = item["sensor"] == "自装应用"
        camera = "相机" in item["sensor"]
        alert = (
            "未知程序可能开麦、拍摄、联网或写文件。只选择你信任且熟悉的应用。"
            if custom
            else "将启动相机，可能上传镜头内实景。请征得在场者同意。"
            if camera
            else item["notice"]
        )
        body = (
            item["name"]
            + "  ·  "
            + target
            + "\n"
            + alert
            + "\n目标  "
            + goal
            + "\nAI 每步看图，最多点按或滑动 3 次，可能误触。\n目标及最多 5 张画面发至 MAP，可能计费。\n请避开隐私画面。按 Func 中止。"
        )
        self.goto(
            "详情",
            dict(
                title="仅本次 · MiniCPM-V 自主操作",
                body=body,
                back="屏幕操作",
                button="开相机并授权上传和操作"
                if camera
                else "信任并授权上传和操作"
                if custom
                else "授权本次上传和操作",
                action="center:auto-run",
                alt="取消",
                alt_action="back",
                visual=True,
                goal=goal,
                target=target,
                scope=item,
                steps=[],
            ),
        )

    def choose_target(self):
        saved = read_paths()
        available = [k for k in PROFILES if k in self.apps]
        pages = max(1, (len(available) + 5) // 6)
        self.pos = min(max(self.pos, 0), pages - 1)
        self.text(
            22,
            88,
            f"可用 {len(available)} 项    ·    仅编排坐标，核对并确认后才启动",
            17,
            MUTE,
            596,
        )
        if not available:
            self.text(52, 224, "暂无允许操作的应用", 23, TEXT)
            self.text(52, 263, "请返回上页，待应用列表载入后重试。", 18, MUTE)
        for i, target in enumerate(available[self.pos * 6 : self.pos * 6 + 6]):
            title, sensor, _ = PROFILES[target]
            x, y = 18 + 307 * (i % 2), 108 + 96 * (i // 2)
            self.box((x, y, x + 295, y + 88), "center:target:" + target, CARD, 15)
            self.text(x + 17, y + 26, title, 22, TEXT, 246)
            self.glyph("arrow", x + 269, y + 27, MUTE, 17)
            count = len(saved.get(target, []))
            self.text(
                x + 17,
                y + 61,
                "启动用相机" if sensor == "相机" else sensor,
                17,
                GOLD if sensor == "相机" else MUTE,
            )
            self.text(
                x + 185, y + 61, "已存 " + str(count) + " 步" if count else "新建操作", 17, TEAL
            )
        self.pager(pages)

    def canvas(self):
        x, y = 112, 69
        self.box((x, y, x + 416, y + 312), "noop", "#142A37", 13)
        for i in range(1, 8):
            self.d.line((x + i * 52, y + 1, x + i * 52, y + 311), fill="#2F4854")
        for i in range(1, 6):
            self.d.line((x + 1, y + i * 52, x + 415, y + i * 52), fill="#2F4854")
        item = self.item
        self.text(13, 111, "640", 19, MUTE)
        self.text(13, 142, "× 480", 18, MUTE)
        self.text(13, 227, "点按", 18, TEAL)
        self.text(13, 259, "或拖动", 18, TEAL)
        name, sensor, _ = PROFILES[item["target"]]
        self.text(540, 100, name, 15, TEXT, 96)
        self.text(540, 129, sensor, 15, GOLD if sensor == "相机" else MUTE, 96)
        self.text(540, 166, str(len(item["steps"])) + " / 10", 19, TEXT)
        self.button((538, 257, 630, 313), "撤销", "center:undo", CARD, 17)
        self.button((538, 320, 630, 380), "清空", "center:clear", CARD, 17)
        for n, row in enumerate(item["steps"]):
            a, b = x + int(row[0] * 0.65), y + int(row[1] * 0.65)
            if len(row) == 4:
                c, d = x + int(row[2] * 0.65), y + int(row[3] * 0.65)
                self.d.line((a, b, c, d), fill="#7AE1CB", width=4)
                self.d.ellipse((c - 6, d - 6, c + 6, d + 6), fill="#FFD78C")
            self.d.ellipse((a - 12, b - 12, a + 12, b + 12), fill=TINT)
            self.text(a - 6, b, str(n + 1), 15, TEAL)
        self.button((18, 398, 180, 465), "重载", "center:reload")
        self.button((190, 398, 352, 465), "保存", "center:save")
        self.button((362, 398, 622, 465), "预览操作", "center:preview", MINT)

    def canvas_drag(self, x, y, dx, dy):
        if self.page != "手势编排" or not (112 <= x <= 528 and 69 <= y <= 381):
            return False

        def point(a, b):
            return [
                min(639, max(0, round((a - 112) / 0.65))),
                min(479, max(0, round((b - 69) / 0.65))),
            ]

        row = point(x, y)
        if abs(dx) + abs(dy) > 19:
            row += point(x + dx, y + dy)
        validate(self.item["target"], self.item["steps"] + [row])
        self.item["steps"].append(row)
        return True

    def gesture_review(self, preset, job=None):
        title, target, actions = PRESETS[preset]
        self.goto(
            "操作确认",
            dict(
                title=title,
                target=target,
                steps=actions,
                job=job,
                back="首页" if job else "固定手势",
            ),
        )

    def review(self):
        obj = self.item
        name, sensor, notice = PROFILES[obj["target"]]
        camera = sensor == "相机"
        can_ask = not obj.get("job") and len(obj["steps"]) <= 4
        self.text(25, 86, "打开 " + name + " 后执行", 22, TEXT, 390)
        if can_ask:
            self.button((426, 68, 622, 111), "AI 按目标选步", "center:vision", TINT, 18)
        self.text(25, 119, ("会开启相机" if camera else sensor) + "  ·  " + notice, 18, GOLD, 593)
        self.box((18, 141, 622, 277), None, CARD)
        start = self.pos * 3
        for n, row in enumerate(obj["steps"][start : start + 3]):
            self.text(39, 165 + n * 43, str(n + 1 + start) + "    " + gesture_text(row), 20, TEAL)
        total = (len(obj["steps"]) + 2) // 3
        self.text(22, 301, "确认后离开 Go。按 Func 退出，或在动作间按住屏幕中止。", 17, GOLD, 596)
        local = any((obj["target"], obj["steps"]) == PRESETS[n][1:] for n in ("mode", "swipe"))
        self.text(
            22,
            332,
            "本地核对跑分菜单、模式和返回结果。画面不上传。"
            if local
            else "直接执行按坐标操作。最多 4 步可另选 AI 读屏判断。",
            17,
            MUTE,
        )
        if total > 1:
            self.button((19, 349, 164, 397), "上一页", "prev", CARD, 16)
            self.text(280, 372, f"{self.pos + 1} / {total}", 16, MUTE)
            self.button((473, 349, 618, 397), "下一页", ("next", total), CARD, 16)
        self.button((18, 407, 230, 468), "拒绝" if obj.get("job") else "取消", "center:discard")
        label = "确认开相机并执行" if camera else "确认并打开"
        self.button(
            (240, 407, 622, 468),
            label if self.pos == total - 1 else "继续核对",
            "center:go" if self.pos == total - 1 else ("next", total),
            MINT,
        )

    def visual_goal(self, goal):
        obj = self.item
        goal = goal.strip()
        if self.page != "操作确认" or obj.get("job") or len(obj["steps"]) > 4:
            raise ValueError("请先编排 1 至 4 步")
        if not goal or len(goal) > 96 or not goal.isprintable():
            raise ValueError("目标限 1 至 96 字")
        name, sensor, _ = PROFILES[obj["target"]]
        camera = sensor == "相机"
        body = (
            "将"
            + name
            + ("的相机画面" if camera else "的画面")
            + "与目标发至 MAP。\n最多 "
            + str(len(obj["steps"]) + 1)
            + " 帧，可能计费。"
            "按 Func 中止。请避开隐私画面。\n每项最多一次，可跳过或调整顺序。\n"
            "目标  "
            + goal
            + "\n"
            + "\n".join(str(i + 1) + "  " + gesture_text(row) for i, row in enumerate(obj["steps"]))
        )
        self.goto(
            "详情",
            dict(
                title="单次授权 · MiniCPM-V 读屏",
                body=body,
                back="固定手势",
                button="开相机并授权上传和操作" if camera else "授权本次上传和操作",
                action="center:vision-run",
                alt="取消",
                alt_action="back",
                visual=True,
                goal=goal,
                target=obj["target"],
                steps=[row[:] for row in obj["steps"]],
            ),
        )

    def center_action(self, cmd):
        obj = self.item or {}
        if cmd in ("file", "message"):
            self.goto(
                "文件操作" if cmd == "file" else "消息操作",
                dict(title=obj["title"], body=obj["body"], _work_source=self._work_back()),
            )
        elif cmd == "create":
            self._work_ask("新文件名", "file_create")
        elif cmd == "export":
            self._work_ask(
                "另存文件名", "file_export", datetime.now().strftime("记录-%m%d-%H%M%S.md")
            )
        elif cmd == "rename":
            self._work_ask("重命名", "file_rename", obj["title"])
        elif cmd == "append":
            self._work_ask("追加内容", "file_append")
        elif cmd == "archive":
            self._work_detail(
                "确认归档",
                obj["title"] + "\n文件将移至板端归档目录。",
                "确认归档",
                "center:archive_yes",
            )
        elif cmd == "archive_yes":
            self._work_call("files", op="archive", name=obj["_work_source"][1]["title"])
            self.goto("文件")
        elif cmd == "copy":
            self._work_prefill(obj["body"])
        elif cmd == "addstep":
            self._work_ask("新计划步骤", "step", obj["body"][:360])
        elif cmd == "talk":
            self.goto("后台语音", dict(back="后台中心"))
        elif cmd in ("recent", "current"):
            self.goto("后台中心", dict(recent=cmd == "recent", back=obj.get("back", "首页")))
        elif cmd.startswith("job:"):
            job = obj["rows"][self.pos * 3 + int(cmd.split(":")[1])]
            self._jobs_view = (bool(obj.get("recent")), self.pos, obj.get("back", "首页"))
            if job["sid"] != self.sid:
                self.goto(
                    "详情",
                    dict(
                        title="查看其他会话",
                        body="切换到 " + job["name"] + " 查看该任务？",
                        button="切换会话",
                        action=("session", job["sid"]),
                        back="后台中心",
                    ),
                )
            else:
                self.handle(("job", job))
                if self.page in ("详情", "操作确认"):
                    self.item["back"] = "后台中心"
        elif cmd.startswith("preset:"):
            self.gesture_review(cmd.split(":")[1])
        elif cmd == "receipt":
            title, body = receipt_text(background.load(background.UI / "gesture-status.json"))
            self.goto(
                "详情",
                dict(
                    title=title,
                    body=body,
                    back="固定手势" if self.page == "固定手势" else "屏幕操作",
                ),
            )
        elif cmd == "manual":
            self.goto("固定手势", dict(back="屏幕操作"))
        elif cmd == "refresh" and self.page in ("屏幕操作", "自主操作"):
            obj.pop("items", None)
            obj.pop("selected", None)
            self.pos = 0
        elif cmd in ("auto", "from_message"):
            if cmd == "from_message":
                if self.page != "消息操作":
                    raise ValueError("请选择一条消息")
                draft = " ".join(obj["body"].split())[:96]
                self.goto("自主操作", dict(back="首页", draft=draft))
            else:
                self.handle("屏幕操作")
        elif cmd.startswith("auto-target:"):
            import operator_scope

            target = cmd.split(":", 1)[1]
            if self.page not in ("屏幕操作", "自主操作") or target not in obj.get("items", {}):
                raise ValueError("请先选择目标")
            item = operator_scope.pin(target)
            if any(item.get(k) != v for k, v in obj["items"][target].items()):
                raise ValueError("应用已更改，请刷新")
            obj["selected"] = item
            self.lab_prompt(
                "auto-goal", item["name"][:9] + " · 想看到什么结果？", obj.get("draft", "")
            )
        elif cmd == "auto-run":
            if (
                self.page != "详情"
                or not obj.get("scope")
                or not obj.get("at_end")
                or not obj.get("visual")
            ):
                raise ValueError("请核对全部授权信息")
            if self.background_seconds or (self.live and self.live.active):
                raise ValueError("请先结束通话")
            import operator_scope

            operator_scope.grant(obj["scope"], obj["goal"])
            if self.call("timeline")["key"] != "yes":
                raise ValueError("请先配置个人 Key")
            obj["approved_scope"] = obj["scope"]
            obj["confirmed_visual"] = obj["goal"]
            return "gesture:" + obj["target"]
        elif cmd == "vision":
            if self.page != "操作确认" or obj.get("job") or len(obj["steps"]) > 4:
                raise ValueError("请先核对候选动作")
            self.lab_prompt("vision-goal", "输入能从画面判断的目标，如切换到下一模式")
        elif cmd == "vision-run":
            if (
                obj.get("scope")
                or self.page != "详情"
                or not obj.get("visual")
                or not obj.get("at_end")
            ):
                raise ValueError("请核对全部候选和费用")
            if self.background_seconds or (self.live and self.live.active):
                raise ValueError("请先结束通话")
            validate(obj["target"], obj["steps"])
            if obj["target"] not in self.apps:
                raise ValueError("目标应用未安装")
            obj["confirmed_visual"] = obj["goal"]
            return "gesture:" + obj["target"]
        elif cmd == "choose":
            self.goto("目标应用", dict(back="固定手势"))
        elif cmd.startswith("target:"):
            target = cmd.split(":")[1]
            if target not in TARGETS or target not in self.apps:
                raise ValueError("目标应用不可用")
            self.goto(
                "手势编排", dict(target=target, steps=read_paths().get(target, []), back="目标应用")
            )
        elif cmd == "undo" and obj["steps"]:
            obj["steps"].pop()
        elif cmd == "clear":
            obj["steps"].clear()
        elif cmd == "reload":
            obj["steps"] = read_paths().get(obj["target"], [])
        elif cmd == "save":
            paths = read_paths()
            if obj["steps"]:
                validate(obj["target"], obj["steps"])
                paths[obj["target"]] = obj["steps"]
            else:
                paths.pop(obj["target"], None)
            background.save(background.UI / "paths.json", paths)
            self.banner = "已保存手势"
        elif cmd == "preview":
            validate(obj["target"], obj["steps"])
            self.goto("操作确认", dict(obj, back="固定手势", draft=True))
        elif cmd == "discard":
            if obj.get("job"):
                self.call("tasks", op="cancel", id=obj["job"]["id"])
            if obj.get("draft"):
                self.goto("手势编排", dict(obj, back="目标应用"))
            else:
                self.goto(obj["back"])
        elif cmd == "go":
            if self.page != "操作确认" or self.pos != (len(obj["steps"]) - 1) // 3:
                raise ValueError("请先核对目标和全部操作")
            validate(obj["target"], obj["steps"])
            if obj["target"] not in self.apps:
                raise ValueError("目标应用未安装")
            if self.background_seconds:
                raise ValueError("请先结束后台语音")
            if obj.get("job"):
                j = obj["job"]
                self.call("tasks", op="approve", id=j["id"], app=j["text"], _sid=self.sid)
            return "gesture:" + obj["target"]
