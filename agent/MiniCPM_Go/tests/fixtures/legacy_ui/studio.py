"""Additional on-device views. No shell or permission is reachable from model tools."""

import time
from chat_ui import BG, CARD, MINT, TEXT, TEAL, MUTE, TINT, GOLD, RED, ChatUI
import background

HUB = "扩展中心"
EDITOR = "键入"
PTY = "交互终端"
MODULES = [
    ("智能团队", "分工、复核与汇总", "tasks", "teams"),
    ("插件市场", "安装与管理技能", "tools", "market"),
    ("社区精选", "浏览与导入模板", "chat", "community"),
    ("导入与分享", "工作区文件互换", "folder", "exchange"),
    ("悬浮读屏", "跨应用伙伴与点按", "go", "lens"),
    ("Linux Shell", "本机交互终端", "key", "local"),
    ("SSH 主机", "终端和 SFTP 传输", "stats", "hosts"),
    ("设备检测", "声音、回声与相机", "camera", "devices"),
    ("快捷操作", "板况与电脑任务", "plus", "quick"),
]
KEYS = ("input_text", "pinyin", "candidate", "language", "upper", "note_mode")


def hosts():
    data = background.load(background.UI / "hosts.json")
    if not isinstance(data, list):
        return []
    from console import endpoint

    clean = []
    for row in data[:24]:
        if not isinstance(row, str):
            continue
        try:
            endpoint(row)
        except ValueError:
            continue
        if row not in clean:
            clean.append(row)
    return clean


