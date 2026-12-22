"""Explicit, session-bound operations for the native MiniCPM Go client.

Only the foreground dispatcher calls handle(). A plugin's text and action IDs
remain payloads, never operation names. Each request is a separate process.
"""

import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

import background
import extensions as ext

CACHE = Path("/run/minicpm-go-addons")
REGISTRY = Path("/opt/pineacam/mcp51/registry.json")
EXTERNAL = {"home", "tools", "tasks", "compose", "exit", "sys.ssh", "sys.sftp"}
CONFIRM = {
    "a.stop",
    "a.reset",
    "a.submit",
    "a.cancel",
    "a.resume",
    "a.send",
    "s.forget",
    "p.submit",
    "p.remove",
    "p.share",
    "p.import",
    "p.export",
    "p.enable",
    "c.refresh",
    "c.install",
    "c.sync",
    "c.older",
    "c.import",
    "c.claim",
    "c.logout",
    "c.publish",
    "c.withdraw",
    "k.add",
    "k.remove",
    "k.toggle",
    "k.export",
    "k.list",
    "k.run",
    "k.digest",
    "k.save",
}


def positive(value):
    if not re.fullmatch("[1-9][0-9]{0,17}", value):
        raise ValueError("记录编号无效")
    return int(value)


def _name(action):
    # addon.home and the top-level Rust home intentionally have distinct names.
    if action in EXTERNAL or action.startswith("addon."):
        return action
    return "addon." + action


def _arg(value):
    return value if type(value) == str else ext._dump(value)


def row(label, action, arg="", hint="", **data):
    if action in CONFIRM and not data.get("confirm"):
        raise ValueError("请核对这项操作")
    return dict(
        label=str(label)[:96], op=_name(action), arg=_arg(arg), hint=str(hint)[:120], **data
    )


def page(title, rows=(), body="", refresh="", ref=""):
    result = dict(title=str(title)[:90], rows=list(rows), body=body)
    if refresh:
        if refresh in CONFIRM:
            raise ValueError("不可自动重放这项操作")
        result.update(refresh=_name(refresh), refresh_arg=_arg(ref))
    return result


def _path(sid, key):
    # /run is tmpfs on the board. No account secrets or large plugin results
    # are written to the persistent workspace or passed through row arguments.
    if not re.fullmatch("account|[0-9a-f]{32}", key):
        raise ValueError("临时记录无效")
    CACHE.mkdir(mode=0o700, exist_ok=True)
    st = CACHE.lstat()
    if not stat.S_ISDIR(st.st_mode) or (
        os.name == "posix" and (st.st_uid != os.geteuid() or st.st_mode & 0o077)
    ):
        raise ValueError("临时目录权限异常")
    return CACHE / (sid + "-" + key)


def _owner():
    pid = os.getppid()
    start = background.proc_start(Path("/proc", str(pid))) if os.name == "posix" else ""
    return f"{pid}:{start}"


def _keep(sid, kind, obj):
    account = kind == "account"
    key = "account" if account else secrets.token_hex(16)
    path = _path(sid, key)
    now = time.monotonic()
    total = 0
    for old in CACHE.iterdir():
        if not re.fullmatch("[0-9]{1,18}-(?:account|[0-9a-f]{32})", old.name):
            continue
        try:
            ttl = 3600 if old.name.endswith("-account") else 900
            if time.time() - old.lstat().st_mtime > ttl:
                old.unlink()
            else:
                total += old.lstat().st_size
        except FileNotFoundError:
            pass
    raw = ext._dump([_owner(), now + (3600 if account else 900), kind, obj]).encode()
    if len(raw) > 1500000 or total + len(raw) > 4 * 1024 * 1024:
        raise ValueError("临时数据已满，稍后再试")
    temp = path.with_name(sid + "-" + secrets.token_hex(16))
    with temp.open("xb") as stream:
        stream.write(raw)
    temp.chmod(0o600)
    temp.replace(path)
    return key


def _load(sid, kind, key):
    if (kind == "account") != (key == "account"):
        raise ValueError("临时记录无效")
    path = _path(sid, key)
    if path.exists() and not path.is_symlink() and path.stat().st_size <= 1500000:
        owner, until, saved_kind, value = json.loads(path.read_text("utf-8"))
        if owner == _owner() and time.monotonic() < until:
            if saved_kind == kind:
                return value
        else:
            path.unlink(missing_ok=True)
    if kind != "account":
        raise ValueError("临时内容已过期，请重新选择")


def _chunk(text, limit):
    if len(text.encode()) <= limit:
        return text
    return text.encode()[:limit].decode("utf-8", "ignore")


