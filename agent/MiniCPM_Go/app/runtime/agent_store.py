"""Explicit UI-only local edits. Worker tools read a separate, published snapshot."""

from pinea_models import REMOTE
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
import secrets
import time
import unicodedata
from contextlib import closing

_SECRET = re.compile(
    r"密钥|私钥|密码|口令|验证码|令牌|api[ _-]?key|password|passwd|bearer|secret|token|private.key|(?<![a-zA-Z])(?:sk|pk|ghp)[-_][\w-]+|AKIA[0-9A-Z]{16}|[a-z0-9_+/=-]{32,}",
    re.I,
)
# Manuals often say “never print passwords or tokens” and include long paths.
# Block credential-shaped literals and assignments without rejecting that advice.
_LITERAL = re.compile(
    r"(?:密钥|私钥|密码|口令|验证码|令牌|api[ _-]?key|password|passwd|secret|token|private.key)"
    r"(?:[\"' ]*(?:[:=]|是|为)\s*\S|\s+(?=[a-z0-9_+-]*[\d_+])[a-z0-9_+-]{5,}|\d{4,})"
    r"|bearer\s+\S+|-----BEGIN [^-\n]*PRIVATE KEY|(?<![a-zA-Z])(?:sk|pk|ghp)[-_][\w-]+"
    r"|AKIA[0-9A-Z]{16}|[a-z0-9_+=]{32,}",
    re.I,
)


def paths(data, sid, kind):
    if (
        kind not in ("memory", "skills")
        or not re.fullmatch(r"[1-9][0-9]{0,17}", str(sid))
        or data.is_symlink()
    ):
        raise ValueError("会话无效")
    private = Path("/var/lib/minicpm-go-ui") if data == Path("/var/lib/minicpm-go") else data
    return private / f"{kind}-{sid}.sqlite", data / f"{kind}-shared-{sid}.json"


def check(value, limit, *, manual=False):
    detector = _LITERAL if manual else _SECRET
    if (
        not value
        or len(value) > limit
        or detector.search(unicodedata.normalize("NFKC", value))
        or any(c not in ("\n", "\t") and unicodedata.category(c)[0] == "C" for c in value)
    ):
        raise ValueError("内容为空、过长或可能包含密钥，未保存")
    return value


def _safe(path, mode):
    if path.is_symlink():
        raise ValueError("拒绝链接")
    st = path.stat()
    if (
        not stat.S_ISREG(st.st_mode)
        or st.st_nlink != 1
        or (
            os.name == "posix"
            and (
                st.st_mode & 0o777 & ~mode
                or st.st_uid != (0 if path.parent == Path("/var/lib/minicpm-go") else os.getuid())
            )
        )
    ):
        raise ValueError("上下文权限异常")


def public(data, sid, kind):
    _, path = paths(data, sid, kind)
    try:
        _safe(path, 0o640)
        # At most ten 64 KiB skills plus JSON escaping and metadata.
        if path.stat().st_size > (1572864 if kind == "skills" else 262144):
            raise ValueError("上下文过长")
        obj = json.loads(path.read_text("utf8"))
        if (
            not isinstance(obj, dict)
            or type(obj.get("enabled")) is not bool
            or not isinstance(obj.get("items"), dict)
        ):
            raise ValueError("共享文件异常")
        return obj
    except FileNotFoundError:
        return {"enabled": True, "items": {}}


def _publish(path, obj):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".context-")
    try:
        with os.fdopen(fd, "w", encoding="utf8") as f:
            json.dump(obj, f, ensure_ascii=False)
            if os.name == "posix":
                os.fchown(f.fileno(), -1, path.parent.stat().st_gid)
                os.fchmod(f.fileno(), 0o640)
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def manage(data, sid, kind, table, command, snapshot):
    """The UI owns the private SQLite DB. Only approved rows cross the UID boundary."""
    private, shared = paths(data, sid, kind)
    if not private.exists():
        os.close(os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    _safe(private, 0o600)
    with closing(sqlite3.connect(private, timeout=0.4)) as db, db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS options(id INTEGER PRIMARY KEY,enabled INTEGER)")
        db.execute(table)
        row = db.execute("SELECT enabled FROM options WHERE id=1").fetchone()
        enabled = row is None or bool(row[0])
        reply = command(db, enabled)
        if db.total_changes:
            row = db.execute("SELECT enabled FROM options WHERE id=1").fetchone()
            enabled = row is None or bool(row[0])
            items = snapshot(db) if enabled else {}
            if kind == "skills":
                # Revoke not-yet-started manual calls on any policy/version change.
                for item in data.glob(f".guide-{sid}-*.json"):
                    item.unlink(missing_ok=True)
            # Invalidate access before committing revocations, including on write failure.
            shared.unlink(missing_ok=True)
            db.commit()
            _publish(shared, dict(enabled=enabled, items=items))
        return reply


def toggle(db, enabled):
    db.execute("INSERT OR REPLACE INTO options VALUES(1,?)", (int(enabled),))


def queue_guide(data, sid, selected, service):
    """Pass a one-time guide to the worker without putting it into jobs/events."""
    paths(data, sid, "skills")
    token = secrets.token_hex(16)
    path = data / f".guide-{sid}-{token}.json"
    text = ("/" + selected["name"] + " " + selected["arguments"]).strip()
    if len(selected["text"].encode()) > 73728:
        raise ValueError("展开后技能过长")
    for stale in data.glob(f".guide-{sid}-*.json"):
        try:
            if stale.lstat().st_mtime < time.time() - 180:
                stale.unlink(missing_ok=True)
        except FileNotFoundError:
            pass
    _publish(path, dict(command=text, guide=selected["text"], expires=time.time() + 180))
    try:
        return service(
            "tasks",
            op="add",
            kind="chat",
            model=REMOTE["reason"],
            text=text + "\n#skill:" + token,
            _sid=str(sid),
        )
    except Exception:
        path.unlink(missing_ok=True)
        raise


def take_guide(data, sid, text):
    paths(data, sid, "skills")
    match = re.fullmatch(r"(/[^\n]+)\n#skill:([0-9a-f]{32})", text)
    if not match:
        raise ValueError("无效技能请求")
    path = data / f".guide-{sid}-{match[2]}.json"
    _safe(path, 0o640)
    if path.stat().st_size > 160000:
        raise ValueError("技能请求过长")
    data = json.loads(path.read_text("utf8"))
    # Exactly one service consumer can remove this receipt.
    path.unlink()
    if data["command"] != match[1] or data["expires"] < time.time():
        raise ValueError("技能请求已失效")
    return {"user": match[1], "guide": data["guide"]}
