"""Session-bound agent operations for the native app. No display dependencies."""

import json

from agents import Board, MODELS, PRESETS, STATUS, clean
from addons54 import row, page, positive


def _get(records, key):
    for record in records:
        if record["id"] == key:
            return record
    raise ValueError("当前会话没有这项记录，请刷新")


def _role(board, aid):
    role = _get(board.roster(), aid)
    rows = [
        row("新建计划", "a.plan", aid, "先保存草稿", input="想交给它做什么？"),
        row("任务板", "a.cards", aid, STATUS.get(role["active"], "暂无运行中的任务")),
        row("编辑角色", "a.edit", aid, role["model"]),
        row("最近对话", "a.history", aid, "查看上下文或重置记忆"),
        row("收信箱", "a.in", aid, f'{role["unread"]} 封未读'),
        row("发信箱", "a.out", aid),
        row("给其他成员写信", "a.contacts", aid, "只存本机"),
    ]
    if role["enabled"]:
        rows.append(
            row(
                "停止角色",
                "a.stop",
                aid,
                danger=True,
                confirm="同时取消该角色参与的任务，已发出的请求仍可能计费。",
            )
        )
    else:
        rows.insert(0, row("启动角色", "a.start", aid, "可接收计划，尚不调用模型"))
    return page(
        role["name"],
        rows,
        role["duty"] + "\n固定记忆\n" + (role["memory"] or "暂无"),
        "a.role",
        aid,
    )


def _card(board, cid):
    card = board.card(cid)
    state = card["state"]
    lines = [_get(board.roster(), card["owner"])["name"], card["body"]]
    if card["jid"]:
        lines.append("队列 #" + str(card["jid"]))
    if card["info"]:
        lines.append(card["info"])
    for part in card["parts"]:
        lines.append(part["name"] + "\n" + (part["reply"] or "暂无答复"))
    rows = []
    if state == "draft":
        rows.append(
            row("安排执行", "a.route", [cid, [card["owner"]], None], "单人、接力或自动交付")
        )
    elif state == "sending":
        rows.append(row("核对后台编号", "a.resolve", cid, input="输入对应任务编号"))
    elif state in ("queued", "running", "paused"):
        rows.append(row("刷新进度", "a.card", cid))
        if state == "paused":
            rows.append(row("恢复计划", "a.resume", cid, confirm="恢复这项已批准的任务？"))
        else:
            rows.append(row("暂停计划", "a.pause", cid))
    if state in ("draft", "queued", "running", "paused"):
        rows.append(
            row(
                "取消计划",
                "a.cancel",
                cid,
                danger=True,
                confirm="停止后续步骤，已发出的请求可能计费。",
            )
        )
    if state == "done" and card["parts"]:
        part = card["parts"][-1]
        rows.extend(
            [
                row("继续提问", "a.plan", part["aid"], part["name"], input="保存一条新计划"),
                row("转寄答复", "a.forward", cid, "选择本地收件人"),
            ]
        )
    rows.append(
        row("复制为新计划", "a.plan", card["owner"], input="修改后保存草稿", prefill=card["body"])
    )
    return page(STATUS[state], rows, "\n\n".join(lines), "a.card", cid)


def _review(packet):
    data = packet["data"]
    delay = packet["delay"]
    when = f"{delay // 60} 分钟后" if delay else "立即"
    lines = [data["name"], when + "启动，退出后继续。成员之间会传递答复。"]
    count = len(data["chain"])
    if "auto" in data:
        from agent_loop import CADENCES

        cfg = data["auto"]["config"]
        n, interval, label = CADENCES[cfg["schedule"]]
        count = n * cfg["rounds"]
        lines.extend(
            [
                f'{label}，每份最多 {cfg["rounds"]} 轮。有效期 {1 + (n - 1) * interval / 3600:.2f} 小时。',
                f'将新建 {n} 份 agent-编号-序号.{cfg["format"]}，工作区工具可读取。验收词 '
                + (cfg["terms"] or "无"),
                "发送板况 · " + ("可用内存、剩余存储、运行秒数" if cfg["status"] else "关"),
            ]
        )
        if cfg["source"]:
            lines.append("材料 · " + cfg["source"] + "\n" + data["auto"]["input"])
    lines.append("发送到 MAP 的任务\n" + data["question"])
    for a in data["chain"]:
        lines.append(f'{a["name"]} · {a["model"]}\n{a["duty"]}\n固定记忆\n' + (a["memory"] or "无"))
        lines.extend("历史提问\n" + q + "\n历史回复\n" + r for q, r in a["history"])
    arg = [packet["cid"], packet["ids"], data.get("auto", {}).get("config"), delay, packet["stamp"]]
    return page(
        "核对计划",
        [
            row(
                "批准后台执行",
                "a.submit",
                arg,
                f"最多 {count} 次 MAP",
                confirm=f"按核对内容发送给 MAP 并在后台执行？最多 {count} 次付费请求。",
            )
        ],
        "\n\n".join(lines),
    )


