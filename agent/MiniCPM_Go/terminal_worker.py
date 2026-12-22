"""Bounded board console. Commands are interpreted here, never passed to a shell."""

import ast
import csv
import hashlib
import io
import json
import math
import operator
import os
from pathlib import Path
import shlex
import shutil
import stat
import time

TEXT_EXT = {".md", ".txt", ".json", ".csv", ".py", ".cpp", ".h", ".log"}
CHECK_EXT = {".py", ".json", ".csv"}
MAX_FILE = 48000
MAX_OUTPUT = 6000
MAX_PIPE = 64000
HELP = """本机终端 · 当前工作区
ls / du / pwd / date / uptime / df / free
sample 5    每秒记录一次板况，最多 12 次
cat 文件    head -n 8 文件    tail 文件
wc [-l|-c|-m] 文件    sha256 文件
grep 关键词 [文件]    sort 文件    uniq 文件
json 文件    csv 文件    check [文件]
run demo.py    calc (24+8)*3
cat 日志.log | grep 失败 | wc -l
空格文件名加引号。仅支持上述本机命令。"""


class CommandError(ValueError):
    """Safe to display. Never include tracebacks, absolute paths or environment."""


def require(condition, message):
    if not condition:
        raise CommandError(message)


def bounded(text):
    if len(text) <= MAX_OUTPUT:
        return text
    return text[:MAX_OUTPUT] + "\n… 输出已截断，可用 head 或 tail 查看片段"


def valid_name(name):
    return (
        name
        and not name.startswith(".")
        and len(name.encode("utf-8")) <= 124
        and all(c.isprintable() and c not in "/\\:" for c in name)
        and Path(name).suffix in TEXT_EXT
    )


class Workspace:
    """A read-only, single-session filesystem. On Linux anchor every access to a directory FD."""

    def __init__(self, sid):
        sid = str(sid)
        require(sid.isascii() and sid.isdecimal() and 0 < len(sid) <= 12, "会话编号无效")
        self.path = Path("files") / sid
        self.handle = None

    def __enter__(self):
        for directory in (self.path.parent, self.path):
            if directory.is_symlink():
                raise CommandError("工作区路径异常")
            if not directory.exists():
                return self
            require(directory.is_dir(), "工作区路径异常")
        if os.name == "posix":
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
            root = os.open("files", flags)
            try:
                self.handle = os.open(self.path.name, flags, dir_fd=root)
            finally:
                os.close(root)
        return self

    def __exit__(self, *_):
        if self.handle is not None:
            os.close(self.handle)

    def stat(self, name):
        require(valid_name(name), "仅支持当前会话中的文本文件名")
        if self.handle is None:
            require(os.name != "posix", "当前工作区没有此文件")
            st = (self.path / name).lstat()
        else:
            st = os.stat(name, dir_fd=self.handle, follow_symlinks=False)
        require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "不支持链接和特殊文件")
        return st

    def entries(self):
        if self.handle is None and (os.name == "posix" or not self.path.exists()):
            return []
        entries = []
        with os.scandir(self.handle if self.handle is not None else self.path) as stream:
            for file in stream:
                try:
                    entries.append((file.name, self.stat(file.name).st_size))
                except (CommandError, OSError, UnicodeError):
                    continue
                if len(entries) >= 120:
                    break
        return sorted(entries)

    def read(self, name):
        st = self.stat(name)
        require(st.st_size <= MAX_FILE, "文件超过 48 KB")
        if self.handle is None:
            fd = os.open(self.path / name, os.O_RDONLY | getattr(os, "O_BINARY", 0))
        else:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.handle)
        with os.fdopen(fd, "rb") as f:
            current = os.fstat(fd)
            require(
                os.path.samestat(st, current)
                and current.st_nlink == 1
                and stat.S_ISREG(current.st_mode),
                "文件已变化，请重试",
            )
            data = f.read(MAX_FILE + 1)
        require(len(data) <= MAX_FILE and b"\0" not in data, "仅支持 48 KB 内的 UTF-8 文本")
        return data.decode("utf-8")


