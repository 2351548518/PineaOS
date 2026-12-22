"""An invitation-only text workshop. The public feed stays on loopback."""

import argparse
from collections import deque
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
import webbrowser

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "app")]
import extensions as ext
from community_page import HTML, JS

PORT = 18789
PAGE = 8


class Problem(Exception):
    def __init__(self, status, reason):
        self.status = status
        super().__init__(reason)


def require(condition, reason="请求格式不正确", status=400):
    if not condition:
        raise Problem(status, reason)


def spec_of(body):
    require(
        set(body) == {"title", "summary", "prompt"} and all(type(t) == str for t in body.values())
    )
    try:
        spec = ext.descriptor(body["title"], body["prompt"], description=body["summary"])
    except ValueError:
        raise Problem(400, "检查标题、说明和正文长度及控制字符") from None
    for text in (spec["name"], spec["description"], spec["instruction"]):
        require(ext._redact(text) == text, "内容可能含凭据、私密路径或图片，请修改后再试")
    return {"title": spec["name"], "summary": spec["description"], "prompt": spec["instruction"]}


def package(row):
    name = f"pineacam-{row['id']}"
    meta = dict(name=row["title"], description=row["summary"], mode="prompt", roles=[])
    skill = ext._heading(name, row["summary"]) + row["prompt"]
    return ext.envelope(
        dict(
            v=1,
            kind="profile",
            name=row["title"],
            skills=[dict(name=name, files={"SKILL.md": skill}, pineacam=meta)],
        )
    )


