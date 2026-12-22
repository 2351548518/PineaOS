"""Session-local, data-only extensions and offline dsh-Go sharing.

The display process owns a small catalog. The worker receives a validated
snapshot with no paths, tool list or transport specified by the extension.
"""

import base64
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import zlib

STATE = Path("/var/lib/minicpm-go-ui")
COMMUNITY = Path(__file__).resolve().with_name("community.json")
MAX_FILE = 48000
MAX_INFLATE = 128 * 1024
MAX_FEED = 256 * 1024
MODES = {"prompt": [], "parallel": ["方案设计", "风险分析"], "pipeline": ["起草", "校订"]}
MAX_ITEMS = 48


def _text(value, limit, single=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"内容须为 1 至 {limit} 字符")
    value = value.strip()
    if any((not ch.isprintable() and ch not in ("\r\n\t" if not single else "")) for ch in value):
        raise ValueError("不支持控制字符")
    return value


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("JSON 重复字段")
        result[k] = v
    return result


def _invalid_number(_):
    raise ValueError("数值格式无效")


def _object(raw):
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8-sig")
        obj = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_number)
    except (RecursionError, ValueError, TypeError) as exc:
        raise ValueError("分享内容不是有效 JSON") from exc
    if type(obj) != dict:
        raise ValueError("需要 JSON 对象")
    return obj


def _digest(value):
    return hashlib.sha256(_dump(value).encode()).hexdigest()


def descriptor(name, instruction, mode="prompt", roles=None, description=None):
    name = _text(name, 40, True)
    instruction = _text(instruction, 4000)
    if type(mode) != str or mode not in MODES:
        raise ValueError("未知协作模式")
    if roles is None:
        roles = MODES[mode]
    if type(roles) != list or len(roles) not in ((0,) if mode == "prompt" else (2, 3)):
        raise ValueError("团队需选择 2 至 3 个执行角色")
    roles = [_text(role, 20, True) for role in roles]
    if len(set(roles)) != len(roles):
        raise ValueError("团队角色不可重复")
    description = (
        _text(description, 160, True) if description else " ".join(instruction.split())[:80]
    )
    return dict(name=name, instruction=instruction, mode=mode, roles=roles, description=description)


def parse_job(raw):
    data = _object(raw)
    if (
        set(data) != {"name", "input", "instruction", "mode", "roles", "v"}
        or type(data["v"]) != int
        or data["v"] != 1
        or len(raw.encode()) > 12000
    ):
        raise ValueError("无效的扩展任务")
    return descriptor(data["name"], data["instruction"], data["mode"], data["roles"]), _text(
        data["input"], 3000
    )


def _card(spec, uid=None, source="工作区", enabled=False, builtin=False):
    digest = _digest(spec)
    kind = "prompt" if spec["mode"] == "prompt" else "team"
    return dict(
        spec,
        kind=kind,
        id=uid or digest[:16],
        digest=digest,
        source=source,
        enabled=enabled,
        builtin=builtin,
    )


def _defaults():
    return {
        "decision": descriptor(
            "方案会审",
            "比较可行路线，说明代价、适用条件和最终建议。",
            "parallel",
            ["方案设计师", "成本评估师"],
        ),
        "audit": descriptor(
            "代码体检",
            "只审查给出的代码，列风险、修改建议和验证方式。",
            "parallel",
            ["可靠性工程师", "性能工程师"],
        ),
        "write": descriptor(
            "成稿编辑部",
            "保留事实与语气要求，交付一篇可直接使用的完整稿件。",
            "pipeline",
            ["撰稿人", "文字编辑"],
        ),
        "fix": descriptor(
            "故障排查组",
            "根据日志先定位故障，再给出低风险验证顺序和恢复条件。",
            "pipeline",
            ["故障分析员", "验证工程师"],
        ),
        "minutes": descriptor(
            "会议记录", "将会议记录分成已确定事项、行动项、未决问题。不要臆测负责人或时限。"
        ),
        "translate": descriptor(
            "双语校对", "中文翻成英文，英文翻成中文。核对数字、型号与单位，专有名词保留原文。"
        ),
        "extract": descriptor(
            "信息提取", "将文本中的对象、时间、动作、条件整理成 Markdown 表格，附上对应原文。"
        ),
        "verify": descriptor(
            "事实与假设", "区分材料中直接支持的事实、推断、缺少证据的结论和需要补充的实验。"
        ),
    }


