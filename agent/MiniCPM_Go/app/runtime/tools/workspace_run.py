"""Explicit local actions for the manual foreground composer only.

Keep requests and reports out of model messages, tool schemas and chat history.
The only file interface is the current session's workspace API. Commands run as
separate transient users. A command never receives a workspace or host path.
"""

import re
import secrets
import subprocess
import time
from typing import NamedTuple

import harness


class Step(NamedTuple):
    op: str
    name: str = ""
    text: str = ""
    argv: tuple = ()


# No arbitrary options, external file operands, redirection, globbing or shell.
_FLAGS = {
    "uname": ("-a", "-s", "-r", "-m", "-n", "-sr"),
    "ls": ("-a", "-l", "-la", "-al", "-lh", "-lah", "-alh"),
    "pwd": (),
    "date": ("-u",),
    "df": ("-h", "-k", "-m"),
    "free": ("-h", "-m", "-k"),
    "uptime": ("-p",),
}
_READERS = {"wc", "head", "tail", "grep", "cat"}
_NAME = re.compile(r"[\w][\w.-]*\.(?:txt|md|json|csv|log|py|cpp|h)")
_SECRET = re.compile(
    r"api[._-]?key|token|password|passwd|secret|credential|private[._-]?key|id_(?:rsa|ed25519)|(?:^|[._-])env[._-]|密钥|密码|私钥|凭据",
    re.I,
)
_SENSITIVE = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY|(?:api[._-]?key|password|passwd|token|secret|密钥|密码|私钥)['\"]?\s*[:=：]|[a-z]{2}-[a-z0-9_-]{20,}|Bearer\s+\S{8,}",
    re.I,
)
_PREFIX = re.compile(r"^(?:请(?:帮我)?|帮我)?\s*(?:在(?:当前)?工作区[中里]?\s*)?")
_CMD = re.compile(
    r"(?:(?:在)?终端(?:中|里)?\s*(?:(?:执行|运行)(?:命令)?|命令|(?=[:：]))|(?:执行|运行)命令|执行(?=\s+[a-z]))\s*[:：]?\s*(.*)"
)
_FILE = re.compile(r"(新建|创建|追加|读取)\s*(\S+?)(?:\s*(?:内容为|内容是|写入|内容[:：])\s*(.+))?")
_SEPARATOR = re.compile(r"(?:[，,][ \t]*)?(?:然后|接着|随后|\r?\n)\s*")
_MAX_STEPS = 8


def _valid(name):
    return (
        len(name.encode()) <= 124
        and _NAME.fullmatch(name)
        and ".." not in name
        and not _SECRET.search(name)
    )


def _terminal(command):
    words = command.split()
    if not words or len(command) > 256 or len(words) > 5:
        raise ValueError("请提供一条简短的本机命令")
    tool, *args = words
    if tool in _FLAGS:
        if args and (len(args) != 1 or args[0] not in _FLAGS[tool]):
            raise ValueError("命令不支持此参数或路径")
        return Step("command", argv=tuple(words))
    if tool not in _READERS:
        raise ValueError(
            "仅支持 uname、ls、pwd、date、df、free、uptime、wc、grep、head、tail 和 cat"
        )
    if not args or not _valid(args[-1]):
        raise ValueError("此命令需要当前工作区的单个文本文件名")
    name = args.pop()
    if tool == "wc" and (not args or args in (["-c"], ["-m"], ["-l"], ["-w"])):
        return Step("command", name, argv=(tool, *args))
    if tool in ("head", "tail") and (
        not args
        or (len(args) == 2 and args[0] == "-n" and re.fullmatch(r"[1-9][0-9]?|100", args[1]))
    ):
        return Step("command", name, argv=(tool, *args))
    if tool == "cat" and not args:
        return Step("command", name, argv=(tool,))
    if tool == "grep" and len(args) in (1, 2):
        if (len(args) == 1 or args[0] in ("-i", "-n")) and re.fullmatch(
            r"[\w][\w.,:+-]{0,63}", args[-1]
        ):
            return Step("command", name, argv=("grep", "-F", *args[:-1], "--", args[-1]))
    raise ValueError("请检查命令参数，示例为 wc -c 记录.txt 或 grep hello 记录.txt")


