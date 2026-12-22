"""Headless Lua runner, Node response decoder and authenticated community transport."""

import hashlib
import json
import re
import subprocess
import os
from pathlib import Path
import background
import extensions as ext
from addons54 import row, page, _keep, _load, _path, _saved

RUNNER = Path("/opt/pineacam/minicpm-go/go-plugin")
BUILTIN = [
    (
        "文本统计",
        "输出字符、非空行与字节数量",
        '''local lines=0
for _ in input:gmatch("[^\\r\\n]+") do lines=lines+1 end
return string.format("字符 %d · 非空行 %d · 字节 %d",utf8.len(input),lines,#input)''',
    ),
    (
        "采样统计",
        "从一段数值中计算最小值、最大值和均值",
        '''local n,sum,lo,hi=0,0,math.huge,-math.huge
for v in input:gmatch("[+-]?%d+%.?%d*") do
 local x=tonumber(v)
 n,sum,lo,hi=n+1,sum+x,math.min(lo,x),math.max(hi,x)
end
if n==0 then return "没有数字" end
return string.format("%d 次采样 · 最小 %g · 最大 %g · 均值 %.3f",n,lo,hi,sum/n)''',
    ),
    (
        "清理清单",
        "逐行去重并保留原顺序",
        '''local seen,rows={},{}
for line in input:gmatch("[^\\r\\n]+") do
 local s=line:match("^%s*(.-)%s*$")
 if s~="" and not seen[s] then seen[s]=true;table.insert(rows,"• "..s) end
end
return table.concat(rows,"\\n")''',
    ),
]


def package(name, description, code):
    return dict(format="pineacam.lua.v1", name=name, description=description, code=code)


