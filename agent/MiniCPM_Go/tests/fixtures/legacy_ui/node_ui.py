"""User-initiated dsh-Go plugin sessions on the small screen."""

from chat_ui import CARD, MINT, MUTE, TEXT, TINT
import re

HOME = "Node.js 插件"
KINDS = {
    "tool": "工具",
    "panels": "面板",
    "turn.note": "回合注记",
    "composer.actions": "输入操作",
    "composer.tools": "输入工具",
    "composer.strip": "状态条",
    "session.actions": "会话操作",
    "message.actions": "消息操作",
}


def text_of(value):
    if isinstance(value, dict):
        value = value.get("zh", value.get("en", ""))
    if type(value) not in (str, int, float, bool):
        return ""
    return "".join(c for c in str(value) if c.isprintable() or c in "\n\t")[:16384]


def presentation(answer, request):
    from node_plugins import encode

    lines, choices = [], []
    data = answer.get("data")

    def value(v):
        if isinstance(v, dict) and isinstance(v.get("$"), str):
            path = v["$"].split(".")
            v = data if path[0] == "data" else None
            for part in path[1:]:
                v = v.get(part) if isinstance(v, dict) else None
        return text_of(v)

    def visit(node, depth=0):
        if depth > 20 or len(lines) > 155:
            return
        if isinstance(node, list):
            for line in node:
                visit(line, depth + 1)
        if not isinstance(node, dict):
            return
        content = "  ".join(
            t
            for t in (
                value(node.get(attr))
                for attr in ("title", "label", "text", "description", "value", "subtitle", "body")
            )
            if t
        )
        if content:
            lines.append(content)
        action = node.get("action")
        if type(action) == str:
            action = {"id": action}
        if isinstance(action, dict) and text_of(action.get("id")) and len(choices) < 24:
            args = dict(request, action=text_of(action["id"]), value=action.get("args"))
            choices.append((content or args["action"], args))
        for key in (
            "items",
            "children",
            "actions",
            "content",
            "rows",
            "tabs",
            "fields",
            "sections",
            "body",
            "child",
        ):
            visit(node.get(key), depth + 1)

    if "notes" in answer and answer["notes"]:
        lines = [text_of(v) for v in answer["notes"] if text_of(v)]
    elif "effects" in answer:
        effects = answer["effects"]
        for it in effects if type(effects) == list else []:
            if (
                type(it) == dict
                and it.get("type") in ("insert", "copy", "toast")
                and text_of(it.get("text"))
            ):
                lines.append(text_of(it["text"]))
                if it["type"] in ("insert", "copy"):
                    break
    elif "result" in answer:
        lines.append(text_of(answer["result"]) or encode(answer["result"]))
    if "view" in answer:
        visit(answer["view"])
    if not lines and data:
        lines.append(text_of(data) or encode(data))
    body = "\n".join(lines).strip()
    if not body or len(body.encode()) > 47000:
        raise ValueError("无法展示效果或内容过长")
    return body, choices


def usage_events(items):
    events = []
    for row in reversed(items):
        if row.get("kind") != "usage":
            continue
        m = re.fullmatch(r"([\w.-]{1,72}) · ([0-9]{1,10}) tokens", row["text"])
        if not m:
            continue
        events.append(
            dict(
                type="assistant/message",
                seq=len(events) + 1,
                time=int(row["ts"]) * 1000,
                data=dict(usage=dict(inputTokens=int(m[2])), message=dict(source=dict(model=m[1]))),
            )
        )
    return events