def parse(text):
    """Return () for ordinary chat. Reject a malformed local request in full."""
    if not isinstance(text, str):
        raise ValueError("请输入文字指令")
    first = _PREFIX.sub("", text.lstrip(), count=1)
    # With only a filename the existing chat agent drafts the initial body.
    # A path, a secret-like name or any explicit data stays on the local path.
    bare = re.fullmatch(r"(?:创建|新建)\s*([\w.-]+)", first)
    if bare and _valid(bare[1]) and "工作区" not in text:
        return ()
    if not (
        _CMD.match(first)
        or re.match(r"(?:新建|创建|读取|追加)\s*\S{1,124}\.", first)
        or re.match(r"(?:新建|创建|读取|追加)\s+[^\n]*?内容[为是:：]", first)
        or re.match(r"(?:新建|创建|读取|追加)\s*(?:[/\\.~]|[A-Za-z]:)", first)
        or (first.startswith(("新建", "创建", "读取", "追加")) and "工作区" in text[:16])
    ):
        return ()
    if len(text.encode()) > 8192 or any(not c.isprintable() and c not in "\n\r\t" for c in text):
        raise ValueError("本地指令过长或包含控制字符")
    pieces = _SEPARATOR.split(text.strip().rstrip("。"))
    if len(pieces) > _MAX_STEPS:
        raise ValueError("一次本地任务最多 8 步")
    steps = []
    previous = ""
    for piece in pieces:
        piece = _PREFIX.sub("", piece.strip(), count=1)
        if not piece or piece.endswith(("吗", "么", "?", "？")):
            raise ValueError("请直接输入每一步，不要使用问句")
        command = _CMD.fullmatch(piece)
        if command:
            step = _terminal(command[1])
            previous = ""
        else:
            file = _FILE.fullmatch(piece)
            if not file:
                raise ValueError("请明确每一步的文件名、内容或命令")
            verb, name, body = file.groups()
            op = {"新建": "create", "创建": "create", "读取": "read", "追加": "append"}[verb]
            if op == "append" and previous and body is None and re.fullmatch(r"[\w-]+", name):
                name, body = previous, name
            if not _valid(name):
                raise ValueError("请使用工作区的单一文本文件名，例如 记录.txt")
            if op == "read" and body is not None:
                raise ValueError("读取后只填写文件名")
            if op != "read" and (not body or not body.strip()):
                raise ValueError("请填写文件内容，例如 新建 记录.txt 内容为 hello")
            if body and _SENSITIVE.search(body):
                raise ValueError("不处理可能包含凭据的内容")
            step = Step(op, name, body or "")
            previous = name
        steps.append(step)
    return tuple(steps)


def _label(step):
    if step.op == "command":
        args = step.argv
        if args[0] == "grep":
            args = tuple(w for w in args if w not in ("--", "-F"))
        return "执行 " + " ".join(args) + (" " + step.name if step.name else "")
    return {"create": "新建", "append": "追加", "read": "读取"}[step.op] + " " + step.name


def describe(steps):
    return "\n".join(
        f"{i}. {_label(s)}" + (" 内容为 " + s.text if s.text else "")
        for i, s in enumerate(steps, 1)
    )


def _exec(step, stdin):
    # systemd creates and removes an empty per-invocation /run directory.
    # Never fall back to executing as the privileged GUI if isolation fails.
    unit = "minicpm-go-cmd-" + secrets.token_hex(8)
    cmd = [
        "/usr/bin/systemd-run",
        "--quiet",
        "--wait",
        "--collect",
        "--pipe",
        "--service-type=exec",
        "--unit=" + unit,
        "--setenv=LANG=C.UTF-8",
    ]
    for prop in (
        "DynamicUser=yes",
        "NoNewPrivileges=yes",
        "PrivateTmp=yes",
        "PrivateDevices=yes",
        "ProtectHome=yes",
        "ProtectSystem=strict",
        "ProtectKernelTunables=yes",
        "ProtectKernelModules=yes",
        "ProtectControlGroups=yes",
        "CapabilityBoundingSet=",
        "RestrictSUIDSGID=yes",
        "RestrictAddressFamilies=AF_UNIX",
        "UMask=0077",
        "RuntimeDirectory=" + unit,
        "RuntimeDirectoryMode=0700",
        "WorkingDirectory=/run/" + unit,
        "InaccessiblePaths=-/var/lib/minicpm-go -/maixapp/modelbest -/boot",
        "RuntimeMaxSec=5",
        "TimeoutStopSec=1",
        "TasksMax=6",
        "MemoryMax=48M",
        "LimitCORE=0",
    ):
        cmd.extend(("-p", prop))
    tool, *args = step.argv
    cmd.extend(("--", "/usr/bin/" + tool, *args))
    if tool == "df":
        cmd.append("/")  # Do not enumerate attached filesystems.
    try:
        proc = subprocess.run(
            cmd,
            input=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=7,
            close_fds=True,
            env={"LANG": "C.UTF-8", "PATH": "/usr/bin:/bin"},
        )
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("隔离终端未能启动或已超时") from None
    if tool == "grep" and proc.returncode == 1 and not proc.stderr:
        return "没有匹配行"
    if proc.returncode:
        raise ValueError("隔离终端执行失败，退出码 " + str(proc.returncode))
    return proc.stdout.decode("utf8", "replace").rstrip("\n") or "无输出"