def _route(board, op, arg, text):
    from agent_loop import CADENCES, BUDGETS, FORMATS, options, check

    cid, ids, cfg, *extra = json.loads(arg)
    if (
        type(cid) != int
        or type(ids) != list
        or not 1 <= len(ids) <= 3
        or any(type(i) != int for i in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("接力成员无效")
    card = board.card(cid)
    if card["state"] != "draft" or ids[0] != card["owner"]:
        raise ValueError("请选择待执行的计划")
    if op == "a.terms":
        cfg["terms"] = "" if text == "-" else text.strip()
    if cfg is not None:
        check(cfg)
    if op == "a.submit":
        delay, stamp = extra
        packet = board.preview(cid, ids, delay, auto=cfg)
        if stamp != packet["stamp"]:
            raise ValueError("计划、历史或材料已变更，请重新核对")
        return _card(board, board.submit(packet))
    if op == "a.later":
        if not text.isdecimal() or len(text) > 5:
            raise ValueError("请输入 0 至 10080 分钟")
        return _review(board.preview(cid, ids, int(text) * 60, auto=cfg))
    if op == "a.review":
        return _review(board.preview(cid, ids, auto=cfg))
    if op == "a.sources" and cfg is not None:
        files = board.call("files", op="list", _sid=board.sid)["files"]
        rows = [row("不附材料", "a.route", [cid, ids, dict(cfg, source="")])]
        rows.extend(
            row(
                f["name"], "a.route", [cid, ids, dict(cfg, source=f["name"])], str(f["size"]) + " B"
            )
            for f in files
            if int(f["size"]) <= 6400
        )
        return page("选择材料", rows, "限 1600 字，核对批准后发送至 MAP。")
    roster = board.roster()
    names = " → ".join(_get(roster, i)["name"] for i in ids)
    route = [cid, ids, cfg]
    rows = [
        row("核对并立即执行", "a.review", route, "检查角色、历史与发送内容"),
        row("延迟执行", "a.later", route, "最长 7 天", input="延迟分钟数"),
    ]
    if len(ids) > 1:
        rows.append(row("移除末位成员", "a.route", [cid, ids[:-1], cfg]))
    if len(ids) < 3:
        rows.extend(
            row("加入 " + a["name"], "a.route", [cid, ids + [a["id"]], cfg], a["duty"][:60])
            for a in roster
            if a["enabled"] and not a["active"] and a["id"] not in ids
        )
    if cfg is None:
        rows.append(row("自动交付", "a.route", [cid, ids, options()], "多轮复核、定时生成文件"))
    else:
        for key, label, choices, hint in (
            ("schedule", "执行频率", range(len(CADENCES)), CADENCES[cfg["schedule"]][2]),
            ("rounds", "每份轮数", BUDGETS, str(cfg["rounds"])),
            ("format", "文件格式", FORMATS, cfg["format"]),
        ):
            next_value = choices[(choices.index(cfg[key]) + 1) % len(choices)]
            rows.append(
                row(
                    label,
                    "a.route",
                    [cid, ids, {**cfg, key: next_value}],
                    str(hint) + " · 点按切换",
                )
            )
        rows.extend(
            [
                row(
                    "附带板况",
                    "a.route",
                    [cid, ids, dict(cfg, status=not cfg["status"])],
                    "发送至 MAP" if cfg["status"] else "关",
                ),
                row(
                    "验收词",
                    "a.terms",
                    route,
                    cfg["terms"] or "无",
                    input="空格分隔，填 - 清空",
                    prefill=cfg["terms"],
                ),
                row("工作区材料", "a.sources", route, cfg["source"] or "无"),
                row("切回一次接力", "a.route", [cid, ids, None]),
            ]
        )
    return page("自动交付" if cfg else "安排接力", rows, names + "\n" + card["body"])


def _mail(board, op, arg, text):
    if op in ("a.write", "a.send"):
        aid, dst, *forward = json.loads(arg)
        if op == "a.send":
            card = board.card(forward[0])
            if card["state"] != "done" or card["parts"][-1]["aid"] != aid:
                raise ValueError("请重新选择答复")
            text = card["parts"][-1]["reply"]
        board.mail(aid, dst, text)
        op, arg = "a.out", str(aid)
    if op in ("a.contacts", "a.forward"):
        key = positive(arg)
        aid = key if op == "a.contacts" else board.card(key)["parts"][-1]["aid"]
        rows = []
        for person in board.roster():
            if person["id"] == aid:
                continue
            if op == "a.contacts":
                rows.append(
                    row(person["name"], "a.write", [aid, person["id"]], input="本地信件正文")
                )
            else:
                rows.append(
                    row(
                        person["name"],
                        "a.send",
                        [aid, person["id"], key],
                        confirm="将答复转寄给该成员？仅保存在本机。",
                    )
                )
        return page("选择收件人", rows, "" if rows else "请先添加其他成员")
    if op == "a.letter":
        aid, mid, out = json.loads(arg)
        letter = _get(board.letters(aid, out), mid)
        rows = []
        if not out:
            board.read(aid, mid)
            rows.append(
                row(
                    "保存为计划",
                    "a.plan",
                    aid,
                    "不会立即发送",
                    input="编辑收信人计划",
                    prefill="请分析以下来自 "
                    + letter["sender"]
                    + " 的材料并给出回复。\n"
                    + letter["body"],
                )
            )
        return page(letter["sender"] + " → " + letter["receiver"], rows, letter["body"])
    aid, out = positive(arg), op == "a.out"
    rows = [row("写信", "a.contacts", aid)]
    for item in board.letters(aid, out):
        name = item["receiver" if out else "sender"]
        rows.append(
            row(
                ("" if out or item["seen"] else "未读 · ") + name,
                "a.letter",
                [aid, item["id"], out],
                item["body"][:60],
            )
        )
    return page("发信箱" if out else "收信箱", rows, "", op, aid)


def handle(sid, op, arg, text, call):
    board = Board(call, sid)
    if op in ("agents", "a.cards", "a.card", "a.role", "a.in", "a.out"):
        board.sync()
    if op == "agents":
        rows = [
            row("新建角色", "a.new", hint="自定义或从模板创建"),
            row("全部计划", "a.cards", hint="进度、结果与接力"),
        ]
        for r in board.roster():
            status = STATUS.get(r["active"], "已启动" if r["enabled"] else "未启动")
            rows.append(
                row(
                    r["name"],
                    "a.role",
                    r["id"],
                    f'{status} · {r["plans"]} 个计划 · {r["unread"]} 封未读',
                )
            )
        return page("长期智能体", rows, "", op)
    if op == "a.new":
        rows = [row("自定义角色", "a.named", input="输入角色名，最多 20 字")]
        rows.extend(row(name, "a.preset", i + 1, duty) for i, (name, duty) in enumerate(PRESETS))
        return page("新建角色", rows)
    if op == "a.preset":
        return _role(board, board.create(*PRESETS[positive(arg) - 1]))
    if op == "a.named":
        return page(
            "自定义角色",
            [row("填写职责并保存", "a.create", clean(text, 20), input="职责，最多 500 字")],
            text,
        )
    if op == "a.create":
        return _role(board, board.create(arg, text))
    if op == "a.cards":
        owner = positive(arg) if arg else None
        rows = [
            row(c["name"] + " · " + STATUS[c["state"]], "a.card", c["id"], c["body"][:70])
            for c in board.cards(owner)
        ]
        return page("任务板", rows, "" if rows else "在角色中添加计划", op, arg)
    if op == "a.card":
        return _card(board, positive(arg))
    if op == "a.plan":
        return _card(board, board.plan(positive(arg), text))
    if op in ("a.cancel", "a.pause", "a.resume", "a.resolve"):
        cid = positive(arg)
        if op == "a.resolve":
            board.resolve(cid, positive(text))
        else:
            board.control(cid, op[2:])
        return _card(board, cid)
    if op in ("a.route", "a.sources", "a.terms", "a.later", "a.review", "a.submit"):
        return _route(board, op, arg, text)
    if op in ("a.in", "a.out", "a.letter", "a.contacts", "a.forward", "a.send", "a.write"):
        return _mail(board, op, arg, text)
    aid = positive(arg)
    if op == "a.history":
        history = board.context(aid)
        return page(
            "最近对话",
            [
                row(
                    "重置上下文",
                    "a.reset",
                    aid,
                    danger=True,
                    confirm="清空固定记忆，今后只引用新对话。已有记录保留。",
                )
            ],
            "\n\n".join("提问\n" + q + "\n答复\n" + r for q, r in history) or "暂无已完成的对话",
        )
    if op == "a.edit":
        r = _get(board.roster(), aid)
        return page(
            "编辑角色",
            [
                row("名字", "a.name", aid, r["name"], input="角色名", prefill=r["name"]),
                row(
                    "职责",
                    "a.duty",
                    aid,
                    r["duty"][:80],
                    input="职责，最多 500 字",
                    prefill=r["duty"],
                ),
                row(
                    "固定记忆",
                    "a.memory",
                    aid,
                    r["memory"][:80] or "未设置",
                    input="固定记忆，填 - 清空",
                    prefill=r["memory"],
                ),
                row("切换模型", "a.model", aid, r["model"]),
            ],
            "",
            op,
            aid,
        )
    if op == "a.stop":
        board.stop(aid)
    elif op == "a.start":
        board.edit(aid, enabled=True)
    elif op in ("a.name", "a.duty", "a.memory"):
        board.edit(aid, **{op[2:]: "" if op == "a.memory" and text == "-" else text})
    elif op == "a.reset":
        board.edit(aid, reset=True)
    elif op == "a.model":
        current = _get(board.roster(), aid)["model"]
        board.edit(aid, model=MODELS[1 - MODELS.index(current)])
    elif op != "a.role":
        raise ValueError("未知智能体操作")
    return _role(board, aid)
