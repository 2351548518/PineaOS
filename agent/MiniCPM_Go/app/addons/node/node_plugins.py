"""Single-invocation native plugin host. No plugin data is evaluated by Python."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import zipfile
import background

HERE = Path(__file__).resolve().parent
BIN = Path("/opt/pineacam/minicpm-go")
LOADER = Path("/lib/ld-linux-aarch64.so.1")
LIBS = (
    "libdl.so.2",
    "libstdc++.so.6",
    "libm.so.6",
    "libgcc_s.so.1",
    "libpthread.so.0",
    "libc.so.6",
)
FORM = "pineacam.node.v1"
WITH_NPM = "pineacam.node.v2"
MODULE = r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*"
NPM_SIZE = 512 * 1024
TITLES = {
    "toolbox": "工具箱",
    "quick": "快捷助手",
    "duration": "毫秒换算",
    "files": "文件摘要",
    "usage": "用量面板",
    "album": "图集",
    "styles": "专注",
    "workbench": "表单工作台",
}


def encode(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def parse(text):
    def strict(pairs):
        d = dict(pairs)
        if len(pairs) != len(d):
            raise ValueError()
        return d

    return json.loads(text, object_pairs_hook=strict)


def modules(obj):
    """Expand only a bounded JSON map. No archive extraction or filesystem links."""
    if obj.get("format") != WITH_NPM:
        return {}
    import base64, zlib

    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(base64.b64decode(obj["npm"], validate=True), NPM_SIZE + 1)
        if len(raw) > NPM_SIZE or not stream.eof or stream.unused_data:
            raise ValueError()
        trees = parse(raw.decode())
        if type(trees) != dict or not 1 <= len(trees) <= 24:
            raise ValueError()
        paths = set()
        for path, files in trees.items():
            if not path.startswith("node_modules/") or len(path) > 240 or type(files) != dict:
                raise ValueError()
            names = path[13:].split("/node_modules/")
            if any(
                not re.fullmatch(MODULE, n)
                or n.startswith(("@deepseek-ai/", "@dsh-go/"))
                or n == "@standard-schema/spec"
                for n in names
            ):
                raise ValueError()
            if len(names) > 1 and path.rsplit("/node_modules/", 1)[0] not in trees:
                raise ValueError()
            manifest = parse(files["package.json"])
            if manifest.get("name") != names[-1] or manifest.get("scripts") or manifest.get("bin"):
                raise ValueError()
            for k, v in files.items():
                if (
                    type(v) != str
                    or "\0" in v
                    or not re.fullmatch(r"[A-Za-z0-9_@][A-Za-z0-9._@/+~-]{0,159}", k)
                ):
                    raise ValueError()
                if any(
                    not p or p.startswith(".") or p.lower() == "node_modules" for p in k.split("/")
                ):
                    raise ValueError()
                if k.lower() not in (
                    "license",
                    "license.md",
                    "license.txt",
                    "licence",
                    "notice",
                    "notice.md",
                ) and not k.endswith((".js", ".mjs", ".cjs", ".json")):
                    raise ValueError()
                key = (path + "/" + k).lower()
                if key in paths or len(paths) >= 256:
                    raise ValueError()
                paths.add(key)
        return trees
    except (TypeError, ValueError, AttributeError, KeyError, zlib.error, RecursionError):
        raise ValueError("检查 npm 离线依赖包") from None


def decode(raw):
    try:
        if len(raw.encode()) > 48000:
            raise ValueError()
        obj = parse(raw)
        files = obj["files"]
        if type(files) != dict or len(files) > 32:
            raise ValueError()
        if obj["format"] == WITH_NPM and set(obj) == {"format", "files", "npm"}:
            modules(obj)
        elif obj["format"] != FORM or set(obj) != {"format", "files"}:
            raise ValueError()
        for name, text in files.items():
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._/-]{0,132}", name):
                raise ValueError()
            if any(not p or p.startswith(".") or p == "node_modules" for p in name.split("/")):
                raise ValueError()
            if name not in ("LICENSE", "cordis.patch.yml") and not name.endswith(
                (".js", ".mjs", ".cjs", ".json")
            ):
                raise ValueError()
            if type(text) != str or "\0" in text:
                raise ValueError()
        pkg = parse(files["package.json"])
        if not re.fullmatch(r"(?:@[A-Za-z0-9_-]+/)?[\w.-]{1,64}", pkg["name"]):
            raise ValueError()
        main = pkg.get("main", "index.js").removeprefix("./")
        if main not in files or not main.endswith((".js", ".mjs", ".cjs")):
            raise ValueError()
        if len(encode(obj).encode()) > 48000:
            raise ValueError()
        return obj
    except (ValueError, TypeError, RecursionError, KeyError, AttributeError):
        raise ValueError("检查 Node 插件的名称、路径、入口及大小") from None


def ident(spec):
    return hashlib.sha256(encode(spec).encode()).hexdigest()


def example(name):
    if name not in TITLES:
        raise ValueError("未知示例")
    prefix = "builtins/" + name + "/"
    with zipfile.ZipFile(HERE / "node_bundle.zip") as z:
        if name == "duration":
            return decode(z.read("builtins/duration.node.json").decode())
        files = {s[len(prefix) :]: z.read(s).decode() for s in z.namelist() if s.startswith(prefix)}
    return decode(encode(dict(format=FORM, files=files)))


def stage(root, spec, request):
    root.chmod(0o755)

    def put(name, data):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        for p in path.parents:
            if p == root:
                break
            p.chmod(0o755)
        with path.open("xb") as f:
            f.write(data)
        path.chmod(0o444)

    with zipfile.ZipFile(HERE / "node_bundle.zip") as z:
        for s in z.namelist():
            if s.startswith("node_modules/") and ".." not in s:
                put(s, z.read(s))
    put("node_host.mjs", (HERE / "node_host.mjs").read_bytes())
    put("request.json", encode(request).encode())
    obj = decode(encode(spec))
    for name, body in obj["files"].items():
        put("plugin/" + name, body.encode())
    for prefix, files in modules(obj).items():
        for path, content in files.items():
            put("plugin/" + prefix + "/" + path, content.encode())


def runtime(root):
    def readonly(file):
        p = file.resolve(strict=True)
        st = p.stat()
        if st.st_uid or not stat.S_ISREG(st.st_mode) or st.st_mode & 0o6022:
            raise ValueError("插件运行时权限不正确")
        return p

    for file, rel in [(BIN / "node", "node"), (LOADER, "lib/" + LOADER.name)] + [
        (Path("/lib/aarch64-linux-gnu") / name, "lib/aarch64-linux-gnu/" + name) for name in LIBS
    ]:
        dest = root / rel
        dest.parent.mkdir(exist_ok=True, parents=True)
        dest.parent.chmod(0o755)
        os.link(readonly(file), dest)
    return readonly(BIN / "node-guard")


def selected(items):
    """Use only bytes explicitly selected by the human in this workspace."""
    import base64

    if not 1 <= len(items) <= 4:
        raise ValueError("请选择 1 至 4 个文件")
    picked = []
    for name, text in items:
        raw = text.encode()
        if (
            len(raw) > 48000
            or not name
            or not name.isprintable()
            or any(x in name for x in ("/", "\\"))
        ):
            raise ValueError("文件过大或文件名无效")
        picked.append(dict(name=name, data=base64.b64encode(raw).decode()))
    return dict(kind="panels", id="files", action="selected", picked=picked)


def checked_digests(request, answer):
    import base64

    try:
        files = answer["effects"][0]["data"]["files"]
        if len(files) != len(request["picked"]):
            raise ValueError()
        lines = []
        for source, actual in zip(request["picked"], files):
            raw = base64.b64decode(source["data"], validate=True)
            token = hashlib.sha256(raw).hexdigest()
            if (
                actual["title"] != source["name"]
                or actual["subtitle"] != token
                or actual["trailing"] != f"{len(raw)} B"
            ):
                raise ValueError()
            lines.append(actual["title"] + " · " + actual["trailing"] + "\n" + actual["subtitle"])
        return "SHA-256 已复核\n\n" + "\n\n".join(lines)
    except (ValueError, KeyError, IndexError, TypeError):
        raise ValueError("文件摘要未通过复核") from None


def run(spec, request):
    maximum = 16384
    if "picked" in request:
        if spec != example("files") or request.get("action") != "selected":
            raise ValueError("只有内置文件摘要可读取已选内容")
        maximum = 264000
    if len(encode(request).encode()) > maximum:
        raise ValueError("本次输入过长")
    try:
        with tempfile.TemporaryDirectory(prefix="node-run-", dir=background.UI) as folder:
            root = Path(folder)
            stage(root, spec, request)
            guard = runtime(root)
            # No inherited descriptors, keys, writable files, devices or /proc.
            # The watchdog is in the guard so pipe pressure cannot delay termination.
            with subprocess.Popen(
                [str(guard)],
                cwd=root,
                env={},
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            ) as proc:
                output = proc.stdout.read(64001)
                if len(output) > 64000:
                    proc.kill()
                    raise ValueError("插件输出过长")
                if proc.wait(timeout=7):
                    raise ValueError("运行超限或隔离启动失败")
            answer = parse(output.decode())
            if not isinstance(answer, dict):
                raise ValueError("插件输出无效")
            if "error" in answer:
                code = str(answer["error"])
                raise ValueError(
                    {
                        "missing-service": "插件需要本机未提供的服务",
                        "invalid-output": "插件结果未通过输出校验",
                        "bad-input": "参数不符合插件声明",
                        "guard-denied": "插件的执行条件未满足",
                        "TOOL_ARGS": "工具参数不符合要求",
                    }.get(code, "插件不支持此操作或执行异常")
                )
            return answer
    except (UnicodeError, json.JSONDecodeError, RecursionError, TypeError):
        raise ValueError("插件未返回有效的结果") from None
    except (OSError, subprocess.TimeoutExpired, zipfile.BadZipFile):
        raise ValueError("Node 运行环境不可用，已停止") from None


class Store:
    def __init__(self, sid):
        if not re.fullmatch("[0-9]{1,14}", str(sid)):
            raise ValueError("会话无效")
        self.path = background.UI / ("node-" + str(sid) + ".json")

    def state(self):
        if not self.path.exists():
            return {}
        try:
            if self.path.is_symlink() or self.path.stat().st_size > 900000:
                raise ValueError()
            items = parse(self.path.read_text("utf8"))
            if not isinstance(items, dict) or len(items) > 16:
                raise ValueError()
            for key, row in items.items():
                if ident(decode(encode(row["spec"]))) != key or type(row["on"]) != bool:
                    raise ValueError()
            return items
        except (TypeError, ValueError, RecursionError, KeyError):
            raise ValueError("插件目录损坏") from None

    def entry(self, key):
        if key in TITLES:
            return dict(on=True, spec=example(key))
        row = self.state().get(key)
        if not row:
            raise ValueError("找不到插件")
        return row

    def update(self, op, key=None, spec=None):
        allrows = self.state()
        if op == "install":
            spec = decode(encode(spec))
            key = ident(spec)
            if len(allrows) >= 16:
                raise ValueError("插件库已满")
            if key in allrows:
                raise ValueError("此版本已安装")
            allrows[key] = dict(spec=spec, on=False)
        elif key not in allrows:
            raise ValueError("未知插件")
        elif op == "toggle":
            allrows[key]["on"] = not allrows[key]["on"]
        elif op == "delete":
            del allrows[key]
        else:
            raise ValueError("未知操作")
        background.save(self.path, allrows)
        return key

    def execute(self, key, request):
        row = self.entry(key)
        if not row["on"]:
            raise ValueError("请先核对并启用插件")
        return run(row["spec"], request)