def _display(text):
    cleaned = "".join(ch for ch in text[:1600].expandtabs(4) if ch == "\n" or ch.isprintable())
    return cleaned[:1600] + ("\n… 已截断" if len(text) > 1600 or len(cleaned) > 1600 else "")


def run(sid, text, service=None, *, confirmed=False, cancelled=None):
    """Run direct, manually submitted foreground text. No model input is allowed."""
    steps = parse(text)
    if not steps:
        raise ValueError("未找到本地指令")
    sid = str(sid)
    if not re.fullmatch(r"[1-9][0-9]{0,17}", sid):
        raise ValueError("会话编号无效")
    service = service or harness.call
    started = time.monotonic()
    mode = harness.execution_mode(sid)
    if mode != "full" and not (mode == "ask" and confirmed is True):
        raise ValueError("请在本机确认后再执行")

    def check():
        if cancelled and cancelled():
            raise ValueError("已停止")
        if time.monotonic() - started > 30:
            raise ValueError("本次任务已超时")
        if harness.execution_mode(sid) != mode:
            raise ValueError("会话权限已改变")

    def api(route, **kw):
        check()
        try:
            data = service(route, _sid=sid, **kw)
            if not isinstance(data, dict) or data.get("error"):
                raise ValueError()
            return data
        except (OSError, ValueError, TypeError, KeyError):
            raise ValueError("请核对当前会话、文件名或文件状态，未自动重试") from None

    def read(name):
        result = api("files", op="read", name=name)
        body = result.get("text")
        if not isinstance(body, str) or str(result.get("size")) != str(len(body.encode())):
            raise ValueError("文件内容不完整或超过工作区读取上限")
        if _SENSITIVE.search(body):
            raise ValueError("不处理可能包含凭据的文件")
        return body

    lines = []
    for index, step in enumerate(steps, 1):
        label = f"{index}. {_label(step)}"
        try:
            if step.op == "read":
                value = read(step.name)
            elif step.op in ("create", "append"):
                prefix = read(step.name) + "\n" if step.op == "append" else ""
                expected = prefix + step.text
                if len(expected.encode()) > 48000:
                    raise ValueError("文件将超过 48 KB")
                api("files", op=step.op, name=step.name, text=step.text)
                if read(step.name) != expected:
                    raise ValueError("写入后回读不一致，未自动重试")
                value = f"已回读核对，{len(expected.encode())} 字节"
            else:
                if step.name:
                    stdin = read(step.name).encode()
                else:
                    api("info")
                    stdin = b""
                check()
                value = _exec(step, stdin)
                if step.argv[0] == "ls":
                    listing = api("files", op="list").get("files", [])
                    names = [
                        row["name"]
                        for row in listing
                        if isinstance(row, dict)
                        and isinstance(row.get("name"), str)
                        and _valid(row["name"])
                    ]
                    value = (
                        "隔离终端目录\n"
                        + value
                        + "\n工作区文件\n"
                        + ("\n".join(names) or "暂无文件")
                    )
            lines.append(label + "\n" + _display(value))
        except ValueError as error:
            raise ValueError("\n".join([*lines, label + " 已停止", str(error)])) from None
    return "\n".join(lines)