class Arithmetic:
    """A deliberately small language with Python syntax, numeric values and bounded loops.

    No CPython bytecode execution, object access, imports, functions or file operations.
    """

    OPS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Lt: operator.lt,
        ast.Gt: operator.gt,
        ast.LtE: operator.le,
        ast.GtE: operator.ge,
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
    }
    BUILTINS = {"abs": abs, "min": min, "max": max, "round": round, "sqrt": math.sqrt}
    ALLOWED = (
        ast.Module,
        ast.Expr,
        ast.Expression,
        ast.Constant,
        ast.Assign,
        ast.AugAssign,
        ast.Name,
        ast.Load,
        ast.Store,
        ast.BinOp,
        ast.UnaryOp,
        ast.USub,
        ast.UAdd,
        ast.Compare,
        ast.If,
        ast.For,
        ast.Call,
        ast.Pass,
        ast.Pow,
        *OPS.keys(),
    )

    def __init__(self):
        self.variables = {"pi": math.pi}
        self.steps = 20000
        self.result = io.StringIO()

    def charge(self):
        self.steps -= 1
        require(self.steps >= 0, "超过 20000 步，缩短循环后重试")

    @staticmethod
    def number(x):
        require(type(x) in (int, float, bool) and abs(x) <= 10**60, "数值无效或超出范围")
        return x

    def binary(self, kind, left, right):
        if kind == ast.Pow:
            require(type(right) is int and 0 <= right <= 32, "幂指数只能为 0 至 32 的整数")
            return self.number(left**right)
        require(kind in self.OPS, "不支持该运算")
        return self.number(self.OPS[kind](left, right))

    def expression(self, node):
        self.charge()
        if isinstance(node, ast.Constant):
            return self.number(node.value)
        if isinstance(node, ast.Name):
            require(node.id in self.variables, "变量未定义")
            return self.variables[node.id]
        if isinstance(node, ast.BinOp):
            return self.binary(
                type(node.op), self.expression(node.left), self.expression(node.right)
            )
        if isinstance(node, ast.Compare):
            require(len(node.ops) == 1, "一次只能比较两个数")
            return self.binary(
                type(node.ops[0]), self.expression(node.left), self.expression(node.comparators[0])
            )
        if isinstance(node, ast.UnaryOp):
            val = self.expression(node.operand)
            return -val if isinstance(node.op, ast.USub) else +val
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            name = node.func.id
            require(
                name in self.BUILTINS and not node.keywords and 1 <= len(node.args) <= 12,
                "仅支持 abs、min、max、round、sqrt 数值函数",
            )
            args = [self.expression(x) for x in node.args]
            if name == "round" and len(args) > 1:
                require(type(args[1]) is int and abs(args[1]) <= 12, "保留位数范围为 -12 到 12")
            return self.number(self.BUILTINS[name](*args))
        raise CommandError("表达式不受支持")

    def statements(self, block):
        for node in block:
            self.charge()
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                self.variables[node.targets[0].id] = self.expression(node.value)
            elif isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name):
                prev = self.expression(node.target)
                self.variables[node.target.id] = self.binary(
                    type(node.op), prev, self.expression(node.value)
                )
            elif isinstance(node, ast.If):
                self.statements(node.body if self.expression(node.test) else node.orelse)
            elif isinstance(node, ast.For):
                iterator = node.iter
                require(
                    isinstance(node.target, ast.Name)
                    and isinstance(iterator, ast.Call)
                    and isinstance(iterator.func, ast.Name)
                    and iterator.func.id == "range"
                    and not iterator.keywords
                    and 1 <= len(iterator.args) <= 3
                    and not node.orelse,
                    "只支持 for 变量 in range(...)",
                )
                for n in range(*(self.expression(x) for x in iterator.args)):
                    self.charge()
                    self.variables[node.target.id] = n
                    self.statements(node.body)
            elif isinstance(node, ast.Expr):
                value = node.value
                require(
                    isinstance(value, ast.Call)
                    and isinstance(value.func, ast.Name)
                    and value.func.id == "print"
                    and not value.keywords,
                    "仅可用 print 输出",
                )
                for i, arg in enumerate(value.args):
                    if i:
                        self.result.write(" ")
                    if isinstance(arg, ast.Constant) and type(arg.value) is str:
                        self.result.write(arg.value)
                    else:
                        self.result.write(str(self.expression(arg)))
                self.result.write("\n")
                require(self.result.tell() <= MAX_OUTPUT, "脚本输出超过 6000 字符")
            elif not isinstance(node, ast.Pass):
                raise CommandError("仅支持赋值、算术、if、for 和 print")

    def run(self, text, calc=False):
        require(len(text) <= 8192, "脚本上限为 8192 字符")
        tree = ast.parse(text, mode="eval" if calc else "exec")
        for i, node in enumerate(ast.walk(tree)):
            require(i < 1500, "脚本过于复杂")
            require(isinstance(node, self.ALLOWED), "该脚本超出受限算术语法，请用 check 检查语法")
        if calc:
            return str(self.expression(tree.body))
        self.statements(tree.body)
        return self.result.getvalue().rstrip("\n") or "运行完成，无输出"