def _bounded(sid, result, cursor=None):
    # Enforce the Rust IPC limits without dropping text, instructions or rows.
    # A half-megabyte npm source listing uses one immutable cache entry. A
    # later page should never copy the full remainder into another tmpfs file.
    key, start, index = cursor or ("", 0, 0)
    body, rows = result["body"][start:], result["rows"][index:]
    first = _chunk(body, 23600)
    if first != body or len(rows) > 100:
        key = key or _keep(sid, "page", result)
        if first != body:
            result["body"], result["rows"] = first, []
            start += len(first)
        else:
            result["body"] = first
            result["rows"] = rows[:99]
            start += len(first)
            index += 99
        result["rows"].append(row("继续查看", "more", [key, start, index]))
    else:
        result["body"], result["rows"] = body, rows
    if cursor:
        result.pop("refresh", None)
        result.pop("refresh_arg", None)
    for item in result["rows"]:
        if len(item["arg"].encode()) > 4096:
            item["arg"] = "@ref:" + _keep(sid, item["op"], item["arg"])
        if len(item.get("prefill", "").encode()) > 4096:
            item.pop("prefill")
            item["hint"] = "原文超过编辑上限，将重新输入"
    return result


def _address(value):
    # Same grammar as the Rust terminal. Never pass flags or a shell string.
    host, sep, port = value.strip().partition(":")
    if (
        not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}@[A-Za-z0-9][A-Za-z0-9.-]{0,190}", host)
        or sep
        and (not re.fullmatch(r"[0-9]{1,5}", port) or not 1 <= int(port) <= 65535)
    ):
        raise ValueError("格式为 user@host 或 user@host:端口")


def _hosts(op, arg, text):
    path = background.UI / "hosts.json"
    entries = background.load(path)
    hosts = []
    if type(entries) == list:
        for name in entries[:24]:
            if type(name) != str:
                continue
            try:
                _address(name)
            except ValueError:
                continue
            if name.strip() not in hosts:
                hosts.append(name.strip())
    if op == "ssh_add":
        _address(text)
        arg = text.strip()
        if arg not in hosts:
            if len(hosts) >= 24:
                raise ValueError("最多保存 24 个地址")
            background.save(path, hosts + [arg])
            hosts.append(arg)
        op = "s.host"
    if op in ("s.host", "s.forget"):
        if arg not in hosts:
            raise ValueError("主机地址已移除")
        if op == "s.host":
            return page(
                "主机连接",
                [
                    row(
                        "SSH 终端",
                        "sys.ssh",
                        arg,
                        "首次连接需核对指纹",
                        confirm="连接 SSH 主机 " + arg + "？",
                    ),
                    row(
                        "SFTP 文件",
                        "sys.sftp",
                        arg,
                        "ls、get、put",
                        confirm="连接 SFTP 主机 " + arg + "？",
                    ),
                    row(
                        "移除地址",
                        "s.forget",
                        arg,
                        danger=True,
                        confirm="只移除本机保存的连接地址？",
                    ),
                ],
                arg + "\n请通过终端密文输入密码。主机地址中不保存密码。",
            )
        hosts.remove(arg)
        background.save(path, hosts)
    elif op != "ssh":
        raise ValueError("未知主机操作")
    rows = [
        row("添加主机", "ssh_add", hint="仅保存地址，不含密码", input="user@host 或 user@host:端口")
    ]
    rows.extend(row(s, "s.host", s, "SSH · SFTP") for s in hosts)
    return page("SSH 主机", rows, "", "ssh")


def _mcp(sid, op, text):
    if op == "m.alias":
        if not re.fullmatch("[a-z][a-z0-9_-]{0,28}", text):
            raise ValueError("服务别名限 29 位小写字母、数字、_ 和 -，以字母开头")
        goal = "授权远程 MCP " + text + " "
        return page(
            "远程 MCP",
            [
                row("列出允许的工具", "compose", goal + "列出工具", "先检查草稿"),
                row("填写查询参数", "compose", goal + "{}", "仅提供单行 JSON 与任务"),
            ],
            "仅在提交消息时联系已获授权的服务。参数会发给远端，任务和结果可能发送到 MAP。请勿填写隐私或凭据。",
        )
    body = ["本机插件与聊天工具单独授权。远程连接须已配置服务别名，并在本次消息明确授权。"]
    if REGISTRY.is_file() and not REGISTRY.is_symlink() and REGISTRY.stat().st_size <= 64000:
        policy = ext._object(REGISTRY.read_bytes())
        allowed = policy.get("sessions", [])
        if policy.get("enabled") is True and (sid in allowed or "*" in allowed):
            body.append("本会话本地许可")
            for pkg in policy.get("packages", []):
                for tool in pkg.get("tools", []):
                    body.append("mcp_" + tool["name"] + " · " + tool["description"])
    return page(
        "MCP 工具",
        [
            row("查看可用插件", "compose", "列出可用的 MCP 插件工具", "填入草稿，由你提交"),
            row("远程服务", "m.alias", hint="使用管理员配置的别名", input="输入远程 MCP 别名"),
        ],
        "\n".join(body),
    )