def encode(spec):
    return json.dumps(spec, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def valid(text, limit, multiline=False):
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        return False
    return all(c.isprintable() or (multiline and c in "\t\r\n") for c in text)


def decode(text):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("重复字段")
        return data

    try:
        if type(text) != str or len(text.encode()) > 11000:
            raise ValueError()
        x = json.loads(text, object_pairs_hook=unique)
        if (
            type(x) != dict
            or set(x) != {"format", "name", "description", "code"}
            or x["format"] != "pineacam.lua.v1"
            or not valid(x["name"], 18)
            or not valid(x["description"], 110)
            or not valid(x["code"], 7168, True)
            or len(x["code"].encode()) > 7168
        ):
            raise ValueError()
        return x
    except (TypeError, ValueError, RecursionError):
        raise ValueError("请检查 Lua 插件格式和大小") from None


def ident(spec):
    return hashlib.sha256(encode(spec).encode()).hexdigest()


def run(spec, text):
    code = decode(encode(spec))["code"].encode()
    if not valid(text, 8192, True) or len(text.encode()) > 8192:
        raise ValueError("输入需在 8192 字节以内")
    try:
        r = subprocess.run(
            [str(RUNNER)],
            cwd="/",
            env={},
            close_fds=True,
            input=str(len(code)).encode() + b"\n" + code + text.encode(),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1.6,
        )
    except subprocess.TimeoutExpired:
        raise ValueError("插件运行超时，已停止") from None
    except OSError:
        raise ValueError("本机插件运行器不可用") from None
    if r.returncode:
        raise ValueError(
            {
                12: "隔离环境不可用，已阻止执行",
                13: "Lua 语法错误",
                14: "超过指令预算",
                15: "执行错误或内存不足",
                16: "需要返回 1 至 8192 字节的字符串",
            }.get(r.returncode, "插件已被隔离环境停止")
        )
    try:
        answer = r.stdout.decode()
    except UnicodeError:
        raise ValueError("插件未返回 UTF-8") from None
    if len(r.stdout) > 8192 or not valid(answer, 8192, True):
        raise ValueError("无法显示插件输出")
    return answer


class Lua:
    def __init__(self, sid):
        self.sid = str(sid)
        if not re.fullmatch("[0-9]{1,14}", self.sid):
            raise ValueError("会话无效")
        self.path = background.UI / ("lua-" + self.sid + ".json")

    def state(self):
        if not self.path.exists():
            return {}
        if self.path.is_symlink() or self.path.stat().st_size > 500000:
            raise ValueError("插件库无效")
        try:
            state = json.loads(self.path.read_text("utf8"))
            if not isinstance(state, dict) or len(state) > 32:
                raise ValueError()
            for key, row in state.items():
                if key != ident(decode(encode(row["spec"]))) or type(row["on"]) != bool:
                    raise ValueError()
            return state
        except (ValueError, KeyError, TypeError, RecursionError):
            raise ValueError("插件库无效，请从分享包重新导入") from None

    def listing(self):
        rows = {ident(package(*v)): dict(spec=package(*v), on=True, builtin=True) for v in BUILTIN}
        rows.update(self.state())
        return rows

    def change(self, op, spec):
        spec = decode(encode(spec))
        key = ident(spec)
        allrows = self.listing()
        data = self.state()
        if op == "add":
            if key in allrows:
                raise ValueError("已经安装此版本")
            if len(data) >= 32:
                raise ValueError("最多安装 32 个插件")
            data[key] = dict(spec=spec, on=False)
        elif op == "remove" and key in data:
            del data[key]
        elif op == "toggle" and key in data:
            data[key]["on"] = not data[key]["on"]
        else:
            raise ValueError("请刷新后重试")
        background.save(self.path, data)

    def execute(self, key, text):
        row = self.listing().get(key)
        if not row or not row["on"]:
            raise ValueError("插件未启用")
        return run(row["spec"], text)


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


PORT = 18789


class AccountExpired(ValueError):
    """A revoked board session must not stay signed in locally."""


def fetch(before=0):
    import time
    from http.client import HTTPConnection, HTTPException
    import extensions as ext

    if type(before) is not int or not 0 <= before < 10**18:
        raise ValueError("分页参数无效")
    conn = HTTPConnection("127.0.0.1", PORT, timeout=3)
    try:
        conn.request("GET", "/api/feed" + (f"?before={before}" if before else ""))
        reply = conn.getresponse()
        if (
            reply.status != 200
            or reply.getheader("Content-Type", "").split(";")[0] != "application/json"
        ):
            raise ValueError("社区不可用，请检查电脑端连接")
        buf = bytearray()
        deadline = time.monotonic() + 6
        while len(buf) <= ext.MAX_FEED and time.monotonic() < deadline:
            block = reply.read1(16384)
            if not block:
                break
            buf.extend(block)
        else:
            raise ValueError("社区列表过大或超时")
    except (HTTPException, OSError):
        raise ValueError("请先在电脑的远程主机窗口打开板端社区") from None
    finally:
        conn.close()
    data = ext._object(bytes(buf))
    rows, cursor = data.get("items"), data.get("next")
    if type(rows) is not list or len(rows) > 8 or type(cursor) is not int:
        raise ValueError("不支持的社区列表")
    clean = []
    last = before or 10**18
    for row in rows:
        if (
            type(row) is not dict
            or type(row.get("id")) is not int
            or not 0 < row["id"] < last
            or not all(
                isinstance(row.get(k), str) for k in ("title", "summary", "prompt", "author")
            )
        ):
            raise ValueError("社区条目有误")
        last = row["id"]
        author = ext._text(row["author"], 24, True)
        spec = ext.descriptor(row["title"], row["prompt"], description=row["summary"])
        clean.append(dict(ext._card(spec, source=author), post_id=last))
    if cursor and (not clean or cursor != last):
        raise ValueError("无效的下一页")
    return clean, cursor


def verify_tunnel(conn):
    # A local app could occupy the port after an SSH disconnect. Never send
    # a pairing code or community token to an unverified board-side listener.
    from pathlib import Path

    if not Path("/maixapp/apps/minicpm_go").is_dir():
        return
    conn.connect()
    endpoint = "0100007F:%04X" % PORT
    sockets = {
        "socket:[" + f[9] + "]"
        for f in (r.split() for r in Path("/proc/net/tcp").read_text().splitlines()[1:])
        if len(f) > 9 and f[1] == endpoint and f[3] == "0A" and f[7] == "0"
    }
    if sockets:
        import os

        for exe in Path("/proc").glob("[0-9]*/exe"):
            try:
                if os.readlink(exe) != "/usr/sbin/sshd":
                    continue
                for fd in (exe.parent / "fd").iterdir():
                    try:
                        if os.readlink(fd) in sockets:
                            return
                    except FileNotFoundError:
                        continue
            except OSError:
                continue
    raise ValueError("请先确认电脑已开启板端社区隧道")


def post(path, payload, token=""):
    import json
    import extensions as ext
    from http.client import HTTPConnection, HTTPException

    if path not in ("claim", "logout", "preview", "publish", "withdraw"):
        raise ValueError("未知操作")
    conn = HTTPConnection("127.0.0.1", PORT, timeout=4)
    try:
        verify_tunnel(conn)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        conn.request(
            "POST", "/api/" + path, json.dumps(payload, ensure_ascii=False).encode(), headers
        )
        reply = conn.getresponse()
        if reply.status == 401:
            raise AccountExpired("登录已失效，请重新配对")
        if reply.status == 403:
            raise ValueError("配对码无效" if path == "claim" else "社区拒绝此操作，请刷新核对")
        if reply.status != 200:
            raise ValueError("社区拒绝操作，请检查内容与登录状态")
        return ext._object(reply.read(32768))
    except (HTTPException, OSError):
        raise ValueError("连接中断，请先刷新核对结果") from None
    finally:
        conn.close()


def _signed(sid, who, method, payload):
    if not who:
        raise ValueError("请先配对社区账号")
    try:
        return post(method, payload, who["token"])
    except AccountExpired:
        _path(sid, "account").unlink(missing_ok=True)
        raise


def _account(lib, op, arg, text):
    sid = lib.sid
    who = _load(sid, "account", "account")
    if op == "c.claim":
        if background.remaining():
            raise ValueError("请先结束后台通话")
        if who:
            raise ValueError("先解除已有配对")
        if not re.fullmatch("[0-9]{12}", text):
            raise ValueError("输入 12 位一次性配对码")
        reply = post("claim", {"code": text})
        name = ext._text(reply["name"], 24, True)
        if not re.fullmatch("[A-Za-z0-9_-]{40,64}", reply["token"]):
            raise ValueError("配对响应无效")
        who = dict(name=name, token=reply["token"])
        _keep(sid, "account", who)
    if op in ("c.account", "c.claim"):
        rows = []
        if who:
            rows.extend(
                [
                    row("发布文字插件", "c.select", hint="仅可选择自己创建或导入的文字插件"),
                    row(
                        "解除配对",
                        "c.logout",
                        who["name"],
                        danger=True,
                        confirm="解除当前社区账号配对？",
                    ),
                ]
            )
            body = who["name"] + "\n配对仅在当前应用进程与会话有效，最长一小时。"
        else:
            rows.append(
                row(
                    "输入配对码",
                    "c.claim",
                    input="电脑端的 12 位一次性配对码",
                    secret=True,
                    confirm="通过本机 SSH 隧道向电脑上的自托管社区发送一次性配对码？",
                )
            )
            body = "在电脑自托管社区中登录，打开板端社区隧道后选择「配对松果 CAM」。"
        return page("社区账号", rows, body, "c.account")
    if not who:
        raise ValueError("请先配对社区账号")
    if op == "c.logout":
        if arg != who["name"]:
            raise ValueError("账号已改变")
        _path(sid, "account").unlink(missing_ok=True)
        try:
            _signed(sid, who, "logout", {})
        except AccountExpired:
            pass
        except ValueError:
            return page("本机已退出", body="电脑未确认，请在电脑端退出登录。")
        return page("已解除配对")
    if op == "c.select":
        rows = [
            row(r["name"], "c.draft", [r["id"], r["digest"], who["name"]], r["description"])
            for r in lib.catalog()
            if r["mode"] == "prompt" and not r["builtin"]
        ]
        return page("选择公开内容", rows, "" if rows else "请先在插件市场新建文字插件")
    if op in ("c.draft", "c.publish"):
        uid, digest, author = json.loads(arg)
        item = lib._find(uid)
        if (
            item["builtin"]
            or item["mode"] != "prompt"
            or digest != item["digest"]
            or author != who["name"]
        ):
            raise ValueError("作者或内容变化，请重新选择")
        draft = dict(title=item["name"], summary=item["description"], prompt=item["instruction"])
        if any(ext._redact(v) != v for v in draft.values()):
            raise ValueError("疑似私人信息，不能公开")
        if op == "c.draft":
            return page(
                "核对公开内容",
                [
                    row(
                        "公开到社区",
                        "c.publish",
                        arg,
                        danger=True,
                        confirm="登录名与以上文字将对所有社区访客公开，确认发布？",
                    )
                ],
                "发布者 · " + author + "\n" + "\n\n".join(draft.values()),
            )
        preview = _signed(sid, who, "preview", draft)
        if preview.get("author") != author or any(preview.get(k) != v for k, v in draft.items()):
            raise ValueError("发布信息变化，已停止")
        result = _signed(sid, who, "publish", dict(nonce=preview["nonce"], confirm=True))
        return page("发布成功", body="社区帖子 #" + str(int(result["id"])))
    if op == "c.withdraw":
        item = _load(sid, "feed", arg)
        if item["source"] != who["name"]:
            raise ValueError("请使用作者账号")
        _signed(sid, who, "withdraw", dict(id=item["post_id"], confirm=True))
        return page("已撤回")
    raise ValueError("未知社区操作")


def community(lib, op, arg, text):
    if op in ("community", "c.refresh"):
        rows = [
            row(
                "自托管社区",
                "c.sync",
                hint="通过电脑隧道浏览",
                confirm="通过电脑的社区隧道获取公开帖子？",
            ),
            row("社区账号", "c.account", hint="配对、发布与退出"),
            row(
                "更新精选",
                "c.refresh",
                hint="从 dsh-Go 拉取",
                confirm="联网获取公开文字插件并更新本地精选？",
            ),
        ]
        msg = "已同步 " + str(lib.refresh_community()) + " 条" if op == "c.refresh" else ""
        rows.extend(
            row(v["name"], "c.peek", v["digest"], v["source"] + " · " + v["description"])
            for v in lib.community()
        )
        return page("社区精选", rows, msg, "community")
    if op == "c.peek":
        for item in lib.community():
            if item["digest"] == arg:
                return page(
                    item["name"],
                    [row("导入并保持停用", "c.install", arg, confirm="将精选插件导入当前会话？")],
                    item["description"] + "\n" + item["instruction"],
                )
        raise ValueError("内容已更新，请刷新")
    if op == "c.install":
        return _template(lib.import_community(arg))
    if op in ("c.sync", "c.older"):
        items, cursor = fetch(int(arg) if op == "c.older" else 0)
        rows = [row("社区账号", "c.account")]
        for v in items:
            rows.append(
                row(
                    v["name"],
                    "c.read",
                    _keep(lib.sid, "feed", v),
                    v["source"] + " · " + v["description"],
                )
            )
        if cursor:
            rows.append(
                row("更早的帖子", "c.older", cursor, confirm="从电脑的社区隧道获取下一页？")
            )
        return page("自托管社区", rows, "" if items else "暂无帖子")
    if op in ("c.read", "c.import"):
        item = _load(lib.sid, "feed", arg)
        if op == "c.import":
            return _template(lib._import(item))
        rows = [row("导入并保持停用", "c.import", arg, confirm="将这项文字插件导入当前会话？")]
        who = _load(lib.sid, "account", "account")
        if who and who["name"] == item["source"]:
            rows.append(
                row("撤回帖子", "c.withdraw", arg, danger=True, confirm="从自托管社区撤回此帖？")
            )
        return page(
            item["name"],
            rows,
            "作者 · " + item["source"] + "\n" + item["description"] + "\n" + item["instruction"],
        )
    return _account(lib, op, arg, text)


def _template(item):
    return page("已导入并保持停用", [row("查看扩展", "p.open", item["id"], item["name"])])


def _root(lib):
    import node_plugins as n

    rows = [
        row("导入 Lua 插件", "k.files", "lua", "工作区 JSON 包"),
        row("导入 Node.js 插件", "k.files", "node", "工作区 JSON 包"),
    ]
    for key, v in Lua(lib.sid).listing().items():
        rows.append(
            row(
                v["spec"]["name"],
                "k.open",
                ["lua", key],
                ("Lua · " if v["on"] else "Lua · 停用 · ") + v["spec"]["description"],
            )
        )
    for key, name in n.TITLES.items():
        rows.append(row(name, "k.open", ["node", key], "Node.js · dsh-Go · " + key))
    for key, v in n.Store(lib.sid).state().items():
        rows.append(
            row(
                _node_name(v["spec"]),
                "k.open",
                ["node", key],
                "Node.js · " + ("已启用" if v["on"] else "未启用"),
            )
        )
    return page("代码插件", rows, "", "code")


def _node_name(spec):
    return json.loads(spec["files"]["package.json"])["name"]


def _source(spec, node):
    if not node:
        return spec["description"] + "\nSHA-256 " + ident(spec) + "\n" + spec["code"]
    import node_plugins as n

    trees = n.modules(spec)
    parts = ["SHA-256 " + n.ident(spec)]
    for path, files in [("", spec["files"]), *trees.items()]:
        for name, body in files.items():
            parts.append((path + "/" if path else "") + name + "\n" + body)
    return "\n\n".join(parts)


def _manage(lib, engine, key):
    import node_plugins as n

    node = engine == "node"
    entry = n.Store(lib.sid).entry(key) if node else Lua(lib.sid).listing().get(key)
    if not entry:
        raise ValueError("请重新选择插件")
    spec = entry["spec"]
    name = _node_name(spec) if node else spec["name"]
    ref = [engine, key]
    rows = []
    if entry["on"]:
        if node:
            rows.append(
                row(
                    "加载并列出操作",
                    "k.list",
                    ref,
                    "隔离运行一次",
                    confirm="运行这个 Node.js 插件以列出操作？",
                )
            )
        else:
            rows.append(
                row(
                    "输入文字",
                    "k.review",
                    [engine, key, {}],
                    "只传递本次文字",
                    input="只提供本次输入",
                )
            )
    rows.extend(
        [
            row("核对源码", "k.source", ref),
            row("导出到工作区", "k.export", ref, confirm="导出此插件包？"),
        ]
    )
    if not entry.get("builtin") and key not in n.TITLES:
        label = "停用" if entry["on"] else "启用"
        rows.append(
            row(
                label,
                "k.toggle",
                ref + [entry["on"]],
                confirm="确认" + label + "此版本？仅在手动调用时运行。",
            )
        )
        rows.append(
            row("移除", "k.remove", ref, danger=True, confirm="从本会话移除？工作区文件不受影响。")
        )
    info = (
        f'Node.js · Cordis · {len(n.modules(spec))} 个附带依赖'
        if node
        else "Lua · " + spec["description"]
    )
    return page(name, rows, info + "\n本机隔离执行，不联网。", "k.open", ref)


def _menu(key, menu):
    import node_plugins as n

    rows = []
    for item in menu:
        if (
            type(item) != dict
            or type(item.get("kind")) != str
            or item["kind"] not in KINDS
            or type(item.get("id")) != str
            or not 1 <= len(item["id"]) <= 90
        ):
            continue
        kind, name = item["kind"], item["id"]
        label = text_of(item.get("description")) or text_of(item.get("label")) or text_of(name)
        params = item.get("parameters")
        props = params.get("properties") if type(params) == dict else None
        req = dict(kind=kind, id=name)
        edit = {}
        if key == "files" and req == dict(kind="panels", id="files"):
            req["action"] = "chooseFiles"
        elif kind in ("composer.tools", "composer.actions", "message.actions", "tool") and not (
            key == "quick" and name == "summarize"
        ):
            edit["input"] = "仅提供本次文字或 JSON 参数"
            if kind == "tool" and type(props) == dict:
                if len(props) == 1:
                    k, field = next(iter(props.items()))
                    prompt = text_of(field.get("description")) if type(field) == dict else ""
                    edit["input"] = (prompt or k)[:50]
                elif 1 < len(props) <= 10:
                    edit.update(
                        input="编辑 JSON 参数",
                        prefill=n.encode({k: None for k in props if len(k) <= 30}),
                    )
        rows.append(
            row(label, "k.review", ["node", key, req], KINDS[kind] + " · " + text_of(name), **edit)
        )
        if len(rows) >= 64:
            break
    if not rows:
        raise ValueError("未注册可用操作")
    return page("插件操作", rows)


def _files(lib, chosen, execute=False):
    import node_plugins as n

    if type(chosen) != list or len(chosen) > 4:
        raise ValueError("每次最多选择 4 个文件")
    names = [[r["name"], int(r["size"])] for r in lib._call("files", op="list")["files"]]
    if any(item not in names for item in chosen):
        raise ValueError("工作区文件已变化，请重新选择")
    if execute:
        inputs = []
        for name, size in chosen:
            entry = lib._call("files", op="read", name=name)
            if len(entry["text"].encode()) != size or size != int(entry["size"]):
                raise ValueError("文件已变化，请重新选择")
            inputs.append((name, entry["text"]))
        request = n.selected(inputs)
        body = n.checked_digests(request, n.Store(lib.sid).execute("files", request))
        return _result(lib, "node", body)
    rows = []
    if chosen:
        rows.append(
            row(
                "在本地计算摘要",
                "k.digest",
                chosen,
                "仅提供给内置文件摘要插件",
                confirm="仅在本机读取并校验 " + "、".join(x[0] for x in chosen) + "？",
            )
        )
    for item in names:
        name, size = item
        selected = item in chosen
        if selected or len(chosen) < 4:
            next_items = [v for v in chosen if v != item] if selected else chosen + [item]
            rows.append(
                row(("已选 · " if selected else "") + name, "k.pick", next_items, str(size) + " B")
            )
    return page("选择文件", rows, "最多 4 份，仅读取你选中的文本。")


def _result(lib, engine, body, choices=()):
    rows = [row("保存到工作区", "k.save", [engine, body], confirm="将本次输出保存到新文件？")]
    if len(body.encode()) <= 4096 and len(body) <= 2000:
        rows.append(row("填入对话草稿", "compose", body, "不会自动发送"))
    rows.extend(choices)
    return page("插件结果", rows, body)


def _run(lib, key, req):
    import node_plugins as n

    if key == "usage":
        req = dict(req, events=usage_events(lib._call("history", query=" tokens")["events"]))
    output = n.Store(lib.sid).execute(key, req)
    if key == "files" and req.get("action") == "chooseFiles":
        if output.get("effects") != [dict(type="pickFile", action="selected", maxFiles=4)]:
            raise ValueError("文件选择方式不兼容")
        return _files(lib, [])
    # Do not echo history or usage data into action references.
    body, choices = presentation(output, {k: v for k, v in req.items() if k != "events"})
    if key == "usage":
        body = "本会话最近用量 · 总量归入输入项\n" + body
    if key == "toolbox" and req["kind"] == "session.actions":
        body += "\n标记只在本次插件运行中生效。"
    return _result(
        lib,
        "node",
        body,
        [row(label, "k.review", ["node", key, action], "核对后运行") for label, action in choices],
    )


def code(lib, op, arg, text):
    import node_plugins as n

    if op == "code":
        return _root(lib)
    if op == "k.files" and arg in ("lua", "node"):
        return page(
            "选择插件包",
            [
                row(name, "k.import", [arg, name], "预览与核对源码")
                for name in lib.sources()
                if name.endswith(".json")
            ],
        )
    if op in ("k.pick", "k.digest"):
        return _files(lib, json.loads(arg), op == "k.digest")
    engine, key, *rest = json.loads(arg)
    if engine not in ("lua", "node"):
        raise ValueError("不支持此插件格式")
    node = engine == "node"
    store = n.Store(lib.sid) if node else Lua(lib.sid)
    if op == "k.save":
        if type(key) != str or not key:
            raise ValueError("没有可保存的数据")
        return _saved(lib._save("Node" if node else "Lua", ".md" if node else ".txt", key))
    if op in ("k.import", "k.add"):
        if key not in lib.sources():
            raise ValueError("请重新选择工作区文件")
        file = lib._call("files", op="read", name=key)
        if len(file["text"].encode()) != int(file["size"]):
            raise ValueError("插件包不完整")
        spec = (n.decode if node else decode)(file["text"])
        stamp = (n.ident if node else ident)(spec)
        if op == "k.import":
            return page(
                "核对源码",
                [
                    row(
                        "安装并保持关闭",
                        "k.add",
                        [engine, key, stamp],
                        confirm="已检查插件源码，安装并保持关闭？",
                    )
                ],
                _source(spec, node),
            )
        if rest != [stamp]:
            raise ValueError("插件内容变化，请重新核对")
        if node:
            store.update("install", spec=spec)
        else:
            store.change("add", spec)
        return _manage(lib, engine, stamp)
    if op == "k.open":
        return _manage(lib, engine, key)
    entry = store.entry(key) if node else store.listing().get(key)
    if not entry:
        raise ValueError("请先选择已安装的插件")
    spec = entry["spec"]
    if op == "k.source":
        return page("核对源码", body=_source(spec, node))
    if op == "k.export":
        return _saved(
            lib._save("Node", ".node.json", n.encode(spec))
            if node
            else lib._save("Lua", ".plugin.json", encode(spec))
        )
    if op in ("k.toggle", "k.remove"):
        if op == "k.toggle" and rest != [entry["on"]]:
            raise ValueError("状态变化，请刷新")
        if node:
            store.update("delete" if op == "k.remove" else "toggle", key=key)
        else:
            store.change(op[2:], spec)
        return _root(lib) if op == "k.remove" else _manage(lib, engine, key)
    if background.remaining():
        raise ValueError("请先结束后台通话")
    if op == "k.list" and node:
        return _menu(key, store.execute(key, dict(kind="list"))["menu"])
    if op in ("k.review", "k.run"):
        (req,) = rest
        if type(req) != dict or not set(req) <= {"kind", "id", "action", "value", "text"}:
            raise ValueError("插件请求无效")
        if op == "k.review":
            if text:
                req["text"] = text
            title = _node_name(spec) if node else spec["name"]
            body = "本机隔离执行一次。\n"
            if key == "usage":
                body += "向内置用量面板传递本会话近期用量、模型名与时间。\n"
            body += (req.get("id", "") + "\n" + req.get("text", "")).strip()
            if req.get("action"):
                body += "\n" + text_of(req["action"]) + " " + n.encode(req.get("value"))
            return page(
                title,
                [row("确认执行", "k.run", [engine, key, req], confirm="在本机执行本次插件操作？")],
                body,
            )
        if node:
            return _run(lib, key, req)
        return _result(lib, engine, store.execute(key, req["text"]))
    raise ValueError("未知插件操作")