def invalid_json_number(_):
    raise CommandError("JSON 不支持 NaN 或无穷大")


def inspect_json(data):
    value = json.loads(data, parse_constant=invalid_json_number)
    # Bound pretty printing for deeply nested / adversarial JSON.
    level = [(value, 1)]
    while level:
        item, depth = level.pop()
        require(depth <= 20, "JSON 嵌套超过 20 层")
        if isinstance(item, (list, dict)):
            level.extend(
                (nested, depth + 1)
                for nested in (item.values() if isinstance(item, dict) else item)
            )
    return json.dumps(value, ensure_ascii=False, indent=2)


def inspect_csv(data):
    reader = csv.reader(io.StringIO(data), strict=True)
    header = next(reader, [])
    require(header and len(header) <= 128, "CSV 需要 1 到 128 列")
    sizes = [0] * len(header)
    totals = [0.0] * len(header)
    count = 0
    for count, row in enumerate(reader, 1):
        require(len(row) == len(header), f"CSV 第 {reader.line_num} 行列数不一致")
        for i, value in enumerate(row):
            try:
                x = float(value)
            except ValueError:
                continue
            if math.isfinite(x):
                sizes[i] += 1
                totals[i] += x
    lines = [f"{count} 条数据 · {len(header)} 列"]
    for i, label in enumerate(header):
        suffix = f" · {sizes[i]} 个数值，均值 {totals[i] / sizes[i]:.6g}" if sizes[i] else ""
        lines.append(f"{i + 1}. {label[:64]}{suffix}")
    return "\n".join(lines)


def check_files(ws, args):
    require(len(args) <= 1, "用法 check [文件]")
    names = args or [n for n, _ in ws.entries() if Path(n).suffix in CHECK_EXT]
    require(names and Path(names[0]).suffix in CHECK_EXT, "请提供 .py、.json 或 .csv 文件")
    report = []
    failed = 0
    for name in names:
        try:
            raw = ws.read(name)
            if name.endswith(".py"):
                # Syntax and scope diagnostics only. Never execute a code object.
                compile(raw, "<workspace>", "exec", dont_inherit=True)
            elif name.endswith(".json"):
                json.loads(raw, parse_constant=invalid_json_number)
            else:
                inspect_csv(raw)
            report.append(f"通过  {name}")
        except (SyntaxError, json.JSONDecodeError) as exc:
            failed += 1
            report.append(f"失败  {name} 第 {exc.lineno} 行 · {exc.msg[:75]}")
        except (ValueError, OSError, csv.Error, RecursionError, OverflowError):
            failed += 1
            report.append(f"失败  {name} 格式有误或文件不可读")
    result = f"检查 {len(names)} 项 · {failed} 项失败\n" + "\n".join(report)
    require(not failed, result)
    return result


