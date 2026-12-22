"""Read-only local Agent Skills. Discovery never publishes, imports or runs a skill.

The caller controls explicit activation and the independent manual/model gates.
Only text is exposed. Tool grants, hooks, commands and scripts have no runtime
semantics here. A deliberately small YAML subset keeps the reader dependency-free.
"""

import io
import json
import os
from pathlib import Path
import re
import shlex
import stat

_MAX = 65536
_NAME = r"[a-z0-9一-鿿]+(?:-[a-z0-9一-鿿]+)*"
_REF = (
    r"references/(?:[\w-][\w .-]{0,60}/){0,2}[\w-][\w .-]{0,96}\.(?:md|txt|json|csv|rst|yaml|yml)"
)
_ARG = re.compile(
    r"(?:(?<!\\)(\\))?\$(?:ARGUMENTS(?:\[([0-9]{1,5})\])?(?![A-Za-z0-9_])|([0-9]{1,5})(?![0-9]))"
)


def _require(ok, reason="技能包格式不正确"):
    if not ok:
        raise ValueError(reason)


def _name(value):
    _require(
        isinstance(value, str) and len(value) <= 64 and re.fullmatch(_NAME, value),
        "技能名不符合规范",
    )
    return value


def _args(value):
    _require(
        isinstance(value, str)
        and len(value.encode()) <= 2048
        and all(c.isprintable() or c == "\t" for c in value),
        "技能参数过长或包含换行符",
    )
    return value


def slash(text):
    text = text.strip()
    if not text.startswith("/"):
        return None
    fields = text[1:].split(maxsplit=1)
    _require(fields and "\n" not in text and "\r" not in text, "请单行输入 /技能名 参数")
    return _name(fields[0]), _args(fields[1] if len(fields) > 1 else "")


def render(text, args):
    """One pass only. No shell, environment expansion or recursive substitution."""
    _require(isinstance(text, str) and len(text.encode()) <= _MAX, "技能正文过长")
    args = _args(args)
    seen = False
    words = None
    total = len(text.encode())

    def replace(match):
        nonlocal seen, words, total
        if match[1]:
            return match[0][1:]
        index = match[2] or match[3]
        value = args
        if index is not None:
            if words is None:
                try:
                    words = shlex.split(args)
                except ValueError:
                    raise ValueError("技能参数引号不成对") from None
            if int(index) >= len(words):
                return match[0]
            value = words[int(index)]
        seen = True
        total += len(value.encode()) - len(match[0])
        _require(total <= 73728, "展开后的技能过长")
        return value

    result = _ARG.sub(replace, text)
    if args and not seen:
        result += "\n\nARGUMENTS: " + args
    return result


def _scalar(raw):
    raw = raw.strip()
    if raw.startswith('"'):
        value, end = json.JSONDecoder().raw_decode(raw)
        _require(not raw[end:].strip() or raw[end:].lstrip().startswith("#"))
        return value
    if raw.startswith("'"):
        match = re.fullmatch(r"'((?:[^']|'')*)'\s*(?:#.*)?", raw)
        _require(match)
        return match[1].replace("''", "'")
    _require(not raw.startswith(("!", "&", "*")), "不支持 YAML 别名或标签")
    return re.split(r"\s+#", raw, 1)[0].strip()


def _fields(lines):
    fields = {}
    block = None
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.startswith(" "):
            _require(block is not None)
            block.append(line.strip())
            continue
        match = re.fullmatch(r"([A-Za-z][\w-]*):(?:[ \t]+(.*))?", line)
        _require(match, "不支持此 YAML 头部")
        key = match[1]
        _require(
            key not in fields
            and key
            not in (
                "disableModelInvocation",
                "modelInvocable",
                "userInvocable",
                "disable_model_invocation",
                "user_invocable",
            ),
            "技能头部字段重复或不兼容",
        )
        block = []
        fields[key] = ((match[2] or "").strip(), block)

    def get(key, default=""):
        if key not in fields:
            return default
        raw, lines = fields[key]
        if raw in ("|", ">", "|-", ">-", "|+", ">+"):
            return ("\n" if raw[0] == "|" else " ").join(lines)
        _require(not lines or key in ("description", "compatibility", "whenToUse", "when_to_use"))
        return _scalar(" ".join([raw, *lines]))

    def flag(key, default):
        value = get(key, default).lower()
        _require(
            value in ("true", "1", "yes", "on", "false", "0", "no", "off"), "技能调用开关格式错误"
        )
        return value in ("true", "1", "yes", "on")

    return dict(
        name=get("name"),
        description=get("description"),
        argument_hint=get("argument-hint"),
        license=get("license"),
        compatibility=get("compatibility"),
        when_to_use=get("whenToUse") or get("when_to_use"),
        disable_model_invocation=flag("disable-model-invocation", "false"),
        user_invocable=flag("user-invocable", "true"),
    )