class Studio:
    def studio_close(self):
        if self.sh:
            self.sh.close()
            self.sh = None

    def studio_poll(self, now):
        dirty = False
        if self.sh and now >= getattr(self, "next_drain", 0):
            self.next_drain = now + 0.18
            dirty = self.sh.drain() and self.page == PTY
        if self.sync and not self.sync.is_alive():
            self.sync = None
            ok, msg = self.lab_outcome
            self.banner = msg[:38]
            if self.page == "社区精选" and ok:
                self.lab_action("community")
            if self.page == "设备检测":
                self.item["message"] = msg
            self.node_poll(ok)
            dirty = True
        return dirty

    def run_async(self, func):
        if self.sync:
            raise ValueError("上次操作尚未结束")
        import threading

        def run():
            try:
                self.lab_outcome = (True, func())
            except ValueError as e:
                self.lab_outcome = (False, str(e)[:95])
            except Exception:
                self.lab_outcome = (False, "操作未完成，请检查设备或网络")

        self.lab_outcome = (False, "操作未完成")
        self.sync = threading.Thread(target=run, daemon=True)
        self.sync.start()

    def library(self):
        from extensions import Library

        if not self.sid:
            self.sid = self.call("home")["session"]["id"]
        return Library(self.call, self.sid)

    def lab_prompt(self, action, title, draft="", private=False):
        saved = {k: getattr(self, k) for k in KEYS}
        source = (self.page, self.item, self.pos)
        self.goto(
            EDITOR, dict(source=source, commit=action, saved=saved, title=title, private=private)
        )
        self.input_text = draft
        self.language = "EN" if action in ("command", "host", "password") else "中"
        self.pinyin = ""
        self.upper = self.note_mode = False
        self.candidate = 0

    def lab_input(self):
        hide = self.item["private"]
        real = self.input_text
        if hide:
            self.input_text = "•" * len(real)
        try:
            ChatUI.input_page(self)
        finally:
            self.input_text = real
        if not self.pinyin:
            self.box((3, 114, 637, 170), "noop", BG)
            if self.item["commit"] in ("command", "password"):
                row = (
                    ("|", "*", "%", "'", '"', "$", "~", "<", ">", ";")
                    if not self.item.get("sym")
                    else ("{", "}", "\\", "^", ",", "`", "!", "?", "[", "]")
                )
                for i, c in enumerate(row):
                    self.button((5 + i * 56, 116, 57 + i * 56, 168), c, ("type", c), TINT, 22)
                self.button((566, 116, 633, 168), "符号", "lab:sym", CARD, 18)
            else:
                self.text(20, 142, self.item["title"], 18, MUTE, 460)
                self.button((501, 116, 627, 168), "清空", "lab:clear", CARD, 18)
        self.button(
            (415, 391, 631, 467),
            "送入终端" if self.item["commit"] in ("command", "password") else "继续",
            "send",
            MINT,
            20,
        )

    def studio_handle(self, key):
        if self.page == EDITOR and key not in ("stop", "exit", "end-bg"):
            if key == "lab:sym":
                self.item["sym"] = not self.item.get("sym")
                return True
            if key == "lab:clear":
                self.input_text = self.pinyin = ""
                return True
            if key not in ("send", "back", "首页"):
                if key not in ("compose", "compose_note"):
                    self.edit(key)
                return True
            form = self.item
            if key == "send" and self.pinyin:
                raise ValueError("请先选字或按空格")
            value = self.input_text
            if (
                key == "send"
                and not value.strip()
                and form["commit"] not in ("command", "password", "goal")
            ):
                raise ValueError("请输入内容")
            self.__dict__.update(form["saved"])
            self.page, self.item, self.pos = form["source"]
            if key == "首页":
                self.goto("首页")
            elif key == "send":
                try:
                    self.lab_action(form["commit"], value)
                except (ValueError, OSError):
                    if not form["private"] and form["commit"] != "command":
                        self.lab_prompt(form["commit"], form["title"], value)
                    raise
            return True
        if key == "back" and self.page == "进阶工具":
            self.lab_action("home")
            return True
        if (
            key == "back"
            and self.page == "详情"
            and (self.item or {}).get("alt_action") == "lab:return"
        ):
            self.lab_action("return")
            return True
        if isinstance(key, str) and key.startswith("lab:"):
            self.lab_action(key[4:])
            return True
        if isinstance(key, tuple) and key[0] == "lab":
            self.lab_action(*key[1:])
            return True
        if key == "back" and self.page in (
            HUB,
            "SSH 主机",
            "设备检测",
            "悬浮读屏",
            "社区精选",
            "导入与分享",
            "安装预览",
            "选择文件",
            "插件市场",
            "智能团队",
            "插件详情",
            "交互终端",
            "终端启动",
            "分享确认",
            "新建扩展",
            "选择模板",
        ):
            self.lab_action((self.item or {}).get("parent", "home"))
            return True
        return False

    def lab_rows(self, entries, foot=None):
        pages = max(1, (len(entries) + 3) // 4)
        self.pos = max(0, min(self.pos, pages - 1))
        for i, (title, note, key) in enumerate(entries[self.pos * 4 : self.pos * 4 + 4]):
            y = 73 + i * 81
            self.box((17, y, 623, y + 73), key, CARD, 16)
            self.text(33, y + 22, title, 21, TEXT, 523)
            self.text(33, y + 53, note, 16, MUTE, 530)
            self.glyph("arrow", 591, y + 36, MINT, 19)
        if not entries:
            self.text(26, 160, "这里还没有内容", 22, MUTE)
        self.pager(pages)
        if foot:
            self.button((200, 403, 440, 467), foot[0], foot[1], MINT, 19)

    def studio_content(self):
        p, d = self.page, self.item or {}
        if p == EDITOR:
            self.lab_input()
        elif p == "进阶工具":
            entries = (
                ("长期智能体", "记忆、信箱和计划", "tasks", "agents:home"),
                ("代码插件", "Node.js 与 Lua 插件", "key", "plugin:home"),
                ("自托管社区", "账号、分享与导入", "chat", "community:home"),
                (
                    "独占悬浮",
                    "试验开关 · " + ("已开启" if self.pet.data.get("exclusive") else "已关闭"),
                    "go",
                    "lab:exclusive",
                ),
                ("通话音频", "双工处理与本地检测", "camera", "lab:audio"),
                ("远程主机", "SSH 与 SFTP 文件传输", "stats", "lab:hosts"),
            )
            for i, (name, note, icon, key) in enumerate(entries):
                x, y = 17 + i % 2 * 306, 76 + i // 2 * 131
                self.box((x, y, x + 299, y + 119), key, CARD, 20)
                tint, col = ((TINT, MINT), ("#E7EDFE", "#395CAD"), ("#FFEDD8", "#AA5A11"))[i // 2]
                self.box((x + 15, y + 15, x + 59, y + 59), None, tint, 14)
                self.glyph(icon, x + 37, y + 37, col, 24)
                self.text(x + 72, y + 37, name, 22, TEXT, 214)
                self.text(x + 17, y + 87, note, 18, MUTE, 270)
        elif p == HUB:
            for i, (name, note, icon, key) in enumerate(MODULES):
                x, y = 17 + i % 3 * 205, 77 + i // 3 * 131
                self.box((x, y, x + 195, y + 119), "lab:" + key, CARD, 20)
                tint, col = ((TINT, MINT), ("#E7EDFE", "#395CAD"), ("#FFEDD8", "#AA5A11"))[i % 3]
                self.box((x + 14, y + 14, x + 56, y + 56), None, tint, 14)
                self.glyph(icon, x + 35, y + 35, col, 24)
                self.text(x + 65, y + 35, name, 20, TEXT, 125)
                self.text(x + 16, y + 86, note, 17, MUTE, 168)
        elif p in ("智能团队", "插件市场", "社区精选", "选择模板"):
            entries = []
            for row in d["rows"]:
                tag = (
                    row.get("source", "")
                    if p in ("社区精选", "选择模板")
                    else ("已启用" if row.get("enabled") else "待启用")
                )
                mode = {"parallel": "并行", "pipeline": "流水线", "prompt": "提示词"}.get(
                    row.get("mode"), "对话"
                )
                entries.append(
                    (
                        row["name"],
                        tag + " · " + mode + " · " + row.get("description", ""),
                        ("lab", "inspect", row),
                    )
                )
            footer = {
                "智能团队": ("组建团队", "lab:create_team"),
                "插件市场": ("导入或新建", "lab:exchange"),
                "社区精选": ("从 dsh-Go 更新" if not self.sync else "更新中…", "lab:sync"),
            }.get(p)
            self.lab_rows(entries, footer)
        elif p in ("插件详情", "安装预览"):
            row = d["row"]
            self.text(21, 99, row["name"], 24, TEAL, 595)
            roles = row.get("roles", [])
            self.text(
                22,
                138,
                " · ".join(str(s) for s in roles) if roles else row.get("description", "单次调用"),
                18,
                MUTE,
                590,
            )
            body = row.get("instruction") or row.get("description") or "可保存到工作区"
            self.box((17, 165, 623, 301), "lab:full", CARD)
            for i in range(3):
                self.text(32, 191 + i * 31, body[i * 28 : i * 28 + 28], 19, TEXT, 557)
            self.text(32, 283, "点此查看全文", 14, MINT)
            if p == "安装预览":
                self.text(21, 349, "只保存数据，插件导入后默认关闭。", 19, MUTE, 600)
                self.button((18, 399, 622, 467), "导入当前工作区", "lab:install", MINT)
            else:
                self.button((18, 317, 313, 382), "导出分享包", "lab:export", CARD, 19)
                self.button(
                    (324, 317, 622, 382),
                    "停用" if row["enabled"] else "启用",
                    "lab:enable",
                    TINT,
                    19,
                )
                if not row["builtin"]:
                    self.button((18, 397, 167, 467), "移除", "lab:delete", CARD, 18)
                self.button(
                    (177 if not row["builtin"] else 18, 397, 622, 467),
                    "输入任务" if row["enabled"] else "启用后运行",
                    "lab:task",
                    MINT,
                    21,
                )
        elif p == "导入与分享":
            self.lab_rows(
                [
                    ("导入文件", "预览工作区的 JSON、分享包或 Markdown", "lab:files"),
                    ("新建插件", "编写可复用的提示模板", "lab:create"),
                    ("导出本会话", "预览后另存为本地分享文件", "lab:share"),
                    ("浏览社区", "离线精选与 dsh-Go 在线模板", "lab:community"),
                ]
            )
        elif p == "选择文件":
            self.lab_rows(
                [(n, "查看文件中的可导入条目", ("lab", "preview", n)) for n in d["files"]]
            )
        elif p == "新建扩展":
            self.lab_rows(
                [
                    ("并行协作", "多名成员独立分析后交叉复核", ("lab", "name", "parallel")),
                    ("流水线", "按步骤接力，再由审核员检查", ("lab", "name", "pipeline")),
                    ("单个插件", "只调用一次文字模型", ("lab", "name", "prompt")),
                ]
            )
        elif p == "悬浮读屏":
            enabled = self.pet.data["overlay"]
            self.box((17, 77, 623, 179), "lab:toggle", TINT if enabled else CARD)
            self.text(35, 106, "跨应用悬浮伙伴", 22, TEAL)
            self.text(35, 148, "桌面和托管应用可用，拖动可移动", 17, MUTE, 420)
            self.button(
                (460, 96, 610, 160), "已开启" if enabled else "点击开启", "lab:toggle", MINT, 19
            )
            self.box((17, 193, 623, 314), "lab:question", CARD)
            self.text(35, 222, "读屏时想问什么？", 20)
            self.text(35, 262, d["goal"] or "描述页面，定位返回按钮", 18, MUTE, 554)
            self.text(35, 295, "点这里修改提问", 15, TEAL)
            self.text(22, 347, "长按悬浮伙伴，先看预览。确认发送后才会上传单帧。", 18, MUTE, 604)
            self.text(22, 381, "屏幕变化时取消点按。独占悬浮请在进阶工具单独开启。", 18, MUTE, 604)
            self.button((17, 406, 313, 467), "宠物小屋", "pet:open", CARD, 19)
            self.button((325, 406, 623, 467), "手势编排", "屏幕操作", TINT, 19)
        elif p == "SSH 主机":
            self.lab_rows(
                [
                    (name, "手动连接 · 首次连接请核对指纹", ("lab", "connect", name))
                    for name in hosts()
                ],
                ("添加主机", "lab:addhost"),
            )
        elif p == "终端启动":
            self.text(20, 104, d["target"] or "本机 Linux Bash", 25, TEAL, 590)
            for i, line in enumerate(
                (
                    "使用独立低权限用户，支持交互命令和管道。",
                    "终端不接收模型指令。请自己核对每条命令。",
                    "首次 SSH 连接请核对指纹。密码用「密文」键输入。",
                    "离开本页会话保留，退出应用或满 30 分钟时关闭。",
                )
            ):
                self.text(22, 170 + 44 * i, line, 19, MUTE, 593)
            if d["target"]:
                self.text(
                    22, 347, "SFTP 可用 ls、get、put，传输目录与本机 Bash 共用。", 17, MUTE, 595
                )
                self.button((18, 388, 199, 465), "移除地址", "lab:forget", CARD, 19)
                self.button((209, 388, 407, 465), "SFTP 文件", "lab:sftp", TINT, 19)
                self.button((417, 388, 622, 465), "连接 SSH", "lab:start", MINT, 19)
            else:
                self.button((18, 388, 622, 465), "启动 Bash", "lab:start", MINT)
        elif p == PTY:
            self.shell_view()
        elif p == "设备检测":
            self.text(20, 99, "本地声画检测", 24, TEAL)
            self.text(20, 141, "会短暂启用所选设备。只显示统计，不上传或保存内容。", 18, MUTE, 604)
            self.box((17, 175, 623, 325), None, CARD)
            for i, line in enumerate(d.get("message", "请选择一项，确认后开始。").splitlines()[:4]):
                self.text(32, 203 + 31 * i, line, 18, TEXT, 564)
            self.button((17, 368, 314, 455), "声音与回声", ("lab", "test", "audio"), MINT, 21)
            self.button((326, 368, 623, 455), "摄像头", ("lab", "test", "camera"), CARD, 21)
        else:
            return False
        return True

    def shell_view(self):
        sh = self.sh
        if not sh:
            self.button((18, 168, 622, 275), "启动终端", "lab:local", MINT)
            return
        self.box((12, 70, 628, 329), None, "#102B36", 15)
        self.text(
            24,
            90,
            ("SFTP " if sh.remote and sh.sftp else "")
            + (sh.remote or "本地 Bash")
            + "    ·    "
            + ("已结束" if sh.fd is None else "运行中"),
            16,
            "#7CE9CA",
            578,
        )
        lines = sh.lines()
        self.pos = min(self.pos, max(0, (len(lines) - 1) // 9))
        count = len(lines) - self.pos * 9
        for i, line in enumerate(lines[max(0, count - 9) : count]):
            self.text(23, 117 + i * 24, line, 17, "#EAF6F8", 590)
        for i, (name, cmd) in enumerate(
            (
                ("上翻", "up"),
                ("下翻", "down"),
                ("Ctrl+C", "int"),
                ("Tab", "tab"),
                ("↑", "last"),
                ("回车", "enter"),
            )
        ):
            x = 14 + i * 103
            self.button((x, 337, x + 96, 386), name, "lab:" + cmd, CARD, 17)
        for i, (name, cmd) in enumerate((("断开", "close"), ("密文", "secret"), ("输入", "input"))):
            x = 14 + i * 206
            self.button((x, 398, x + 199, 465), name, "lab:" + cmd, MINT if i == 2 else CARD, 20)

    def lab_action(self, op, value=None):
        if op == "auto-goal":
            return self.operator_goal(value)
        if op == "vision-goal":
            return self.visual_goal(value)
        if op == "nodeinput":
            return self.node_submit(value)
        if op == "paircode":
            return self.claim(value)
        if op.startswith("agents:"):
            return self.agents_handle((op, value))
        if op.startswith("plugin:"):
            return self.plugins_handle(("plugin", op[7:], value))
        d = self.item or {}
        page = self.page

        def view(name, parent="home", **info):
            self.goto(name, dict(parent=parent, **info))

        def confirm(title, body, action, button="确认", **kw):
            self.goto(
                "详情",
                dict(
                    title=title,
                    body=body,
                    button=button,
                    action="lab:" + action,
                    alt="取消",
                    alt_action="lab:return",
                    source=(page, d, self.pos),
                    **kw,
                ),
            )

        if op == "home":
            view(HUB, "features")
        elif op == "more":
            view("进阶工具")
        elif op == "exclusive":
            active = self.pet.data.get("exclusive", False)
            confirm(
                "独占应用的悬浮伙伴",
                "适配本机图形层。在支持的独占应用中只显示宠物，不接管触控。\n\n宠物下方的按钮仍能被点到。图层忙时自动跳过。与普通悬浮开关分开。",
                "switch-exclusive",
                "关闭" if active else "试用独占悬浮",
                enable=not active,
            )
        elif op == "switch-exclusive":
            self.pet.data["exclusive"] = d["enable"]
            self.pet._save()
            if self.pet.write_failed:
                self.pet.data["exclusive"] = not d["enable"]
                raise ValueError("未能保存设置")
            self.lab_action("more")
        elif op == "audio":
            media = getattr(self.live, "media", None)
            if media is not None:
                status = (
                    "本次通话正在使用双工回声消除。"
                    if getattr(media, "duplex", None)
                    else "本次通话的双工模块未就绪。兼容模式下，播放声音时会暂停上传麦克风声音。"
                )
            else:
                try:
                    from duplex import bind

                    bind()
                    status = "原生双工模块已安装。通话时优先使用回声消除，支持双方同时说话。设备无法打开时尝试兼容模式。"
                except (OSError, ImportError, AttributeError):
                    status = "双工模块不可用。兼容模式下，播放声音时会暂停上传麦克风声音，暂不支持同时说话。"
            confirm(
                "通话音频",
                status + "\n\n设备检测只在本机进行，需另行确认。",
                "devices",
                "打开设备检测",
            )
        elif op == "features":
            self.goto("功能", dict(back="首页"))
        elif op == "quick":
            self.goto("快捷", dict(back=HUB))
        elif op == "return":
            self.page, self.item, self.pos = d["source"]
        elif op == "delegate":
            self.lab_action("teams")
            self.item["draft"] = d["body"][:3000]
        elif op in ("market", "teams"):
            rows = self.library().catalog()
            if op == "teams":
                rows = [r for r in rows if r["kind"] == "team"]
            view("智能团队" if op == "teams" else "插件市场", rows=rows)
        elif op == "community":
            view("社区精选", rows=self.library().community())
        elif op == "sync":
            lib = self.library()
            self.run_async(lambda: "已更新 " + str(lib.refresh_community()) + " 条精选")
        elif op == "exchange":
            view("导入与分享")
        elif op == "files":
            view("选择文件", "exchange", files=self.library().sources())
        elif op == "preview":
            view("选择模板", "files", file=value, rows=self.library().preview(value))
        elif op == "inspect":
            if page in ("选择模板", "社区精选"):
                view(
                    "安装预览",
                    "community" if page == "社区精选" else "files",
                    row=value,
                    file=d.get("file"),
                    index=d["rows"].index(value),
                )
            else:
                view(
                    "插件详情",
                    "teams" if page == "智能团队" else "market",
                    row=value,
                    draft=d.get("draft", ""),
                )
        elif op == "install":
            lib = self.library()
            row = (
                lib.import_file(d["file"], d["index"], d["row"]["digest"])
                if d["file"]
                else lib.import_community(d["row"]["digest"])
            )
            if row.get("file"):
                self.goto("文件")
                self.banner = "已保存 " + row["file"]
            else:
                view("插件详情", "market", row=row)
        elif op == "full":
            confirm(d["row"]["name"], d["row"]["instruction"], "return", "已查看")
        elif op == "enable":
            r = d["row"]
            self.library().enable(r["id"], not r["enabled"])
            r["enabled"] = not r["enabled"]
        elif op == "delete":
            confirm(
                "移除自定义扩展",
                d["row"]["name"] + " 将从当前会话移除，已导出文件不受影响。",
                "remove",
                "确认移除",
                uid=d["row"]["id"],
            )
        elif op == "remove":
            self.library().remove(d["uid"])
            self.lab_action("market")
        elif op == "export":
            name = self.library().export(d["row"]["id"])
            self.goto("文件")
            self.banner = "保存到工作区 " + name
        elif op == "share":
            text = self.library().chat_preview()
            confirm("检查分享内容 · 仅保存到工作区", text, "savechat", "保存分享包")
        elif op == "savechat":
            name = self.library().share_chat(d["body"])
            self.goto("文件")
            self.banner = "保存到工作区 " + name
        elif op in ("create", "create_team"):
            view("新建扩展", "exchange")
        elif op == "name":
            self.item["mode"] = value
            self.lab_prompt("named", "给扩展起一个名字")
        elif op == "named":
            self.item["name"] = value
            self.lab_prompt("instruction", "输入应当执行的文字任务或目标")
        elif op == "instruction":
            row = self.library().create(d["name"], value, d["mode"])
            view("插件详情", "market", row=row)
        elif op == "task":
            if not d["row"]["enabled"]:
                raise ValueError("请先启用该扩展")
            self.lab_prompt("review", "新任务，或使用已填入的消息", d.get("draft", "")[:3000])
        elif op == "review":
            r = d["row"]
            times = len(r["roles"]) + 3 if r["kind"] == "team" else 1
            confirm(
                r["name"] + " · 预计 " + str(times) + " 次调用",
                "将发送任务和扩展指令至 MAP，消耗个人额度。\n任务为 "
                + value
                + "\n指令为 "
                + r["instruction"],
                "submit",
                "确认并在后台执行",
                row=r,
                task=value,
            )
        elif op == "submit":
            lib = self.library()
            fresh = next((r for r in lib.catalog() if r["id"] == d["row"]["id"]), None)
            if not fresh or fresh["digest"] != d["row"]["digest"]:
                raise ValueError("扩展已更新，请重新选择")
            lib.run(fresh["id"], d["task"])
            self.goto("任务")
        elif op == "lens":
            config = background.load(background.UI / "screen-goal.json")
            view("悬浮读屏", goal=config.get("goal", "") if isinstance(config, dict) else "")
        elif op == "toggle":
            s = self.pet.data
            s["overlay"] = not s["overlay"]
            if s["overlay"]:
                s["until"] = 0
            self.pet._save()
            if self.pet.write_failed:
                s["overlay"] = not s["overlay"]
                raise ValueError("无法保存悬浮设置")
        elif op == "question":
            self.lab_prompt("goal", "只在确认发送屏幕时使用，留空恢复默认", d["goal"])
        elif op == "goal":
            if len(value) > 96:
                raise ValueError("问题过长，最多 96 个字")
            background.save(background.UI / "screen-goal.json", {"goal": value.strip()})
            self.lab_action("lens")
        elif op == "hosts":
            view("SSH 主机")
        elif op == "addhost":
            self.lab_prompt("host", "例如 user@192.168.1.20:22，不填写密码")
        elif op == "host":
            from console import endpoint

            endpoint(value)
            entries = hosts()
            value = value.strip()
            if value not in entries:
                if len(entries) >= 24:
                    raise ValueError("主机数量已满")
                background.save(background.UI / "hosts.json", entries + [value])
            self.lab_action("hosts")
        elif op == "forget":
            background.save(background.UI / "hosts.json", [n for n in hosts() if n != d["target"]])
            self.lab_action("hosts")
        elif op in ("local", "connect"):
            if self.sh:
                view(PTY)
                if op == "connect" and self.sh.remote != value:
                    self.banner = "请先断开已有终端"
            else:
                view("终端启动", "hosts" if value else "home", target=value or "")
        elif op in ("start", "sftp"):
            if self.sh:
                raise ValueError("已有会话")
            if (self.live and self.live.active) or background.remaining():
                raise ValueError("请先结束语音")
            from console import Console

            self.sh = Console(d["target"], sftp=op == "sftp")
            view(PTY)
        elif op == "close":
            parent = "hosts" if self.sh and self.sh.remote else "home"
            self.studio_close()
            self.lab_action(parent)
        elif op in ("secret", "input"):
            self.lab_prompt(
                "password" if op == "secret" else "command", "输入一行", private=op == "secret"
            )
        elif op in ("password", "command", "int", "tab", "last", "enter"):
            if not self.sh:
                raise ValueError("请先启动终端")
            self.sh.write(
                {"int": "\x03", "tab": "\t", "last": "\x1b[A", "enter": "\r"}.get(
                    op, (value or "") + "\r"
                )
            )
            self.pos = 0
        elif op == "up":
            self.pos += 1
        elif op == "down":
            self.pos = max(0, self.pos - 1)
        elif op == "devices":
            view("设备检测")
        elif op == "test":
            desc = (
                "麦克风将录入约 2 秒环境音，并在板上播放短促低幅测试音。"
                if value == "audio"
                else "将开启摄像头约 2 秒。请将镜头朝向空白处。"
            )
            confirm(
                "确认在本机测试",
                desc + "\n仅计算统计量，不保存和上传音频或图片。",
                "probe",
                "开始检测",
                mode=value,
            )
        elif op == "probe":
            if (self.live and self.live.active) or background.remaining():
                raise ValueError("请先结束语音")
            from media_diag import measure

            self.run_async(lambda: measure(d["mode"]))
            view("设备检测", message="检测进行中，请保持当前应用打开。")
        else:
            raise ValueError("不支持的操作")