def snapshot():
    with open("/proc/meminfo", "r", encoding="ascii") as mem:
        info = {line.split(":")[0]: int(line.split()[1]) for line in mem}
    with open("/proc/loadavg", "r", encoding="ascii") as load:
        avg = load.readline().split()[0]
    return f'{time.strftime("%H:%M:%S")}  可用 {info["MemAvailable"] // 1024} MiB  负载 {avg}'


def stage(ws, argv, source, progress):
    cmd, *args = argv
    if source is None:
        if cmd in ("help", "pwd", "ls", "du", "date", "uptime", "free", "df"):
            require(not args, f"{cmd} 无需参数")
            if cmd == "help":
                return HELP
            if cmd == "pwd":
                return f"工作区 /{ws.path.name}"
            if cmd == "ls":
                return "\n".join(f"{n}  {s} B" for n, s in ws.entries()) or "工作区为空"
            if cmd == "du":
                files = ws.entries()
                return f"{len(files)} 个文件 · {sum(s for _, s in files)} B"
            if cmd == "date":
                return time.strftime("%Y-%m-%d %H:%M:%S %Z")
            if cmd == "uptime":
                seconds = int(float(Path("/proc/uptime").read_text("ascii").split()[0]))
                return f"{seconds // 86400} 天 {seconds // 3600 % 24} 小时 {seconds // 60 % 60} 分"
            if cmd == "free":
                return snapshot()
            space = shutil.disk_usage(".")
            return f"存储可用 {space.free / 2**30:.2f} / {space.total / 2**30:.2f} GiB"
        if cmd == "sample":
            require(len(args) <= 1 and (not args or args[0].isdigit()), "用法 sample [1 到 12]")
            count = int(args[0]) if args else 5
            require(1 <= count <= 12, "采样次数应为 1 到 12")
            report = []
            for i in range(count):
                if i:
                    time.sleep(1)
                report.append(snapshot())
                if not progress("\n".join(report)):
                    return ""
            return "\n".join(report)
        if cmd == "calc":
            return Arithmetic().run(" ".join(args), calc=True)
        if cmd == "run":
            require(len(args) == 1 and args[0].endswith(".py"), "用法 run 算术脚本.py")
            return Arithmetic().run(ws.read(args[0]))
        if cmd == "check":
            return check_files(ws, args)
    if cmd == "grep":
        require(
            1 <= len(args) <= (2 if source is None else 1) and args[0], "用法 grep 关键词 [文件]"
        )
        if source is not None:
            pairs = [("", source)]
        elif len(args) == 2:
            pairs = [(args[1], ws.read(args[1]))]
        else:
            pairs = ((n, ws.read(n)) for n, size in ws.entries() if size <= MAX_FILE)
        lines = []
        length = 0
        for name, data in pairs:
            for i, line in enumerate(data.splitlines(), 1):
                if args[0] in line:
                    match = f"{name}:{i} {line}" if name else line
                    length += len(match) + 1
                    require(length <= MAX_PIPE, "搜索结果过多，请缩小范围")
                    lines.append(match)
        return "\n".join(lines)
    require(
        cmd in ("cat", "wc", "sort", "uniq", "head", "tail", "sha256", "json", "csv"),
        "命令不可用，输入 help 查看支持的操作",
    )
    if source is None:
        require(args, f"用法 {cmd} 文件名")
        source = ws.read(args.pop())
    if cmd in ("head", "tail"):
        require(
            not args or (len(args) == 2 and args[0] == "-n" and args[1].isdigit()),
            f"用法 {cmd} [-n 行数] 文件名",
        )
        count = int(args[1]) if args else 10
        require(1 <= count <= 1000, "行数范围为 1 到 1000")
        lines = source.splitlines()
        return "\n".join(lines[:count] if cmd == "head" else lines[-count:])
    if cmd == "wc":
        sizes = {
            "-l": len(source.splitlines()),
            "-m": len(source),
            "-c": len(source.encode("utf-8")),
        }
        if args:
            require(len(args) == 1 and args[0] in sizes, "用法 wc [-l|-m|-c] 文件名")
            return str(sizes[args[0]])
        return "{} 行 · {} 字符 · {} 字节".format(*sizes.values())
    require(not args, "多余的参数，文件名含空格时请加引号")
    if cmd == "cat":
        return source
    if cmd == "sort":
        return "\n".join(sorted(source.splitlines()))
    if cmd == "uniq":
        lines = source.splitlines()
        return "\n".join(x for i, x in enumerate(lines) if i == 0 or lines[i - 1] != x)
    if cmd == "sha256":
        return hashlib.sha256(source.encode("utf-8")).hexdigest()
    if cmd == "json":
        return inspect_json(source)
    return inspect_csv(source)