@contextmanager
def _db():
    path = STATE / "extensions.sqlite3"
    if STATE.is_symlink() or path.is_symlink():
        raise ValueError("插件目录不可使用链接")
    if os.name == "posix":
        st = STATE.stat()
        if st.st_uid != os.geteuid() or st.st_mode & 0o077:
            raise ValueError("插件目录权限异常")
    try:
        with closing(sqlite3.connect(path, timeout=1)) as db, db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA cache_size=-128")
            if not db.execute("PRAGMA user_version").fetchone()[0]:
                db.executescript("""
                  CREATE TABLE IF NOT EXISTS catalog(
                    sid TEXT, id TEXT, data TEXT, enabled INTEGER, PRIMARY KEY(sid,id));
                  CREATE TABLE IF NOT EXISTS feed(id INTEGER PRIMARY KEY, data TEXT, ts INTEGER);
                  PRAGMA user_version=1;
                """)
                path.chmod(0o600)
            yield db
    except sqlite3.Error as exc:
        raise ValueError("扩展库暂时不可用") from exc


# dsh-Go uses raw DEFLATE and the first six bytes of SHA-256. This detects
# accidental corruption only. A successful check never grants execution.
def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def envelope(body):
    payload = _dump(body).encode()
    if len(payload) > MAX_INFLATE:
        raise ValueError("分享内容过大")
    compressor = zlib.compressobj(9, zlib.DEFLATED, -15)
    packed = compressor.compress(payload) + compressor.flush()
    code = _b64(packed) + "." + _b64(hashlib.sha256(payload).digest()[:6])
    return _dump(
        dict(
            dshgo=body["v"], kind=body["kind"], name=body.get("name", body.get("title")), code=code
        )
    )


def decode_code(code):
    if (
        not isinstance(code, str)
        or len(code) > MAX_FILE
        or not re.fullmatch(r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]{8}", code)
    ):
        raise ValueError("分享码格式不正确")
    data, checksum = code.split(".")
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
        stream = zlib.decompressobj(-15)
        payload = stream.decompress(raw, MAX_INFLATE + 1)
    except (zlib.error, ValueError) as exc:
        raise ValueError("分享码解压失败") from exc
    if (
        len(payload) > MAX_INFLATE
        or not stream.eof
        or stream.unused_data
        or stream.unconsumed_tail
        or _b64(hashlib.sha256(payload).digest()[:6]) != checksum
    ):
        raise ValueError("分享码超长、损坏或校验失败")
    return _object(payload)


def _feed(data):
    prompts = data.get("prompts")
    if (
        type(data.get("schema")) != int
        or data["schema"] != 1
        or type(prompts) != list
        or not 1 <= len(prompts) <= 64
    ):
        raise ValueError("社区内容版本或数量无效")
    result = []
    for item in prompts:
        if type(item) != dict:
            raise ValueError("社区条目有误")
        spec = descriptor(item.get("title"), item.get("prompt"), description=item.get("summary"))
        if spec not in result:
            result.append(spec)
    return result


def _heading(name, description):
    return f"---\nname: {name}\ndescription: {_dump(description)}\n---\n\n"


def _profile(body):
    if type(body.get("v")) != int or body["v"] != 1:
        raise ValueError("仅支持 dsh-Go v1 文本技能")
    skills = body.get("skills", [])
    if type(skills) != list or len(skills) > 32:
        raise ValueError("技能数量超限")
    items = []
    for skill in skills:
        if type(skill) != dict or type(skill.get("files")) != dict:
            raise ValueError("技能内容无效")
        files = skill["files"]
        if set(files) != {"SKILL.md"}:
            raise ValueError("仅支持单份 SKILL.md，不载入附加文件")
        name = skill.get("name")
        if type(name) != str or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}", name):
            raise ValueError("技能名无效")
        text = files["SKILL.md"]
        meta = skill.get("pineacam")
        if meta is not None:
            if type(meta) != dict or set(meta) != {"name", "description", "mode", "roles"}:
                raise ValueError("扩展配置无效")
            heading = _heading(name, _text(meta["description"], 160, True))
            if type(text) != str or not text.startswith(heading):
                raise ValueError("技能说明不匹配")
            spec = descriptor(instruction=text[len(heading) :], **meta)
        else:
            spec = descriptor(name[:40], text)
        items.append(spec)
    if body.get("agentsMd"):
        items.append(descriptor("AGENTS.md", body["agentsMd"]))
    if not items:
        raise ValueError("没有可导入的文本技能，不安装软件包")
    return items