def _parse(raw, folder, preview=False):
    raw = raw.decode("utf-8-sig").replace("\r\n", "\n")
    _require("\x00" not in raw and "\r" not in raw)
    header = []
    if raw.split("\n", 1)[0].strip() == "---":
        end = re.search(r"(?m)^---[ \t]*$", raw[raw.index("\n") + 1 :] if "\n" in raw else "")
        _require(end and end.start() < 8192, "技能元数据缺少结束标记或过长")
        start = raw.index("\n") + 1
        header = raw[start : start + end.start()].splitlines()
        raw = raw[start + end.end() :]
    result = _fields(header)
    name = _name(result["name"] or folder)
    _require(not folder or folder == name, "技能名和目录名不一致")
    result["name"] = name
    desc = result["description"] or raw.strip().split("\n", 1)[0].lstrip("# ").strip()
    _require(
        0 < len(desc) <= 1024 and len(result["compatibility"]) <= 500,
        "请检查技能描述或兼容信息长度",
    )
    result["description"] = desc
    if not preview:
        _require(raw.strip(), "技能正文为空")
        result["text"] = raw.strip()
    return result


def _directory(root, *parts, create=False):
    path = Path(root)
    for part in ("", *parts):
        path = path / part
        if create:
            path.mkdir(mode=0o700, exist_ok=True)
        st = path.lstat()
        if not stat.S_ISDIR(st.st_mode) or getattr(st, "st_file_attributes", 0) & 1024:
            raise NotADirectoryError("技能目录不能是链接")
    return path


def _read(root, relative, limit=_MAX, preview=False):
    """On Linux walk each component by descriptor, never following links."""
    parts = Path(relative).parts
    if os.name == "posix":
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        handle = os.open(root, flags)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags, dir_fd=handle)
                os.close(handle)
                handle = child
            st = os.stat(parts[-1], dir_fd=handle, follow_symlinks=False)
            _require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1)
            fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=handle)
        finally:
            os.close(handle)
    else:
        path = _directory(root, *parts[:-1]) / parts[-1]
        st = path.lstat()
        _require(
            stat.S_ISREG(st.st_mode)
            and st.st_nlink == 1
            and not getattr(st, "st_file_attributes", 0) & 1024
        )
        fd = os.open(path, os.O_RDONLY | os.O_BINARY)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(stream.fileno())
        _require(
            stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and st.st_size <= limit,
            "技能文件不可读或过大",
        )
        if preview:
            head = stream.readline(8193)
            if head.removeprefix(b"\xef\xbb\xbf").strip() == b"---":
                while len(head) < 8192:
                    line = stream.readline(8193)
                    head += line
                    if not line or line.strip() == b"---":
                        break
                if not re.search(rb"(?m)^description:[ \t]*\S", head):
                    while len(head) < 16384:
                        line = stream.readline(8193)
                        head += line
                        if not line or line.strip():
                            break
            return head
        raw = stream.read(limit + 1)
        _require(len(raw) <= limit)
        return raw


def _locations(sid):
    sid = str(sid)
    _require(re.fullmatch(r"[1-9][0-9]{0,17}", sid), "无效会话")
    return [
        prefix + suffix
        for prefix in ("projects/" + sid + "/", "")
        for suffix in ("skills", ".claude/skills", ".agents/skills")
    ]


def _ref(path):
    return (
        isinstance(path, str)
        and len(path.encode()) <= 240
        and re.fullmatch(_REF, path, re.I)
        and ".." not in path
    )


def discover(data, sid):
    """Return local metadata only. Project packages take precedence."""
    found = {}
    for folder in _locations(sid):
        try:
            path = _directory(data, *folder.split("/"))
            for entry in path.iterdir():
                name = entry.name
                if name in found:
                    continue
                try:
                    src = folder + "/" + _name(name)
                    info = _parse(_read(data, src + "/SKILL.md", preview=True), name, True)
                    found[name] = dict(info, source=src)
                    if len(found) >= 96:
                        break
                except (ValueError, OSError):
                    continue
        except (ValueError, OSError):
            continue
        if len(found) >= 96:
            break
    return [found[key] for key in sorted(found)]


def _open(data, sid, name):
    for folder in _locations(sid):
        src = folder + "/" + _name(name)
        try:
            raw = _read(data, src + "/SKILL.md")
            return dict(_parse(raw, name), source=src)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError:
            raise ValueError("技能文件不可读") from None
    raise ValueError("未找到本地技能")