def run_command(sid, command, progress=lambda output: True):
    require(
        isinstance(command, str)
        and 0 < len(command.encode("utf-8")) <= 768
        and all(c.isprintable() for c in command),
        "请输入一行不超过 768 字节的命令",
    )
    require(not any(c in command for c in ";&<>\x60$\\"), "不支持重定向、脚本串联或命令替换")
    lexer = shlex.shlex(command, posix=True, punctuation_chars="|")
    lexer.whitespace_split = True
    lexer.commenters = ""
    stages = [[]]
    for token in lexer:
        if token == "|":
            stages.append([])
        else:
            stages[-1].append(token)
    require(len(stages) <= 6 and all(stages), "管线中需要 1 到 6 个命令")
    result = None
    with Workspace(sid) as ws:
        for argv in stages:
            result = stage(ws, argv, result, progress)
            require(len(result) <= MAX_PIPE, "中间结果过长，请缩小输入")
    return bounded(result.rstrip("\n") or "无输出")


def execute(db, job):
    """Called by the unprivileged one-job worker. Cancellation wins write races."""
    ident = (job["id"], job["sid"])

    def update(text):
        with db:
            return (
                db.execute(
                    "UPDATE jobs SET output=? WHERE id=? AND sid=? AND kind='terminal' AND state='running'",
                    (bounded(text), *ident),
                ).rowcount
                == 1
            )

    if not update(""):
        return
    state = "failed"
    try:
        output = run_command(job["sid"], job["text"], update)
        state = "done"
    except CommandError as e:
        output = str(e)
    except (SyntaxError, json.JSONDecodeError) as e:
        output = f"第 {e.lineno} 行 · {e.msg[:90]}"
    except (FileNotFoundError, OSError):
        output = "文件不可读、目录已变化或系统指标暂不可用"
    except (TypeError, ValueError, ArithmeticError, RecursionError, csv.Error):
        output = "格式、数值或参数错误，请检查命令和输入"
    output = bounded(output.encode("utf-8", "replace").decode("utf-8").replace("\0", "\ufffd"))
    with db:
        if db.execute(
            "UPDATE jobs SET state=?,output=? WHERE id=? AND sid=? AND kind='terminal' AND state='running'",
            (state, output, *ident),
        ).rowcount:
            summary = (
                f"终端 #{job['id']} "
                + ("完成" if state == "done" else "失败")
                + "，可在终端查看输出"
            )
            db.execute(
                "INSERT INTO events(sid,kind,text,ts) VALUES(?,?,?,?)",
                (job["sid"], "result" if state == "done" else "error", summary, int(time.time())),
            )
