"""Touch UI for persistent agents. Import the database module only on first use."""

from datetime import datetime
from chat_ui import BG, CARD, MINT, TEXT, TEAL, MUTE, TINT, GOLD

HOME = "长期智能体"
ROLE = "角色主页"
PICK = "协作成员"
BOARD = "协作任务板"
RUN = "执行记录"
MAIL = "角色信箱"
SETUP = "身份与记忆"
ROUTE = "接力顺序"
AUTO = "自主交付"
PICKFILE = "选择材料"
AUTHOR = "新建角色"
SCREENS = (HOME, ROLE, PICK, BOARD, RUN, MAIL, SETUP, ROUTE, AUTHOR, AUTO, PICKFILE)


def when(stamp):
    return datetime.fromtimestamp(int(stamp)).strftime("%m/%d %H:%M")


def state(r):
    from agents import STATUS

    return STATUS[r["active"]] if r["active"] else "已启动" if r["enabled"] else "已停止"


def reviewed(d, pos):
    # Panel.detail lazily lays out six lines and one lookahead on each page.
    lines, more = d.get("_wrap", ([], []))
    return not more and bool(lines) and pos == (len(lines) - 1) // 6


class AgentsUI:
    def agents_content(self):
        p, d = self.page, self.item
        if p == "详情" and d.get("action") == "agents:next-review":
            self.detail()
            if reviewed(d, self.pos):
                self.actions[:] = [(xy, k) for xy, k in self.actions if k != "agents:next-review"]
                self.button((18, 327, 414, 392), "授权自主交付", "agents:submit", MINT, 21)
            return True
        if p not in SCREENS:
            return False
        from agents import STATUS, PRESETS

        def grid(entries, y=174):
            for i, (text, op, accent) in enumerate(entries):
                x = 17 + 306 * (i % 2)
                top = y + 74 * (i // 2)
                self.button((x, top, x + 299, top + 65), text, op, accent, 19)

        if p == HOME:
            rows = [
                (
                    r["name"] + "  ·  " + state(r),
                    f'{r["unread"]} 封未读  ·  {r["plans"]} 项计划  ·  ' + r["model"],
                    ("agents:role", r["id"]),
                )
                for r in d["roster"]
            ]
            if not rows:
                self.text(24, 116, "让每个角色保留自己的对话", 25, TEAL)
                self.text(24, 172, "先新建角色并启动，再保存计划或寄信。", 20, TEXT)
                self.text(24, 215, "启动不耗积分。每次后台执行前都会列出预算。", 18, MUTE)
            else:
                self.lab_rows(rows)
            self.box((196, 400, 445, 469), None, BG, 0)
            self.button((198, 403, 317, 467), "新建", "agents:new", MINT, 19)
            self.button((323, 403, 442, 467), "任务板", ("agents:board", None), TINT, 19)
        elif p == AUTHOR:
            self.lab_rows(
                [(n, t, ("agents:preset", i)) for i, (n, t) in enumerate(PRESETS)],
                ("自定义角色", "agents:create"),
            )
        elif p == ROLE:
            r = d["role"]
            self.text(22, 90, r["name"] + "  ·  " + state(r), 24, TEAL, 580)
            self.text(22, 133, r["duty"], 18, MUTE, 580)
            grid(
                [
                    ("写任务 / 继续对话", "agents:compose", MINT),
                    ("计划与记录", ("agents:board", r["id"]), TINT),
                    ("收件箱 · " + str(r["unread"]) + " 未读", "agents:inbox", CARD),
                    ("发件箱", "agents:outbox", CARD),
                    ("给其他角色写信", "agents:write", CARD),
                    ("身份与记忆", "agents:edit", CARD),
                    (
                        "停止角色" if r["enabled"] else "启动角色",
                        "agents:toggle",
                        GOLD if r["enabled"] else MINT,
                    ),
                    ("刷新进度", ("agents:role", r["id"]), TINT),
                ]
            )
        elif p == SETUP:
            r = d["role"]
            self.text(22, 96, r["name"] + "  ·  " + r["model"], 22, TEAL, 590)
            self.text(22, 137, "重置后不再引用旧对话，保留执行记录。", 18, MUTE, 590)
            grid(
                [
                    ("修改名字", "agents:name", CARD),
                    ("修改职责", "agents:duty", CARD),
                    ("编辑固定记忆", "agents:memory", TINT),
                    ("切换 1B / 2B", "agents:model", CARD),
                    ("查看完整档案", "agents:profile", CARD),
                    ("重置上下文", "agents:reset", GOLD),
                    ("最近六轮对话", "agents:context", TINT),
                    ("计划与记录", ("agents:board", r["id"]), CARD),
                ]
            )
        elif p == BOARD:
            self.lab_rows(
                [
                    (
                        "#" + str(c["id"]) + " · " + c["name"] + "  " + STATUS[c["state"]],
                        when(c["due"] or c["created"]) + "  " + c["body"],
                        ("agents:card", c["id"]),
                    )
                    for c in d["rows"]
                ],
                ("刷新任务板", ("agents:board", d["aid"])),
            )
        elif p == RUN:
            c = d["card"]
            self.text(20, 91, "计划 #" + str(c["id"]) + " · " + STATUS[c["state"]], 22, TEAL)
            self.box((17, 120, 623, 239), "agents:report", CARD)
            self.text(32, 151, c["body"], 20, TEXT, 560)
            self.text(
                32, 186, " → ".join(a["name"] for a in c["parts"]) or "未安排执行", 18, MUTE, 560
            )
            self.text(32, 218, "点开查看任务和各成员的完整回复", 16, TEAL)
            buttons = [("刷新状态", ("agents:card", c["id"]), TINT)]
            s = c["state"]
            if s == "draft":
                buttons.append(("安排执行", "agents:route", MINT))
            if s in ("running", "paused", "queued", "draft"):
                buttons.append(("取消计划", "agents:cancel", GOLD))
            if s == "queued":
                buttons.append(("暂停排队", "agents:pause", CARD))
            if s == "paused":
                buttons.append(("继续排队", "agents:resume", CARD))
            if s in ("done", "failed", "cancelled"):
                buttons.extend(
                    [("查看成果", "agents:report", MINT), ("另存为新计划", "agents:copy", CARD)]
                )
                if s == "done":
                    buttons[1] = ("继续对话", "agents:continue", MINT)
                    buttons.append(("转寄最终答复", "agents:forward", CARD))
            if s == "sending":
                buttons.append(("核对队列编号", "agents:resolve", CARD))
            grid(buttons, 259)
            self.text(
                21,
                437,
                when(c["due"] or c["created"])
                + "  "
                + (c["info"] or "后台任务可离开应用后再查看").splitlines()[0],
                17,
                MUTE,
                590,
            )
        elif p == MAIL:
            out = d["out"]
            self.lab_rows(
                [
                    (
                        ("寄给 " + l["receiver"] if out else "来自 " + l["sender"])
                        + (" · 已读" if l["seen"] else " · 未读")
                        + (" · 接力" if l["card"] else " · 本地"),
                        when(l["created"]) + "  " + l["body"],
                        ("agents:letter", l),
                    )
                    for l in d["rows"]
                ],
                ("写信", "agents:write"),
            )
        elif p == PICK:
            self.lab_rows(
                [
                    (r["name"] + "  ·  " + state(r), r["duty"], ("agents:picked", r["id"]))
                    for r in d["choices"]
                ]
            )
        elif p == ROUTE:
            self.text(22, 97, " → ".join(d["names"]), 23, TEAL, 595)
            self.text(
                22, 142, f'依次调用 {len(d["ids"])} 次 MAP，逐人转交上一份答复。', 18, TEXT, 590
            )

            grid(
                [
                    ("追加下一位", "agents:append", TINT),
                    ("撤回最后一位", "agents:pop", CARD),
                    ("立即执行", ("agents:review", 0), MINT),
                    ("5 分钟后", ("agents:review", 300), CARD),
                    ("1 小时后", ("agents:review", 3600), CARD),
                    ("自定分钟", "agents:later", CARD),
                ],
                186,
            )
            self.button(
                (17, 407, 622, 468), "自主交付  ·  自动复核并生成文件", "agents:auto", TINT, 20
            )
        elif p == PICKFILE:
            self.lab_rows(
                [
                    (r["name"], str(r["size"]) + " B", ("agents:source", r["name"]))
                    for r in d["rows"]
                ],
                ("不附文件", ("agents:source", "")),
            )
        elif p == AUTO:
            from agent_loop import CADENCES

            cfg = d["cfg"]
            count, _, label = CADENCES[cfg["schedule"]]
            self.text(
                21,
                89,
                " → ".join(d["names"]) + f'  ·  上限 {count * cfg["rounds"]} 次 MAP',
                21,
                TEAL,
                590,
            )
            self.text(
                21,
                135,
                "验收词  " + (cfg["terms"] or "未指定") + "    附件  " + (cfg["source"] or "无"),
                17,
                MUTE,
                590,
            )
            grid(
                [
                    (label, "agents:interval", TINT),
                    (f'每份最多 {cfg["rounds"]} 轮', "agents:budget", TINT),
                    ("验收词", "agents:keywords", CARD),
                    ("选择材料", "agents:files", CARD),
                    ("格式  ·  " + cfg["format"].upper(), "agents:format", CARD),
                    (
                        "板况采样  ·  " + ("开" if cfg["status"] else "关"),
                        "agents:sample",
                        TINT if cfg["status"] else CARD,
                    ),
                    ("延后开始", "agents:auto_later", CARD),
                    ("核对授权", ("agents:review", 0), MINT),
                ]
            )
        return True

    def agents_handle(self, key):
        d = self.item or {}
        if key == "back" and (self.page in SCREENS or self.page == "详情" and "agent_back" in d):
            key = d["agent_back"]
        op, value = key if isinstance(key, tuple) and len(key) == 2 else (key, None)
        if op == "lab:more" and self.page == HOME:
            self.lab_action("more")
            return True
        if not isinstance(op, str) or not op.startswith("agents:"):
            return False
        from agents import Board, MODELS, PRESETS, STATUS

        if not self.sid:
            self.sid = self.call("home")["session"]["id"]
        b = Board(self.call, self.sid)
        op = op[7:]
        aid = d.get("aid")
        role = ("agents:role", aid)

        def view(page, back="agents:home", **kwargs):
            self.goto(page, dict(agent_back=back, **kwargs))

        def go(event):
            self.agents_handle(event)

        def detail(title, body, button, action, back=None, **kw):
            back = back or "agents:restore"
            view(
                "详情",
                back,
                title=title,
                body=body,
                button=button,
                action=action,
                alt="返回",
                alt_action=back,
                source=(self.page, d, self.pos),
                **kw,
            )

        def prompt(action, title, start=""):
            self.lab_prompt("agents:" + action, title, start)

        def get(uid):
            r = next((r for r in b.roster() if r["id"] == uid), None)
            if not r:
                raise ValueError("请重新选择角色")
            return r

        def route(cid, ids):
            view(ROUTE, ("agents:card", cid), cid=cid, ids=ids, names=[get(i)["name"] for i in ids])

        def pick(mode, exclude):
            choices = [
                r
                for r in b.roster()
                if r["id"] not in exclude and (mode != "chain" or r["enabled"] and not r["active"])
            ]
            if not choices:
                raise ValueError("请先创建其他角色，接力还需启动并空闲")
            view(
                PICK,
                "agents:restore",
                mode=mode,
                choices=choices,
                source=(self.page, d, self.pos),
                aid=aid,
            )

        if op == "restore":
            self.page, self.item, self.pos = d["source"]
        elif op == "home":
            b.sync()
            view(HOME, "lab:more", roster=b.roster())
        elif op == "new":
            view(AUTHOR)
        elif op == "create":
            prompt("named", "名字，最多 20 个字")
        elif op == "named":
            from agents import clean

            d["new_name"] = clean(value, 20)
            prompt("created", "说明角色职责，最多 500 个字")
        elif op == "created":
            go(("agents:role", b.create(d["new_name"], value)))
        elif op == "preset":
            go(("agents:role", b.create(*PRESETS[value])))
        elif op == "role":
            b.sync()
            view(ROLE, role=get(value), aid=value)
        elif op == "toggle":
            if d["role"]["enabled"]:
                detail(
                    "停止角色",
                    "停止后仍可收信和查看记录。涉及此角色的整条接力将取消，已发出的请求仍可能计费。",
                    "停止并取消任务",
                    ("agents:stop", aid),
                )
            else:
                b.edit(aid, enabled=True)
                go(role)
        elif op == "stop":
            b.stop(value)
            go(("agents:role", value))
        elif op == "edit":
            view(SETUP, role, role=get(aid), aid=aid)
        elif op == "profile":
            r = d["role"]
            detail(
                r["name"],
                r["duty"] + "\n\n固定记忆\n" + (r["memory"] or "尚未填写"),
                "已查看",
                "agents:restore",
            )
        elif op == "context":
            lines = ["最近完成的对话排在前面。每次实际发送的历史以确认页为准。"]
            lines.extend("提问\n" + q + "\n答复\n" + r for q, r in b.context(aid))
            if len(lines) == 1:
                lines.append("暂无对话")
            detail(d["role"]["name"], "\n\n".join(lines), "已查看", "agents:restore")
        elif op == "reset":
            detail(
                "重置上下文",
                "清空固定记忆，以后只引用新的对话。已有计划、历史记录和信件仍保留。",
                "确认重置",
                ("agents:forget", aid),
            )
        elif op == "forget":
            b.edit(value, reset=True)
            go(("agents:role", value))
        elif op in ("name", "duty", "memory"):
            prompt(
                "set_" + op,
                {"name": "名字", "duty": "职责", "memory": "固定记忆，最多 400 字"}[op],
                d["role"][op],
            )
        elif op.startswith("set_") or op == "model":
            args = (
                {"model": MODELS[1 - MODELS.index(d["role"]["model"])]}
                if op == "model"
                else {op[4:]: value}
            )
            b.edit(aid, **args)
            go("agents:edit")
        elif op in ("compose", "continue"):
            if op == "continue":
                d["aid"] = d["card"]["parts"][-1]["aid"]
            prompt("plan", "保存给 " + get(d["aid"])["name"] + " 的计划，暂不调用模型")
        elif op == "plan":
            go(("agents:card", b.plan(aid, value)))
        elif op == "board":
            b.sync()
            view(
                BOARD,
                ("agents:role", value) if value else "agents:home",
                rows=b.cards(value),
                aid=value,
            )
        elif op == "card":
            b.sync()
            c = b.card(value)
            view(RUN, ("agents:board", c["owner"]), card=c, aid=c["owner"])
        elif op == "report":
            c = d["card"]
            body = [c["body"], c["info"]]
            for a in c["parts"]:
                body.append("【" + a["name"] + "】\n" + (a["reply"] or "暂无结果"))
            detail(STATUS[c["state"]], "\n\n".join(body), "已查看", "agents:restore")
        elif op == "copy":
            go(("agents:card", b.plan(aid, d["card"]["body"])))
        elif op == "cancel":
            detail(
                "取消整项计划",
                "已经发出的模型请求仍可能计费，尚未开始的成员将停止。",
                "确认取消",
                ("agents:cancelled", d["card"]["id"]),
            )
        elif op in ("pause", "resume", "cancelled"):
            cid = value if op == "cancelled" else d["card"]["id"]
            b.control(cid, "cancel" if op == "cancelled" else op)
            go(("agents:card", cid))
        elif op == "resolve":
            prompt("link", "在任务页核对后台编号后，输入数字")
        elif op == "link":
            if not value.isdecimal() or len(value) > 9:
                raise ValueError("请输入有效的任务编号")
            b.resolve(d["card"]["id"], int(value))
            go(("agents:card", d["card"]["id"]))
        elif op == "route":
            if not get(aid)["enabled"]:
                raise ValueError("请在角色主页启动该智能体")
            route(d["card"]["id"], [aid])
        elif op == "append":
            if len(d["ids"]) >= 3:
                raise ValueError("每次最多三人接力")
            pick("chain", d["ids"])
        elif op == "pop":
            if len(d["ids"]) > 1:
                route(d["cid"], d["ids"][:-1])
        elif op == "auto":
            from agent_loop import options

            view(
                AUTO,
                "agents:restore",
                source=(self.page, d, self.pos),
                cid=d["cid"],
                ids=d["ids"],
                names=d["names"],
                cfg=options(),
            )
        elif op in ("interval", "budget", "format"):
            from agent_loop import CADENCES, BUDGETS, FORMATS

            key, choices = {
                "interval": ("schedule", range(len(CADENCES))),
                "budget": ("rounds", BUDGETS),
                "format": ("format", FORMATS),
            }[op]
            cfg = d["cfg"]
            cfg[key] = choices[(choices.index(cfg[key]) + 1) % len(choices)]
        elif op == "sample":
            d["cfg"]["status"] = not d["cfg"]["status"]
        elif op == "keywords":
            prompt("terms", "词或字段=数值，空格分隔。填 - 清空", d["cfg"]["terms"])
        elif op == "terms":
            from agent_loop import check

            cfg = dict(d["cfg"], terms="" if value == "-" else value.strip())
            check(cfg)
            d["cfg"] = cfg
        elif op == "files":
            rows = self.call("files", op="list", _sid=b.sid)["files"]
            view(PICKFILE, "agents:restore", source=(self.page, d, self.pos), rows=rows)
        elif op == "source":
            d["source"][1]["cfg"]["source"] = value
            go("agents:restore")
        elif op in ("later", "auto_later"):
            prompt("minutes", "填入延迟分钟数，最多 10080 分钟")
        elif op in ("review", "minutes"):
            if op == "minutes" and (not value.isdecimal() or len(value) > 5):
                raise ValueError("请输入分钟数")
            delay = int(value) * 60 if op == "minutes" else value
            rev = b.preview(d["cid"], d["ids"], delay, auto=d.get("cfg"))
            x = rev["data"]
            parts = [
                x["name"],
                ("立即" if not delay else f"{delay // 60} 分钟后")
                + "按顺序执行一次，退出应用后继续。每人一次付费调用，上一人的回复会转给下一人。",
                "发送至 MAP 的任务\n" + x["question"],
            ]
            calls = len(x["chain"])
            if "auto" in x:
                from agent_loop import CADENCES

                cfg = x["auto"]["config"]
                count, interval, label = CADENCES[cfg["schedule"]]
                calls = count * cfg["rounds"]
                parts = [
                    x["name"] + " · " + label,
                    ("立即" if not delay else f"{delay // 60} 分钟后")
                    + "启动。"
                    + f'每份最多 {cfg["rounds"]} 轮，每轮一次 MAP，自动起草、复核和修正。'
                    + "退出后继续，可从任务板取消。",
                    "在本会话工作区新建 "
                    + str(count)
                    + " 份 agent-编号-序号."
                    + cfg["format"]
                    + "，不覆盖。文件可被工作区工具读取。发给 MAP 的资料和历史可能出现在结果中。",
                    "板况采样并发给 MAP  ·  "
                    + ("可用内存、剩余存储、运行秒数" if cfg["status"] else "关"),
                    f"授权时限为首次计划开始后 {1 + (count - 1) * interval / 3600:.2f} 小时。"
                    + "每份完成后按设定间隔排下一份。验收词  "
                    + (cfg["terms"] or "无"),
                    "发送至 MAP 的任务\n" + x["question"],
                ]
                if cfg["source"]:
                    parts.append("固定材料 · " + cfg["source"] + "\n" + x["auto"]["input"])
            for a in x["chain"]:
                parts.append(
                    a["name"]
                    + " · "
                    + a["model"]
                    + "\n"
                    + a["duty"]
                    + "\n固定记忆\n"
                    + (a["memory"] or "无")
                )
                parts.extend("历史提问\n" + q + "\n历史回复\n" + ans for q, ans in a["history"])
            detail(
                f'消耗个人额度 · 最多 {calls} 次 MAP',
                "\n\n".join(parts),
                "继续核对" if "auto" in x else "确认在后台执行",
                "agents:next-review" if "auto" in x else "agents:submit",
                review=rev,
            )
        elif op == "next-review":
            if not reviewed(d, self.pos):
                self.pos += 1
        elif op == "submit":
            if "auto" in d["review"]["data"] and not reviewed(d, self.pos):
                raise ValueError("请先核对完整的任务与权限")
            go(("agents:card", b.submit(d["review"])))
        elif op in ("inbox", "outbox"):
            b.sync()
            out = op == "outbox"
            view(MAIL, role, aid=aid, out=out, rows=b.letters(aid, out))
        elif op == "message":
            if self.page != "消息操作":
                raise ValueError("请先选择一条消息")
            if len(d["body"]) > 2000:
                raise ValueError("消息超过 2000 字，请先节选")
            if not b.roster():
                detail(
                    "还没有长期角色",
                    "请在当前会话新建角色。回来再次选这条消息即可交给角色。",
                    "前往新建",
                    "agents:new",
                )
                return True
            pick("message", [])
            self.item["sid"] = b.sid
        elif op == "save-message":
            if (
                self.page != "详情"
                or d.get("sid") != b.sid
                or str(self.call("home", _sid=b.sid)["session"]["id"]) != b.sid
                or d["name"] != get(aid)["name"]
            ):
                raise ValueError("会话或角色有变，请重新选择消息")
            go(("agents:card", b.plan(aid, d["message"])))
        elif op == "write":
            pick("mail", [aid])
        elif op == "forward":
            pick("forward", [d["card"]["parts"][-1]["aid"]])
        elif op == "picked":
            if d["mode"] == "chain":
                prev = d["source"][1]
                route(prev["cid"], prev["ids"] + [value])
            elif d["mode"] == "message":
                if d["sid"] != b.sid:
                    raise ValueError("请重新选择消息")
                r = get(value)
                message = d["source"][1]["body"]
                detail(
                    "交给 " + r["name"],
                    "保存为待核对计划，不调用模型。\n\n" + message,
                    "仅保存计划",
                    "agents:save-message",
                    aid=value,
                    sid=b.sid,
                    name=r["name"],
                    message=message,
                )
            elif d["mode"] == "forward":
                author = d["source"][1]["card"]["parts"][-1]
                detail(
                    "转寄给 " + get(value)["name"],
                    author["reply"],
                    "仅在本地转寄",
                    "agents:forwarded",
                    aid=author["aid"],
                    dst=value,
                )
            else:
                d["dst"] = value
                prompt("letter_text", "手写信件，发给 " + get(value)["name"] + "，仅本地保存")
        elif op == "forwarded":
            b.mail(aid, d["dst"], d["body"])
            go("agents:outbox")
        elif op == "letter_text":
            b.mail(aid, d["dst"], value)
            go("agents:outbox")
        elif op == "letter":
            if not d["out"]:
                b.read(aid, value["id"])
            detail(
                value["sender"] + " → " + value["receiver"],
                value["body"],
                "已查看" if d["out"] else "交给收信人处理",
                "agents:restore" if d["out"] else "agents:process",
                letter=value,
                aid=aid,
            )
        elif op == "process":
            l = d["letter"]
            text = "请分析以下来自 " + l["sender"] + " 的材料并给出回复。\n" + l["body"]
            go(("agents:card", b.plan(aid, text)))
        else:
            raise ValueError("未识别的智能体操作")
        return True