class Community:
    def __init__(self, db_path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(db_path, timeout=2, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA trusted_schema=OFF;
            CREATE TABLE IF NOT EXISTS users(
                name TEXT PRIMARY KEY COLLATE NOCASE,salt BLOB NOT NULL,verifier BLOB NOT NULL,
                blocked INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS posts(
                id INTEGER PRIMARY KEY AUTOINCREMENT, author TEXT, created INTEGER,
                title TEXT, summary TEXT, prompt TEXT, hidden INTEGER NOT NULL DEFAULT 0);
        """)
        fields = {r["name"] for r in self.db.execute("PRAGMA table_info(users)")}
        for key in ("blocked", "revision"):
            if key not in fields:
                self.db.execute(f"ALTER TABLE users ADD COLUMN {key} INTEGER NOT NULL DEFAULT 0")
        if not any(r["name"] == "hidden" for r in self.db.execute("PRAGMA table_info(posts)")):
            self.db.execute("ALTER TABLE posts ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
        self.invite = secrets.token_urlsafe(15)
        self.on_rotate = None
        self.sessions = {}
        self.claims = deque()
        self.failures = deque()

    def close(self):
        with self.lock:
            self.db.close()

    def authenticate(self, data, register, now):
        expected = {"name", "password", "invite"} if register else {"name", "password"}
        require(set(data) == expected and all(type(s) == str for s in data.values()))
        name, password = data["name"], data["password"]
        require(
            re.fullmatch(r"[A-Za-z0-9_\-\u4e00-\u9fff]{2,24}", name),
            "昵称请用 2 至 24 个汉字、字母、数字、横线或下划线",
        )
        require(10 <= len(password) <= 128 and password.strip(), "密码需要 10 至 128 个字符")
        while self.failures and self.failures[0] < now - 60:
            self.failures.popleft()
        require(len(self.failures) < 8, "尝试过于频繁，请稍后再试", 429)
        self.failures.append(now)
        if register:
            require(
                hmac.compare_digest(data["invite"].encode(), self.invite.encode()),
                "邀请码无效",
                403,
            )
            require(self.invite not in name, "请勿用邀请码注册昵称")
        row = self.db.execute("SELECT * FROM users WHERE name=?", (name,)).fetchone()
        salt = secrets.token_bytes(16) if register or not row else row["salt"]
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
        if register:
            require(not row, "该昵称已被使用", 409)
            self.db.execute(
                "INSERT INTO users(name,salt,verifier) VALUES(?,?,?)", (name, salt, digest)
            )
            self.db.commit()
            self.invite = secrets.token_urlsafe(15)
            if self.on_rotate:
                self.on_rotate(self.invite)
        else:
            require(
                row and hmac.compare_digest(row["verifier"], digest) and not row["blocked"],
                "账号或密码不正确，或账号不可用",
                401,
            )
            name = row["name"]
        self.failures.pop()
        if len(self.sessions) >= 128:
            self.sessions.pop(next(iter(self.sessions)))
        token = secrets.token_urlsafe(32)
        self.sessions[token] = {
            "name": name,
            "until": now + 8 * 3600,
            "identity": (salt, 0 if register else row["revision"]),
        }
        return dict(name=name, token=token)

    def post(self, path, data, token):
        with self.lock, self.db:
            now = time.monotonic()
            self.sessions = {k: s for k, s in self.sessions.items() if s["until"] > now}
            if path in ("/api/register", "/api/login"):
                return self.authenticate(data, path == "/api/register", now)
            claiming = path == "/api/claim"
            if claiming:
                while self.claims and self.claims[0] < now - 60:
                    self.claims.popleft()
                require(len(self.claims) < 8, "尝试过于频繁，请稍后再试", 429)
                self.claims.append(now)
                code = data.get("code")
                require(
                    set(data) == {"code"} and type(code) == str and re.fullmatch("[0-9]{12}", code)
                )
                token = next(
                    (
                        k
                        for k, v in self.sessions.items()
                        if v.get("pair_until", 0) > now
                        and hmac.compare_digest(v.get("pair", ""), code)
                    ),
                    None,
                )
                require(token, "配对码已失效，请在电脑重新生成", 403)
            session = self.sessions.get(token)
            require(session, "登录已失效，请重新登录", 401)
            author = session["name"]
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT salt,revision FROM users WHERE name=? AND blocked=0", (author,)
            ).fetchone()
            if not row or tuple(row) != session["identity"]:
                del self.sessions[token]
                raise Problem(401, "账号状态已更新，请重新登录")
            if "parent" in session:
                require(session["parent"] in self.sessions, "请重新配对", 401)
            if claiming:
                require(len(self.sessions) < 128, "会话已满，请退出旧会话", 429)
                session.pop("pair", None)
                session.pop("pair_until", None)
                board_token = secrets.token_urlsafe(32)
                self.sessions[board_token] = dict(
                    parent=token,
                    name=author,
                    identity=session["identity"],
                    until=min(session["until"], now + 3600),
                )
                return dict(token=board_token, name=author)
            if path == "/api/pair":
                require("parent" not in session and data == {}, "请在电脑端配对", 403)
                session["pair"] = f"{secrets.randbelow(10**12):012d}"
                session["pair_until"] = now + 120
                return dict(code=session["pair"], seconds=120)
            if path == "/api/logout":
                del self.sessions[token]
                self.sessions = {k: v for k, v in self.sessions.items() if v.get("parent") != token}
                return {"ok": True}
            if path == "/api/preview":
                draft = spec_of(data)
                require(
                    not any(
                        self.invite in s
                        or any(
                            t in s or (v.get("pair") and v["pair"] in s)
                            for t, v in self.sessions.items()
                        )
                        for s in draft.values()
                    ),
                    "请勿发布邀请码或会话凭据",
                )
                nonce = secrets.token_urlsafe(18)
                session["preview"] = (nonce, now + 300, draft)
                return dict(nonce=nonce, author=author, **draft)
            if path == "/api/publish":
                require(
                    set(data) == {"nonce", "confirm"} and data["confirm"] is True,
                    "请先预览并明确确认公开发布",
                )
                preview = session.get("preview")
                require(
                    preview and data["nonce"] == preview[0] and now < preview[1],
                    "预览已更新或过期，请重新确认",
                    409,
                )
                row = preview[2]
                cur = self.db.execute(
                    "INSERT INTO posts(author,created,title,summary,prompt) VALUES(?,?,?,?,?)",
                    (author, int(time.time()), row["title"], row["summary"], row["prompt"]),
                )
                del session["preview"]
                return {"id": cur.lastrowid}
            if path == "/api/withdraw":
                require(
                    set(data) == {"id", "confirm"}
                    and data["confirm"] is True
                    and type(data["id"]) is int
                    and 0 < data["id"] < 2**63
                )
                count = self.db.execute(
                    "DELETE FROM posts WHERE id=? AND author=?", (data["id"], author)
                ).rowcount
                require(count == 1, "只能撤回自己发布的现有条目", 403)
                return {"ok": True}
            raise Problem(404, "接口不存在")

    def feed(self, before):
        with self.lock:
            rows = list(
                self.db.execute(
                    "SELECT id,author,created,title,summary,prompt FROM posts "
                    "WHERE hidden=0 AND id < ? ORDER BY id DESC LIMIT ?",
                    (before, PAGE + 1),
                )
            )
        return {
            "items": [dict(r) for r in rows[:PAGE]],
            "next": rows[PAGE - 1]["id"] if len(rows) > PAGE else 0,
        }

    def download(self, uid):
        with self.lock:
            row = self.db.execute("SELECT * FROM posts WHERE id=? AND hidden=0", (uid,)).fetchone()
        require(row, "条目已撤回", 404)
        return package(row)


class Handler(BaseHTTPRequestHandler):
    server_version = "MiniCPM-Go"
    sys_version = ""

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(6)

    def reply(self, content, status=200, mime="application/json", filename=None):
        raw = (content if type(content) is str else ext._dump(content)).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; connect-src 'self'; "
            "style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
        )
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        self.wfile.write(raw)

    def dispatch(self):
        endpoint = f"127.0.0.1:{self.server.server_port}"
        local = (
            self.headers.get_all("Host") == [endpoint]
            and self.headers.get_all("Origin") in (None, ["http://" + endpoint])
            and self.headers.get_all("Sec-Fetch-Site") in (None, ["same-origin"], ["none"])
        )
        if not local:
            # WinSock can reset an HTTP/1.0 connection with unread POST data.
            # Send the refusal first. Discard a small framed body without parsing.
            self.close_connection = True
            self.reply({"error": "仅允许本机同源访问"}, 403)
            lengths = self.headers.get_all("Content-Length", [])
            if (
                self.command == "POST"
                and "Transfer-Encoding" not in self.headers
                and len(lengths) == 1
                and re.fullmatch("[0-9]{1,5}", lengths[0])
                and int(lengths[0]) <= 32768
            ):
                try:
                    self.connection.settimeout(0.2)
                    self.rfile.read(int(lengths[0]))
                except OSError:
                    pass
            return
        app = self.server.community
        if self.command == "POST":
            require(
                self.headers.get_content_type() == "application/json"
                and len(self.headers.get_all("Authorization", [])) <= 1
                and "Transfer-Encoding" not in self.headers
                and len(self.headers.get_all("Content-Length", [])) == 1
            )
            size = int(self.headers["Content-Length"])
            require(0 < size <= 32768, "提交内容过大", 413)
            data = ext._object(self.rfile.read(size))
            key = self.headers.get("Authorization", "")
            return self.reply(
                app.post(self.path, data, key[7:] if key.startswith("Bearer ") else "")
            )
        if self.path == "/":
            return self.reply(HTML, mime="text/html")
        if self.path == "/app.js":
            return self.reply(JS, mime="text/javascript")
        if self.path == "/api/health":
            return self.reply({"service": "pineacam-community", "version": 1})
        match = re.fullmatch(r"/api/feed(?:\?before=([1-9]\d{0,17}))?", self.path)
        if match:
            return self.reply(app.feed(int(match[1]) if match[1] else 2**63 - 1))
        match = re.fullmatch(r"/api/file/([1-9]\d{0,17})", self.path)
        if match:
            return self.reply(
                app.download(int(match[1])), filename=f"pineacam-{match[1]}.dshgo.json"
            )
        raise Problem(404, "接口不存在")

    def do_GET(self):
        try:
            self.dispatch()
        except Problem as exc:
            self.reply({"error": str(exc)}, exc.status)
        except (ValueError, TypeError, OverflowError):
            self.reply({"error": "数据格式无效"}, 400)
        except sqlite3.Error:
            self.reply({"error": "社区暂时不可用"}, 503)

    do_POST = do_GET


class LocalServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        self.slots = threading.BoundedSemaphore(16)
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, client_address):
        if not self.slots.acquire(False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def server(path, port=PORT):
    svc = LocalServer(("127.0.0.1", port), Handler)
    try:
        svc.community = Community(path)
    except BaseException:
        svc.server_close()
        raise
    return svc


POST_ADMIN = ("hide-post", "unhide-post", "delete-post")
ADMIN = ("users", "posts", "reset", "logout", "ban", "unban", "delete-user") + POST_ADMIN


def administer(app, action, subject):
    """Filesystem-owner maintenance. Deliberately unreachable over HTTP."""
    from getpass import getpass

    db = app.db
    if action in ("users", "posts"):
        sql = (
            "SELECT name,blocked FROM users ORDER BY name"
            if action == "users"
            else "SELECT id,author,title,hidden FROM posts ORDER BY id DESC"
        )
        for row in db.execute(sql):
            print(ext._dump(dict(row)))
        return
    if action in POST_ADMIN:
        require(re.fullmatch(r"[1-9][0-9]{0,17}", subject), "请指定模板编号")
        row = db.execute("SELECT id,title,author FROM posts WHERE id=?", (int(subject),)).fetchone()
    else:
        row = db.execute(
            "SELECT name,blocked,salt,revision FROM users WHERE name=?", (subject,)
        ).fetchone()
    require(row is not None, "未找到该账号或作品")
    if action == "delete-user":
        print("这将永久删除该账号及其全部公开作品。")
    elif action in POST_ADMIN:
        label = {"hide-post": "下架", "unhide-post": "恢复公开", "delete-post": "永久删除"}[action]
        print("将" + label + "模板", row["title"], "作者", row["author"])
    require(input(f"执行 {action}，再次输入 {subject} 确认，回车取消 > ") == subject, "已取消")
    if action == "reset":
        require(sys.stdin.isatty(), "请在交互终端中重设密码")
        secret = getpass("输入新密码 > ")
        require(
            10 <= len(secret) <= 128 and secret.strip() and getpass("再次输入 > ") == secret,
            "密码长度需为 10 至 128 个字符，且两次输入相同",
        )
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, 600_000)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if action == "delete-post":
            require(
                db.execute("DELETE FROM posts WHERE id=?", (row["id"],)).rowcount == 1,
                "作品已被移除",
            )
        elif action in ("hide-post", "unhide-post"):
            require(
                db.execute(
                    "UPDATE posts SET hidden=? WHERE id=?", (int(action == "hide-post"), row["id"])
                ).rowcount
                == 1,
                "作品已被移除",
            )
        else:
            key = row["name"]
            changed = db.execute(
                "UPDATE users SET revision=revision+1 WHERE name=? AND salt=? AND revision=?",
                (key, row["salt"], row["revision"]),
            ).rowcount
            require(changed == 1, "账号已变更，请重新检查")
            if action == "reset":
                db.execute("UPDATE users SET salt=?,verifier=? WHERE name=?", (salt, digest, key))
            elif action in ("ban", "unban"):
                db.execute("UPDATE users SET blocked=? WHERE name=?", (int(action == "ban"), key))
            elif action == "delete-user":
                db.execute("DELETE FROM posts WHERE author=?", (key,))
                db.execute("DELETE FROM users WHERE name=?", (key,))
            else:
                require(action == "logout", "不支持的管理操作")
    print("管理操作完成")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--no-browser", action="store_true")
    cli.add_argument("--admin", choices=ADMIN, help="local database administration only")
    cli.add_argument("subject", nargs="?", default="", help="account name or numeric post ID")
    args = cli.parse_args()
    if os.name == "posix":
        os.umask(0o077)
    folder = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local/share") / "MiniCPM_Go"
    db_path = folder / "community.sqlite3"
    if args.admin:
        if not db_path.is_file():
            cli.error("尚未创建本机社区")
        admin = Community(db_path)
        try:
            administer(admin, args.admin, args.subject)
        except Problem as exc:
            cli.error(str(exc))
        finally:
            admin.close()
        return
    if args.subject:
        cli.error("请用 --admin 选择管理操作")
    folder.mkdir(parents=True, exist_ok=True)
    try:
        srv = server(db_path)
    except OSError:
        cli.error(f"无法监听 127.0.0.1:{PORT}。请检查是否已有本机社区或 SSH 转发在运行。")
    except sqlite3.Error:
        cli.error("无法访问社区数据库。请检查文件权限和可用空间。")
    try:
        url = f"http://127.0.0.1:{PORT}/"
        srv.community.on_rotate = lambda s: print("下一位成员的一次性邀请码", s, flush=True)
        print(
            "MiniCPM Go 文字社区",
            url,
            "\n一次性注册邀请码",
            srv.community.invite,
            "\n仅发给信任的成员。请保留窗口，按 Ctrl+C 停止。",
            flush=True,
        )
        try:
            if not args.no_browser:
                webbrowser.open(url)
            srv.serve_forever()
        except KeyboardInterrupt:
            pass
    finally:
        srv.server_close()
        srv.community.close()


if __name__ == "__main__":
    main()