def _redact(text):
    text = re.sub(
        r"-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:-----END [^\n]*PRIVATE KEY-----|\Z)",
        "[私钥已隐藏]",
        text,
        flags=re.S,
    )
    text = re.sub(
        r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|eyJ)[a-z0-9_./+-]{8,}", "[密钥已隐藏]", text
    )
    text = re.sub(r"(?i)(?:bearer|basic)\s+[\w./~+=-]+", "[授权已隐藏]", text)
    text = re.sub(
        r"""(?ix)(?:api[_-]?key|password|passwd|secret|token|access[_-]?key|密码|密钥)["']?\s*[:=：]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s,;}]+)""",
        "[凭据已隐藏]",
        text,
    )
    text = re.sub(r"(?i)https?://[^\s/@]+:[^\s/@]+@", "https://[凭据已隐藏]@", text)
    text = re.sub(r"(?i)(?:/(?:Users|home)/[^/\s]+|[a-z]:\\Users\\[^\\\s]+)", "~", text)
    return re.sub(r"!\[([^\]\n]*)\]\([^\n)]*\)", r"\1", text)


def _read_chat(body):
    rows = body.get("entries")
    if (
        type(body.get("v")) != int
        or body["v"] not in (1, 2)
        or type(body.get("schema")) != int
        or body["schema"] != 1
        or type(rows) != list
        or len(rows) > 1200
    ):
        raise ValueError("对话版本或消息数量不支持")
    name = _text(body.get("title") or "对话回放", 120, True)
    lines = []
    for msg in rows:
        if type(msg) != dict:
            raise ValueError("对话格式异常")
        who = msg.get("type")
        if who not in ("user", "reply") or not msg.get("text"):
            continue
        text = _text(msg["text"], 24000)
        lines.append(("用户" if who == "user" else "助手") + "\n" + _redact(text))
    text = "\n\n".join(lines)
    if not text or len(text.encode()) > MAX_FILE:
        raise ValueError("对话为空或长度超过工作区限制")
    digest = _digest([name, text])
    return dict(
        id=digest[:16],
        name=name,
        kind="conversation",
        description=f"{len(lines)} 条纯文本消息",
        instruction=text,
        mode="conversation",
        roles=[],
        digest=digest,
        source="dsh-Go",
        builtin=False,
        enabled=False,
    )


def preview_text(text, name=""):
    if not isinstance(text, str) or len(text.encode()) > MAX_FILE:
        raise ValueError("工作区文件不能超过 48000 字节")
    text = text.lstrip("\ufeff").strip()
    if name.lower().endswith(".md"):
        return [_card(descriptor(Path(name).stem[:40], text))]
    if not text.startswith("{"):
        data = decode_code(text)
    else:
        data = _object(text)
        if "dshgo" in data:
            data = decode_code(data.get("code"))
    kind = data.get("kind")
    if kind == "conversation":
        return [_read_chat(data)]
    if kind == "profile":
        items = _profile(data)
    elif kind == "plugin":
        raise ValueError("dsh-Go 软件包不能直接在板上执行，请使用文本技能")
    elif kind is None and "prompts" in data:
        items = _feed(data)
    elif kind == "pineacam" and set(data) == {
        "v",
        "kind",
        "name",
        "instruction",
        "mode",
        "roles",
        "description",
    }:
        if type(data["v"]) != int or data["v"] != 1:
            raise ValueError("扩展版本不支持")
        items = [descriptor(**{k: v for k, v in data.items() if k not in ("v", "kind")})]
    else:
        raise ValueError("请选择社区列表、扩展卡或 dsh-Go 对话")
    return [_card(spec) for spec in items]


def _download_feed():
    from http.client import HTTPException

    base = "/ccch1mneyyy/dsh-go/main/"
    deadline = time.monotonic() + 9
    # No credentials, proxy, URL arguments, cookies, redirects or model calls.
    for host, prefix in (
        ("raw.githubusercontent.com", base),
        ("cdn.jsdelivr.net", "/gh/ccch1mneyyy/dsh-go@main/"),
    ):
        try:
            return _fetch(host, prefix, deadline)
        except (OSError, HTTPException):
            if time.monotonic() >= deadline:
                break
    raise ValueError("社区连接失败，保留离线内容")