def _catalog(lib, teams):
    rows = [
        row("新建团队" if teams else "新建扩展", "p.new", "teams" if teams else ""),
        row("导入与分享", "exchange", hint="工作区 · dsh-Go"),
    ]
    if not teams:
        rows.extend([row("代码插件", "code", hint="Lua · Node.js"), row("社区精选", "community")])
    for item in lib.catalog():
        if not teams or item["kind"] == "team":
            status = "已启用" if item["enabled"] else "未启用"
            rows.append(
                row(item["name"], "p.open", item["id"], status + " · " + item["description"])
            )
    return page("智能团队" if teams else "插件市场", rows, "", "team" if teams else "plugins")


def _detail(item):
    uid = item["id"]
    team = item["kind"] == "team"
    rows = []
    if item["enabled"]:
        rows.append(
            row(
                "分配任务" if team else "运行插件",
                "p.review",
                uid,
                "先核对发送内容",
                input="填写任务或材料",
            )
        )
        rows.append(row("停用", "p.disable", uid))
    else:
        rows.append(row("启用", "p.enable", uid, confirm="已检查扩展内容，允许在当前会话中使用？"))
    rows.append(
        row(
            "导出到工作区",
            "p.export",
            uid,
            "dsh-Go 文本分享包",
            confirm="导出此扩展的名称、说明与指令？",
        )
    )
    if not item["builtin"]:
        rows.append(
            row("移除", "p.remove", uid, danger=True, confirm="移除本会话的扩展？已导出文件保留。")
        )
    mode = {"parallel": "并行会审", "pipeline": "依次接力", "prompt": "文字插件"}[item["mode"]]
    body = " · ".join([item["source"], mode] + item["roles"]) + "\n" + item["instruction"]
    return page(item["name"], rows, body, "p.open", uid)


def _saved(name):
    return page("已保存到工作区", [row("回到扩展中心", "addon.home")], name)


def _plugins(lib, op, arg, text):
    if op in ("plugins", "team"):
        return _catalog(lib, op == "team")
    if op == "p.open":
        return _detail(lib._find(arg))
    if op == "p.new":
        names = [("parallel", "并行会审"), ("pipeline", "依次接力")]
        if arg != "teams":
            names.insert(0, ("prompt", "文字插件"))
        return page(
            "新建扩展",
            [
                row(name, "p.name", mode, " · ".join(ext.MODES[mode]), input="填写扩展名")
                for mode, name in names
            ],
        )
    if op == "p.name" and arg in ext.MODES:
        return page(
            "编辑指令",
            [
                row(
                    "填写指令并保存",
                    "p.create",
                    [arg, ext._text(text, 40, True)],
                    "本地保存，不调用模型",
                    input="要执行的文字任务或目标",
                )
            ],
            text,
        )
    if op == "p.create":
        mode, name = json.loads(arg)
        return _detail(lib.create(name, text, mode))
    if op in ("p.enable", "p.disable"):
        return _detail(lib.enable(arg, op == "p.enable"))
    if op == "p.remove":
        lib.remove(arg)
        return _catalog(lib, False)
    if op == "p.export":
        return _saved(lib.export(arg))
    if op == "p.review":
        item = lib._find(arg)
        if not item["enabled"]:
            raise ValueError("请先启用扩展")
        calls = len(item["roles"]) + 3 if item["roles"] else 1
        return page(
            "核对任务",
            [
                row(
                    "后台执行",
                    "p.submit",
                    [arg, item["digest"], ext._text(text, 3000)],
                    f"预计 {calls} 次付费请求",
                    confirm=f"将任务与指令发给 MAP，预计调用 {calls} 次？",
                )
            ],
            item["name"] + "\n" + item["instruction"] + "\n\n本次任务\n" + text,
        )
    if op == "p.submit":
        uid, digest, task = json.loads(arg)
        if lib._find(uid)["digest"] != digest:
            raise ValueError("扩展内容已变更，请重新选择")
        job = lib.run(uid, task)
        return page("已提交", [row("查看进度", "tasks")], "后台任务 #" + str(job["id"]))
    if op == "exchange":
        return page(
            "导入与分享",
            [
                row("导入文本扩展或对话", "p.files", hint="MD、TXT、JSON、dshgo"),
                row("导出当前对话", "p.preview", hint="预览脱敏文字，仅保存工作区"),
                row("导入代码插件", "code", hint="单独审核，不会自动启用"),
            ],
        )
    if op == "p.preview":
        body = lib.chat_preview()
        return page(
            "核对对话",
            [
                row(
                    "保存分享包",
                    "p.share",
                    ext._digest(body),
                    confirm="将上面的对话保存到当前工作区？文件可被工作区工具读取。",
                )
            ],
            body,
        )
    if op == "p.share":
        body = lib.chat_preview()
        if ext._digest(body) != arg:
            raise ValueError("会话已更新，请重新核对")
        return _saved(lib.share_chat(body))
    if op == "p.files":
        return page("选择工作区文件", [row(n, "p.file", n) for n in lib.sources()], "", op)
    if op == "p.file":
        if arg not in lib.sources():
            raise ValueError("文件已变更")
        return page(
            "选择导入内容",
            [
                row(r["name"], "p.inspect", [arg, i, r["digest"]], r["description"])
                for i, r in enumerate(lib.preview(arg))
            ],
        )
    if op in ("p.inspect", "p.import"):
        name, index, digest = json.loads(arg)
        if name not in lib.sources() or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("请重新选择文件")
        if op == "p.inspect":
            item = lib.preview(name)[index]
            if item["digest"] != digest:
                raise ValueError("内容已变更，请重新预览")
            replay = item["kind"] == "conversation"
            return page(
                item["name"],
                [
                    row(
                        "保存回放" if replay else "安装并保持关闭",
                        "p.import",
                        arg,
                        confirm="在工作区新建文字回放？" if replay else "导入当前会话并保持停用？",
                    )
                ],
                item["instruction"],
            )
        item = lib.import_file(name, index, digest)
        return _saved(item["file"]) if item.get("file") else _detail(item)
    raise ValueError("未知插件操作")


