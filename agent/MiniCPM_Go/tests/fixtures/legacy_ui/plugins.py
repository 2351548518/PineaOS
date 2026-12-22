"""Session-scoped Lua plugins. There is no API from chat or the network to this runner."""

import hashlib
import json
import re
import subprocess
import os
from pathlib import Path
from chat_ui import CARD, MINT, TEXT, TEAL, MUTE, TINT, GOLD
import background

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


class Library:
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


class PluginsUI:
    def plugins_handle(self, key):
        p, d = self.page, self.item or {}
        if key == "back":
            if p == "代码插件":
                key = "lab:more"
            elif p in ("插件管理", "导入代码", "详情") and d.get("plugin_parent"):
                key = d["plugin_parent"]
            else:
                return False
            if key == "lab:more":
                self.lab_action("more")
                return True
        if isinstance(key, tuple) and key[0] == "plugin":
            op, value = key[1:]
        elif isinstance(key, str) and key.startswith("plugin:"):
            op, value = key[7:], None
        else:
            return False
        lib = Library(self.library().sid)
        if op != "home" and d.get("plugin_sid", lib.sid) != lib.sid:
            raise ValueError("请先返回当前会话")

        def page(name, parent, **kw):
            self.goto(name, dict(plugin_sid=lib.sid, plugin_parent=parent, **kw))

        def detail(title, body, parent, button="", action=None, **kw):
            page(
                "详情",
                parent,
                title=title,
                body=body,
                button=button,
                action=action,
                alt="返回",
                alt_action=parent,
                **kw,
            )

        home = "plugin:home"
        if op == "home":
            page("代码插件", "lab:more", rows=lib.listing())
        elif op == "files":
            page(
                "导入代码", home, files=[f for f in self.library().sources() if f.endswith(".json")]
            )
        elif op == "preview":
            x = self.library()
            if value not in x.sources():
                raise ValueError("插件文件不存在")
            row = x._call("files", op="read", name=value)
            if int(row["size"]) != len(row["text"].encode()):
                raise ValueError("文件过大")
            spec = decode(row["text"])
            detail(
                spec["name"] + " · 检查源码",
                spec["description"] + "\nSHA-256 " + ident(spec) + "\n" + spec["code"],
                "plugin:files",
                "安装并保持关闭",
                "plugin:add",
                spec=spec,
            )
        elif op == "open":
            row = lib.listing().get(value)
            if not row:
                raise ValueError("找不到插件")
            page("插件管理", home, row=row, key=value)
        elif op in ("add", "remove", "toggle"):
            spec = d["spec"] if "spec" in d else d["row"]["spec"]
            lib.change(op, spec)
            self.plugins_handle(home if op == "remove" else ("plugin", "open", ident(spec)))
        elif op == "ask":
            self.lab_prompt("plugin:text", "只传递本次输入，不读取历史或文件")
        elif op == "text":
            parent = ("plugin", "open", d["key"])
            detail(
                "运行 " + d["row"]["spec"]["name"],
                "仅本地一次，不能联网、读写文件或操作设备。\n" + value,
                parent,
                "确认执行",
                "plugin:run",
                key=d["key"],
                payload=value,
            )
        elif op == "run":
            result = lib.execute(d["key"], d["payload"])
            detail("插件输出", result, ("plugin", "open", d["key"]), "保存到工作区", "plugin:save")
        elif op in ("export", "save"):
            body = encode(d["row"]["spec"]) if op == "export" else d["body"]
            name = self.library()._save("Lua", ".plugin.json" if op == "export" else ".txt", body)
            self.banner = "已保存 " + name
        elif op == "source":
            spec = d["row"]["spec"]
            detail(
                "Lua 5.3 · " + spec["name"],
                ident(spec) + "\n" + spec["code"],
                ("plugin", "open", d["key"]),
            )
        elif op == "forget":
            spec = d["row"]["spec"]
            detail(
                "移除 " + spec["name"],
                "不会删除工作区内的导出文件。",
                ("plugin", "open", d["key"]),
                "确认移除",
                "plugin:remove",
                spec=spec,
            )
        else:
            raise ValueError("未知插件操作")
        return True

    def plugins_content(self):
        p, d = self.page, self.item
        if p == "代码插件":
            if not self.background_seconds and not (self.live and self.live.active):
                self.button((158, 9, 382, 58), "Node.js · dsh-Go", "node:home", TINT, 19)
            self.lab_rows(
                [
                    (
                        row["spec"]["name"],
                        ("内置" if row.get("builtin") else "已启用" if row["on"] else "待启用")
                        + " · "
                        + row["spec"]["description"],
                        ("plugin", "open", key),
                    )
                    for key, row in d["rows"].items()
                ],
                ("导入 Lua 包", "plugin:files"),
            )
        elif p == "导入代码":
            self.lab_rows([(f, "检查源码后安装", ("plugin", "preview", f)) for f in d["files"]])
        elif p == "插件管理":
            row = d["row"]
            spec = row["spec"]
            self.text(22, 101, spec["name"], 25, TEAL, 585)
            self.text(22, 150, spec["description"], 18, TEXT, 590)
            self.text(22, 191, "纯文本 · 本地隔离执行 · " + ident(spec)[:14], 17, MUTE)
            self.button((18, 222, 312, 290), "检查源码", "plugin:source", TINT, 20)
            self.button((326, 222, 622, 290), "导出插件", "plugin:export", CARD, 20)
            if not row.get("builtin"):
                self.button(
                    (18, 302, 312, 370), "停用" if row["on"] else "启用", "plugin:toggle", CARD, 20
                )
                self.button((326, 302, 622, 370), "移除", "plugin:forget", CARD, 20)
            if row["on"]:
                self.button((18, 393, 622, 466), "输入内容", "plugin:ask", MINT, 21)
            else:
                self.text(24, 430, "核对源码后再启用", 20, GOLD)
        else:
            return False
        return True