def _fetch(host, base, deadline):
    from http.client import HTTPSConnection

    for path in ("community.json", "app/assets/community/community.json"):
        conn = HTTPSConnection(host, timeout=min(4, max(0.5, deadline - time.monotonic())))
        try:
            conn.request(
                "GET",
                base + path,
                headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            )
            with conn.getresponse() as res:
                if res.status == 404 and path == "community.json":
                    continue
                if res.status != 200 or res.getheader("Content-Encoding", "identity") != "identity":
                    raise ValueError("社区源不可用或返回重定向")
                if res.length is not None and res.length > MAX_FEED:
                    raise ValueError("社区数据超过大小限制")
                buf = bytearray()
                while len(buf) <= MAX_FEED:
                    if time.monotonic() >= deadline:
                        raise ValueError("社区读取超时")
                    part = res.read1(min(16384, MAX_FEED + 1 - len(buf)))
                    if not part:
                        if res.length:
                            raise ValueError("社区内容不完整")
                        return _feed(_object(bytes(buf)))
                    buf.extend(part)
                raise ValueError("社区数据超过大小限制")
        finally:
            conn.close()
    raise ValueError("社区源不可用")


class Library:
    """All workspace reads and writes go through the existing bounded service."""

    def __init__(self, call, sid):
        self.call = call
        self.sid = str(sid)
        if not re.fullmatch(r"[0-9]{1,18}", self.sid):
            raise ValueError("请先选择会话")

    def _call(self, route, **kw):
        return self.call(route, _sid=self.sid, **kw)

    def catalog(self):
        defaults = _defaults()
        cards = {uid: _card(data, uid, "内置", True, True) for uid, data in defaults.items()}
        with _db() as db:
            for uid, body, enabled in db.execute(
                "SELECT id,data,enabled FROM catalog WHERE sid=? ORDER BY rowid DESC", (self.sid,)
            ):
                if uid in cards:
                    cards[uid]["enabled"] = bool(enabled)
                else:
                    cards[uid] = _card(descriptor(**_object(body)), uid, enabled=bool(enabled))
        return list(cards.values())

    def _find(self, uid):
        for item in self.catalog():
            if item["id"] == uid:
                return item
        raise ValueError("当前会话找不到此扩展")

    def _insert(self, spec, enabled):
        uid = "custom-" + _digest(spec)[:20]
        with _db() as db:
            db.execute("BEGIN IMMEDIATE")
            if (
                db.execute("SELECT count(*) FROM catalog WHERE sid=?", (self.sid,)).fetchone()[0]
                >= MAX_ITEMS
            ):
                raise ValueError("当前会话的扩展库已满")
            if db.execute("SELECT 1 FROM catalog WHERE sid=? AND id=?", (self.sid, uid)).fetchone():
                raise ValueError("这项扩展已经导入")
            db.execute(
                "INSERT INTO catalog VALUES(?,?,?,?)", (self.sid, uid, _dump(spec), int(enabled))
            )
        return _card(spec, uid, enabled=enabled)

    def create(self, name, instruction, mode="prompt", roles=None):
        return self._insert(descriptor(name, instruction, mode, roles), True)

    def enable(self, uid, enabled):
        item = self._find(uid)
        if type(enabled) != bool:
            raise ValueError("开关值无效")
        with _db() as db:
            if item["builtin"]:
                db.execute(
                    "INSERT OR REPLACE INTO catalog VALUES(?,?,?,?)",
                    (self.sid, uid, "{}", int(enabled)),
                )
            else:
                db.execute(
                    "UPDATE catalog SET enabled=? WHERE sid=? AND id=?",
                    (int(enabled), self.sid, uid),
                )
        return self._find(uid)

    def remove(self, uid):
        if self._find(uid)["builtin"]:
            raise ValueError("内置扩展可停用，不可删除")
        with _db() as db:
            db.execute("DELETE FROM catalog WHERE sid=? AND id=?", (self.sid, uid))

    def run(self, uid, text):
        card = self._find(uid)
        if not card["enabled"]:
            raise ValueError("请先检查并启用这项扩展")
        payload = _dump(
            dict(
                name=card["name"],
                input=text,
                v=1,
                mode=card["mode"],
                roles=card["roles"],
                instruction=card["instruction"],
            )
        )
        parse_job(payload)
        model = "MiniCPM5-1B" if card["mode"] == "prompt" else "MiniCPM5-2B"
        return self._call(
            "tasks", op="add", kind="chat", model=model, text=payload, extension="yes"
        )

    def sources(self):
        candidates = self._call("files", op="list")["files"]
        return [
            r["name"]
            for r in candidates
            if r["name"].lower().endswith((".md", ".txt", ".json", ".dshgo"))
        ]

    def preview(self, name):
        if not isinstance(name, str) or name.startswith(".") or re.search(r"[/\\:\x00]", name):
            raise ValueError("只允许工作区文件名")
        row = self._call("files", op="read", name=name)
        if int(row["size"]) != len(row["text"].encode()):
            raise ValueError("文件过大或内容不完整")
        return preview_text(row["text"], name)

    def _save(self, prefix, suffix, text):
        if len(text.encode()) > MAX_FILE:
            raise ValueError("导出内容过大")
        name = prefix + "-" + secrets.token_hex(5) + suffix
        self._call("files", op="create", name=name, text=text)
        return name

    def _import(self, item):
        if item["kind"] == "conversation":
            filename = self._save("回放", ".md", item["instruction"])
            return dict(item, file=filename)
        spec = descriptor(
            item["name"], item["instruction"], item["mode"], item["roles"], item["description"]
        )
        return self._insert(spec, False)

    def import_file(self, name, index=0, digest=None):
        cards = self.preview(name)
        if type(index) != int or not 0 <= index < len(cards):
            raise ValueError("条目不存在，请刷新")
        item = cards[index]
        if digest is not None and digest != item["digest"]:
            raise ValueError("文件已变更，请重新预览")
        return self._import(item)

    def export(self, uid):
        item = self._find(uid)
        meta = {k: item[k] for k in ("name", "description", "mode", "roles")}
        name = "pineacam-" + item["digest"][:12]
        skill = _heading(name, item["description"]) + item["instruction"]
        payload = {
            "v": 1,
            "kind": "profile",
            "name": item["name"],
            "skills": [{"name": name, "files": {"SKILL.md": skill}, "pineacam": meta}],
        }
        raw = _dump(payload)
        if _redact(raw) != raw or _redact(item["instruction"]) != item["instruction"]:
            raise ValueError("扩展可能含凭据或私密路径，请检查后再导出")
        return self._save("技能", ".dshgo.json", envelope(payload))

    def community(self):
        supplied = _feed(_object(COMMUNITY.read_bytes()))
        with _db() as db:
            row = db.execute("SELECT data FROM feed WHERE id=1").fetchone()
        results = {}
        for source, items in (
            ("内置精选", supplied),
            ("dsh-Go", json.loads(row[0]) if row else []),
        ):
            for spec in items:
                item = _card(descriptor(**spec), source=source)
                results.setdefault(item["digest"], item)
        return list(results.values())

    def refresh_community(self):
        items = _download_feed()
        with _db() as db:
            db.execute(
                "INSERT OR REPLACE INTO feed VALUES(1,?,?)", (_dump(items), int(time.time()))
            )
        return len(items)

    def import_community(self, digest):
        for item in self.community():
            if item["digest"] == digest:
                return self._import(item)
        raise ValueError("精选列表已变更，请重新选择")

    def _conversation(self):
        rows = self._call("history", query="")["events"]
        keep = []
        used = 0
        for row in rows:
            if row["kind"] not in ("user", "assistant") or not row["text"].strip():
                continue
            text = _redact(row["text"])
            size = len(text.encode())
            if used + size > 30000 or len(keep) >= 36:
                break
            keep.append((int(row["ts"]), row["kind"], text))
            used += size
        if not keep:
            raise ValueError("暂无可分享的文字对话")
        start = keep[-1][0]
        entries = []
        for ts, kind, text in reversed(keep):
            offset = max(0, ts - start) * 1000
            if kind == "user":
                entries.append(dict(type="turn", t=offset))
            entries.append(dict(type="user" if kind == "user" else "reply", t=offset, text=text))
        return dict(
            v=2,
            schema=1,
            kind="conversation",
            title="MiniCPM Go 文字对话",
            start=datetime.fromtimestamp(start, timezone.utc).isoformat(),
            app="MiniCPM Go",
            include=dict(thinking=False, tools=False),
            entries=entries,
        )

    def chat_preview(self):
        return _read_chat(self._conversation())["instruction"]

    def share_chat(self, preview=None):
        body = self._conversation()
        if preview is not None and _read_chat(body)["instruction"] != preview:
            raise ValueError("对话已更新，请重新预览")
        return self._save("对话", ".dshgo.json", envelope(body))