def load(data, sid, name, args=None):
    result = _open(data, sid, name)
    if args is not None:
        result["text"] = render(result["text"], args)
    refs = []
    pending = ["references"]
    while pending and len(refs) < 24:
        base = pending.pop()
        try:
            directory = _directory(data, *result["source"].split("/"), *base.split("/"))
            for child in directory.iterdir():
                rel = base + "/" + child.name
                st = child.lstat()
                if stat.S_ISDIR(st.st_mode) and rel.count("/") < 3 and len(pending) < 24:
                    pending.append(rel)
                if (
                    _ref(rel)
                    and stat.S_ISREG(st.st_mode)
                    and st.st_nlink == 1
                    and st.st_size <= _MAX
                ):
                    refs.append(rel)
                    if len(refs) >= 24:
                        break
        except (ValueError, OSError):
            continue
    result["references"] = sorted(refs)
    return result


def read_reference(data, sid, name, path):
    _require(_ref(path), "只读本技能 references/ 下的文本文件")
    row = load(data, sid, name)
    _require(path in row["references"], "未找到允许的参考文件")
    try:
        value = _read(data, row["source"] + "/" + path).decode("utf-8-sig")
        _require("\x00" not in value, "只支持 UTF-8 文本")
        return value
    except OSError:
        raise ValueError("参考文件不可读") from None


def import_zip(data, sid, archive, *, project=True):
    """Install one inert package from bytes or a local inbox ZIP. Never activate."""
    import tempfile
    import zipfile
    import zlib

    limit = 512 * 1024
    locations = _locations(sid)
    try:
        if not isinstance(archive, bytes):
            source = Path(archive)
            _require(
                source.parent in (Path("."), Path(data) / "inbox")
                and re.fullmatch(r"[\w-][\w.-]{0,100}\.zip", source.name, re.I),
                "请选择 inbox/ 中的本地 ZIP",
            )
            archive = _read(data, "inbox/" + source.name, limit)
        _require(len(archive) <= limit, "技能压缩包不能超过 512 KiB")
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            items = bundle.infolist()
            _require(
                len(items) <= 56 and sum(i.file_size for i in items) <= limit,
                "技能包文件过多或展开后过大",
            )
            manifests = [
                i.filename for i in items if re.fullmatch(r"(?:[^/]+/)?SKILL\.md", i.filename)
            ]
            _require(len(manifests) == 1, "请选择只含一个 SKILL.md 的技能包")
            prefix = manifests[0][:-8]
            folder = prefix.rstrip("/")
            if prefix:
                _name(folder)
            files = {}
            for item in items:
                path = item.filename
                mode = stat.S_IFMT(item.external_attr >> 16)
                _require(
                    path == item.orig_filename
                    and path.startswith(prefix)
                    and "\\" not in path
                    and not item.flag_bits & 1
                    and item.compress_type in (0, 8),
                    "压缩包条目不安全",
                )
                rel = path[len(prefix) :]
                if item.is_dir():
                    _require(mode in (0, stat.S_IFDIR) and (not rel or _ref(rel + "index.md")))
                    continue
                _require(
                    mode in (0, stat.S_IFREG)
                    and item.file_size <= _MAX
                    and len(files) < 25
                    and (rel == "SKILL.md" or _ref(rel))
                    and rel.casefold() not in {p.casefold() for p in files},
                    "仅支持 SKILL.md 和不超过 24 个 references/ 文本文件",
                )
                raw = bundle.read(item)
                _require("\x00" not in raw.decode("utf-8-sig"), "只支持 UTF-8 文本")
                files[rel] = raw
        result = _parse(files["SKILL.md"], folder)
        name = result["name"]
        _require(name not in {p["name"] for p in discover(data, sid)}, "已有同名技能")
        target = locations[0] if project else "skills"
        base = _directory(data, *target.split("/"), create=True)
        _require(not os.path.lexists(base / name), "已有同名目录")
        with tempfile.TemporaryDirectory(dir=base, prefix=".import-") as tmp:
            for rel, content in files.items():
                dest = Path(tmp) / name / rel
                dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with dest.open("xb") as output:
                    output.write(content)
            (Path(tmp) / name).rename(base / name)
        result.pop("text")
        return dict(result, source=target + "/" + name)
    except (
        OSError,
        zipfile.BadZipFile,
        EOFError,
        zlib.error,
        NotImplementedError,
        RuntimeError,
    ) as exc:
        raise ValueError("无法导入本地 ZIP，请检查内容和目录") from exc