def _dispatch(sid, op, arg, text, call):
    if op == "home":
        return page(
            "扩展中心",
            [
                row("长期智能体", "agents", hint="计划、记忆和信箱"),
                row("智能团队", "team", hint="并行会审与接力"),
                row("插件市场", "plugins", hint="文字插件与团队"),
                row("代码插件", "code", hint="Lua 与 Node.js"),
                row("社区", "community", hint="精选与自托管社区"),
                row("导入与分享", "exchange", hint="文本与对话"),
                row("SSH 主机", "ssh", hint="终端与 SFTP"),
                row("MCP 工具", "mcp", hint="本机与远程服务"),
            ],
        )
    if op == "agents" or op.startswith("a."):
        import agent_tools54

        return agent_tools54.handle(sid, op, arg, text, call)
    if op in ("ssh", "ssh_add") or op.startswith("s."):
        return _hosts(op, arg, text)
    if op in ("mcp", "m.alias"):
        return _mcp(sid, op, text)
    lib = ext.Library(call, sid)
    if op in ("team", "plugins", "exchange") or op.startswith("p."):
        return _plugins(lib, op, arg, text)
    if op in ("community", "code") or op.startswith(("c.", "k.")):
        import extension_tools54

        if op == "community" or op.startswith("c."):
            return extension_tools54.community(lib, op, arg, text)
        return extension_tools54.code(lib, op, arg, text)
    raise ValueError("未知扩展操作")


def handle(sid, op, arg, text, confirmed, call):
    sid = str(sid)
    positive(sid)
    if type(op) != str or not op.startswith("addon.") or type(arg) != str or type(text) != str:
        raise ValueError("扩展操作无效")
    if op[6:] in CONFIRM and confirmed is not True:
        raise ValueError("请先确认此操作")
    if re.fullmatch("@ref:[0-9a-f]{32}", arg):
        arg = _load(sid, op, arg[5:])
    try:
        if op == "addon.more":
            key, start, index = json.loads(arg)
            if type(start) != int or type(index) != int or min(start, index) < 0:
                raise ValueError("页码无效")
            source = _load(sid, "page", key)
            return _bounded(sid, source, (key, start, index))
        return _bounded(sid, _dispatch(sid, op[6:], arg, text, call))
    except (
        IndexError,
        KeyError,
        TypeError,
        AttributeError,
        json.JSONDecodeError,
        RecursionError,
    ) as exc:
        raise ValueError("内容无效或已变化，请刷新后重试") from exc