class NodeUI:
    def node_submit(self, value):
        self.node_handle(("node", "review", dict(self.item["req"], text=value)))

    def node_poll(self, ok):
        if self.page != "插件运行":
            return
        self.banner = ""
        d = self.item
        if not ok or "output" not in d:
            self.goto(
                "详情", dict(title="没有完成", body=self.lab_outcome[1], node_parent="node:home")
            )
            return
        try:
            out = d["output"]
            if "menu" in out:
                menu = [
                    r
                    for r in out["menu"]
                    if type(r) == dict
                    and type(r.get("kind")) == str
                    and r["kind"] in KINDS
                    and type(r.get("id")) == str
                    and len(r["id"]) <= 90
                ][:64]
                if not menu:
                    raise ValueError("未注册可用的工具或面板")
                self.goto("插件操作", dict(d, menu=menu))
            else:
                if d["key"] == "files" and d["req"].get("action") == "chooseFiles":
                    if out.get("effects") != [dict(type="pickFile", action="selected", maxFiles=4)]:
                        raise ValueError("文件选择方式不兼容")
                    if d["node_sid"] != self.library().sid:
                        raise ValueError("会话改变")
                    rows = self.library()._call("files", op="list")["files"]
                    self.goto("选择摘要文件", dict(d, files=rows, picked=[]))
                    return
                if d["key"] == "files" and "picked" in d["req"]:
                    from node_plugins import checked_digests

                    body, choices = checked_digests(d["req"], out), []
                    d.pop("req")
                else:
                    body, choices = presentation(out, d["req"])
                if d["key"] == "usage":
                    body = "本会话最近用量 · 总量归入输入项\n" + body
                if d["key"] == "toolbox" and d["req"]["kind"] == "session.actions":
                    body += "\n标记只在这次插件运行期间生效。"
                self.goto(
                    "详情",
                    dict(
                        d,
                        title="插件结果 · 尚未保存",
                        body=body,
                        choices=choices,
                        button="选择后续操作",
                        action="node:options",
                        alt="返回",
                        alt_action=d["node_parent"],
                    ),
                )
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            RecursionError,
            OSError,
            RuntimeError,
        ):
            self.goto(
                "详情",
                dict(
                    title="没有完成",
                    body="未找到可展示的输出或插件协议不兼容。",
                    node_parent="node:home",
                ),
            )

    def node_handle(self, key):
        d = self.item or {}
        if key == "back" and isinstance(d, dict) and d.get("node_parent"):
            key = d["node_parent"]
            if key == "plugin:home":
                return self.plugins_handle(key)
        if isinstance(key, str) and key.startswith("node:"):
            op, val = key[5:], None
        elif isinstance(key, tuple) and len(key) == 3 and key[0] == "node":
            _, op, val = key
        else:
            return False
        import node_plugins as n

        lib = self.library()
        db = n.Store(lib.sid)
        if op != "home" and d.get("node_sid", lib.sid) != lib.sid:
            raise ValueError("会话已变更")

        def page(page_name, parent="node:home", **info):
            self.goto(page_name, dict(info, node_parent=parent, node_sid=lib.sid))

        def openkey(k):
            return ("node", "open", k)

        def run(k, req):
            if self.sync:
                raise ValueError("另一个操作正在进行")
            if k == "usage" and req["kind"] != "list":
                req = dict(
                    req, events=usage_events(lib._call("history", query=" tokens")["events"])
                )
            page("插件运行", openkey(k), key=k, req=req)
            result = self.item

            def task():
                result["output"] = db.execute(k, req)
                return "执行完成"

            self.run_async(task)

        if op == "home":
            rows = [
                (
                    name,
                    "Cordis 服务 · npm 两级依赖" if k == "duration" else "dsh-Go 示例 · " + k,
                    openkey(k),
                )
                for k, name in n.TITLES.items()
            ]
            for k, row in db.state().items():
                rows.append(
                    (
                        n.parse(row["spec"]["files"]["package.json"])["name"],
                        ("已启用" if row["on"] else "未启用") + " · " + k[:12],
                        openkey(k),
                    )
                )
            page(HOME, "plugin:home", rows=rows)
        elif op == "open":
            row = db.entry(val)
            name = n.parse(row["spec"]["files"]["package.json"])["name"]
            page("Node 管理", key=val, row=row, name=name, deps=len(n.modules(row["spec"])))
        elif op == "files":
            page("导入 Node 包", files=[s for s in lib.sources() if s.endswith(".json")])
        elif op == "import":
            if val not in lib.sources():
                raise ValueError("找不到插件包")
            file = lib._call("files", op="read", name=val)
            if len(file["text"].encode()) != int(file["size"]):
                raise ValueError("插件包不完整")
            spec = n.decode(file["text"])
            page(
                "详情",
                "node:files",
                title="安装前请核对全部源码",
                spec=spec,
                body=n.ident(spec) + "\n" + source(spec),
                button="安装并保持关闭",
                action="node:install",
            )
        elif op == "install":
            k = db.update(op, spec=d["spec"])
            return self.node_handle(openkey(k))
        elif op == "source":
            spec = d["row"]["spec"]
            page(
                "详情",
                openkey(d["key"]),
                title="包内容 · SHA-256",
                body=n.ident(spec) + "\n" + source(spec),
            )
        elif op == "export":
            self.banner = lib._save("Node", ".node.json", n.encode(d["row"]["spec"]))
        elif op == "forget":
            page(
                "详情",
                openkey(d["key"]),
                title="移除插件",
                key=d["key"],
                body=d["name"] + "\n保留工作区中的文件。",
                button="确认移除",
                action="node:delete",
            )
        elif op in ("toggle", "delete"):
            db.update(op, key=d["key"])
            return self.node_handle("node:home" if op == "delete" else openkey(d["key"]))
        elif op == "start":
            run(d["key"], dict(kind="list"))
        elif op == "result":
            if not self.sync:
                self.node_poll(self.lab_outcome[0])
        elif op == "choose":
            v = d["menu"][val]
            req = dict(kind=v["kind"], id=v["id"])
            if d["key"] == "files" and req == dict(kind="panels", id="files"):
                run("files", dict(req, action="chooseFiles"))
                return True
            if req["kind"] in (
                "composer.tools",
                "composer.actions",
                "message.actions",
                "tool",
            ) and not (d["key"] == "quick" and req["id"] == "summarize"):
                d["req"] = req
                title, draft = "仅提供本次文字或 JSON 参数", ""
                params = v.get("parameters")
                props = params.get("properties") if type(params) == dict else None
                if req["kind"] == "tool" and type(props) == dict:
                    if len(props) == 1:
                        key, field = next(iter(props.items()))
                        title = (
                            text_of(field.get("description")) if type(field) == dict else ""
                        ) or text_of(key)
                    elif 1 < len(props) <= 10:
                        title = "编辑 JSON 参数"
                        draft = n.encode({k: None for k in props if len(k) <= 30})
                self.lab_prompt("nodeinput", title, draft)
            else:
                return self.node_handle(("node", "review", req))
        elif op == "pick" and self.page == "选择摘要文件" and d["key"] == "files":
            if val in d["picked"]:
                d["picked"].remove(val)
            elif len(d["picked"]) >= 4:
                raise ValueError("每次最多选择 4 个文件")
            else:
                d["picked"].append(val)
        elif op == "verify" and self.page == "选择摘要文件" and d["key"] == "files":
            rows = [d["files"][i] for i in d["picked"]]
            if not rows:
                raise ValueError("请选择文件")
            names = "\n".join(row["name"] + "  " + str(row["size"]) + " B" for row in rows)
            page(
                "详情",
                ("node", "picker", d),
                title="核对工作区文件",
                body="向本机内置文件摘要插件提供所选文本。\n" + names,
                button="确认读取并计算",
                action="node:digest",
                rows=rows,
                key="files",
            )
        elif op == "picker":
            self.goto("选择摘要文件", val)
        elif op == "digest" and self.page == "详情" and d["key"] == "files":
            contents = []
            for row in d["rows"]:
                x = lib._call("files", op="read", name=row["name"])
                if not len(x["text"].encode()) == int(x["size"]) == int(row["size"]):
                    raise ValueError("文件有变化，请重新选择")
                contents.append((row["name"], x["text"]))
            run("files", n.selected(contents))
        elif op == "review":
            req = val
            msg = "在独立进程中运行一次，结束即释放。\n"
            if d["key"] == "usage":
                msg += "仅传递本会话近期用量、模型名及时间。\n"
            msg += text_of(req["id"]) + "\n" + req.get("text", "")
            if req.get("action"):
                msg += "\n" + text_of(req["action"]) + " " + n.encode(req.get("value"))
            page(
                "详情",
                openkey(d["key"]),
                title="确认本机调用",
                body=msg,
                button="确认执行",
                action="node:run",
                key=d["key"],
                req=req,
            )
        elif op == "run":
            run(d["key"], d["req"])
        elif op == "options":
            self.goto("处理结果", dict(d, node_parent=("node", "return", d)))
        elif op == "return":
            self.goto("详情", val)
        elif op == "save":
            self.banner = "已创建 " + lib._save("Node", ".md", d["body"])
        elif op == "insert":
            if self.input_text or self.pinyin:
                raise ValueError("已有未发草稿，请先保存结果")
            if len(d["body"]) > 2000:
                raise ValueError("内容过长，请保存到工作区")
            if self.live and self.live.active:
                raise ValueError("请先挂断")
            self.input_text = d["body"]
            self.note_mode = False
            self.goto("输入")
        else:
            raise ValueError("未知的插件操作")
        return True

    def node_content(self):
        p, d = self.page, self.item
        if p == HOME:
            self.lab_rows(d["rows"], ("导入 Node 包", "node:files"))
        elif p == "导入 Node 包":
            self.lab_rows([(s, "核对后安装", ("node", "import", s)) for s in d["files"]])
        elif p == "Node 管理":
            k = d["key"]
            from node_plugins import TITLES

            self.text(20, 98, d["name"], 23, TEXT, 590)
            self.text(20, 146, "按次隔离，不联网。只在点保存后写入工作区。", 19, MUTE)
            self.text(
                20,
                184,
                "Cordis 4.2.1 · " + str(d["deps"]) + " 个附带 npm 包 · 加载前请核对来源",
                18,
                MUTE,
                595,
            )
            self.button((18, 220, 310, 293), "查看源码", "node:source", TINT)
            self.button((323, 220, 622, 293), "导出插件", "node:export", CARD)
            if k not in TITLES:
                self.button(
                    (18, 304, 310, 374), "停用" if d["row"]["on"] else "启用", "node:toggle", CARD
                )
                self.button((323, 304, 622, 374), "移除", "node:forget", CARD)
            if d["row"]["on"]:
                self.button((18, 390, 622, 467), "加载插件并列出操作", "node:start", MINT)
        elif p == "插件操作":
            self.lab_rows(
                [
                    (
                        text_of(v.get("description"))
                        or text_of(v.get("label"))
                        or text_of(v["id"]),
                        KINDS[v["kind"]] + " · " + text_of(v["id"]),
                        ("node", "choose", i),
                    )
                    for i, v in enumerate(d["menu"])
                ]
            )
        elif p == "选择摘要文件":
            self.lab_rows(
                [
                    (
                        ("已选  " if i in d["picked"] else "") + r["name"],
                        str(r["size"]) + " B",
                        ("node", "pick", i),
                    )
                    for i, r in enumerate(d["files"])
                ],
                ("核对 " + str(len(d["picked"])) + " 个文件", "node:verify"),
            )
        elif p == "插件运行":
            self.text(30, 147, "正在隔离进程中执行…" if self.sync else "执行结束", 23, TEXT)
            if not self.sync:
                self.button((18, 390, 622, 467), "查看结果", "node:result", MINT)
        elif p == "处理结果":
            self.lab_rows(
                [
                    ("保存到工作区", "新建 Markdown 文件", "node:save"),
                    ("放入输入框", "保留草稿，不自动发送", "node:insert"),
                ]
                + [(t, "调用面板操作", ("node", "review", v)) for t, v in d["choices"]]
            )
        else:
            return False
        return True


def source(spec):
    from node_plugins import modules, parse

    trees = modules(spec)
    parts = []
    for path, files in trees.items():
        pkg = parse(files["package.json"])
        parts.append(f"npm  {path}  {pkg.get('version', '')}")
    for path, files in [("", spec["files"]), *trees.items()]:
        for name, body in files.items():
            parts.append((path + "/" if path else "") + name + "\n" + body)
    return "\n\n".join(parts)
