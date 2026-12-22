"""Board client for an explicitly established PC SSH reverse tunnel."""

PAGE = "自托管社区"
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


class CommunityUI:
    account = None

    def paired(self):
        import time

        if self.account and self.account[2] <= time.monotonic():
            self.account = None
        return self.account

    def _signed_post(self, who, path, data):
        try:
            return post(path, data, who[1])
        except AccountExpired:
            if self.account == who:
                self.account = None
            raise

    def _call_in_progress(self):
        live = getattr(self, "live", None)
        return bool(getattr(self, "background_seconds", 0) or live and live.active)

    def claim(self, code):
        import re, time, extensions as ext

        if self._call_in_progress():
            raise ValueError("请先结束通话，再输入配对码")
        if not re.fullmatch("[0-9]{12}", code):
            raise ValueError("输入 12 位数字配对码")

        def work():
            result = post("claim", {"code": code})
            token = result.get("token", "")
            if not re.fullmatch("[A-Za-z0-9_-]{40,64}", token):
                raise ValueError("配对响应无效")
            self.account = (ext._text(result["name"], 24, True), token, time.monotonic() + 3600)
            return "配对完成 · " + self.account[0]

        self.run_async(work)

    def writer(self, action):
        import extensions as ext

        d = self.item or {}
        if self.sync:
            raise ValueError("请等待上次操作完成")
        who = self.paired()
        if action == "account":
            self.goto("社区账号", {})
        elif action == "pair":
            if self._call_in_progress():
                raise ValueError("请先结束通话，再输入配对码")
            self.lab_prompt("paircode", "电脑社区登录后点「配对松果 CAM」", private=True)
            self.language = "123"
        elif not who:
            raise ValueError("请先在社区账号中配对")
        elif action == "logout":
            self.account = None

            def sign_out():
                try:
                    post("logout", {}, who[1])
                except AccountExpired:
                    pass
                except ValueError:
                    return "本机已退出，电脑端未确认，请在电脑退出登录"
                return "已解除配对"

            self.run_async(sign_out)
        elif action == "select":
            lib = self.library()
            rows = [r for r in lib.catalog() if not r["builtin"] and r["mode"] == "prompt"]
            if not rows:
                raise ValueError("请先在插件市场新建文字插件")
            self.goto("选择发布", dict(rows=rows, sid=lib.sid))
        elif action.startswith("choose-") and self.page == "选择发布":
            row = d["rows"][int(action[7:])]
            draft = dict(title=row["name"], summary=row["description"], prompt=row["instruction"])
            if any(ext._redact(v) != v for v in draft.values()):
                raise ValueError("疑似私人信息，不能发布")
            body = (
                "能访问此社区的人均可见，包括未登录访客。\n发布者  "
                + who[0]
                + "\n"
                + "\n\n".join(draft.values())
            )
            self.goto(
                "详情",
                dict(
                    title="核对公开内容",
                    button="确认公开到本社区",
                    action="community:publish",
                    body=body,
                    draft=draft,
                    author=who[0],
                    sid=d["sid"],
                    alt="取消",
                    alt_action="community:account",
                ),
            )
        elif action == "publish" and self.page == "详情":
            if who[0] != d.get("author") or self.library().sid != d.get("sid"):
                raise ValueError("请重新检查内容")

            def submit():
                draft = d["draft"]
                out = self._signed_post(who, "preview", draft)
                if out.get("author") != who[0] or any(out.get(k) != v for k, v in draft.items()):
                    raise ValueError("内容变化，未发布")
                item = self._signed_post(who, "publish", dict(nonce=out["nonce"], confirm=True))
                return "发布成功 · #" + str(int(item["id"]))

            self.goto(PAGE, {"history": [0]})
            self.run_async(submit)
        elif action == "remove" and self.page == "详情" and who[0] == d.get("author"):
            self.goto(PAGE, {"history": [0]})
            self.run_async(
                lambda: (
                    self._signed_post(who, "withdraw", dict(id=d["post_id"], confirm=True)),
                    "已撤回",
                )[1]
            )
        return True

    def community_handle(self, key):
        data = self.item or {}
        if key == "back":
            if self.page == "社区账号":
                key = "community:home"
            elif (
                self.page == "选择发布"
                or self.page == "详情"
                and data.get("alt_action") == "community:account"
            ):
                key = "community:account"
            if self.page == PAGE:
                self.lab_action("more")
                return True
            if self.page == "详情" and data.get("alt_action") == "community:return":
                key = "community:return"
        if not isinstance(key, str) or not key.startswith("community:"):
            return False
        action = key.split(":", 1)[1]
        if action in (
            "account",
            "pair",
            "logout",
            "select",
            "publish",
            "remove",
        ) or action.startswith("choose-"):
            return self.writer(action)
        if action == "home":
            self.goto(PAGE, {"history": [0]})
        elif action in ("install", "return"):
            if self.page != "详情" or data.get("alt_action") != "community:return":
                return True
            if action == "install":
                lib = self.library()
                if lib.sid != data["sid"]:
                    raise ValueError("当前会话已更改，请重新预览")
                lib._import(data["community_card"])
                self.banner = "已导入，默认停用。可在插件市场启用"
            self.page, self.item, self.pos = data["return_to"]
        elif self.page == PAGE:
            if self.sync:
                return True
            if action in ("refresh", "older", "newer"):
                history = data["history"]
                if action == "refresh":
                    history = [0]
                elif action == "older" and data.get("next"):
                    history = history + [data["next"]]
                elif action == "newer" and len(history) > 1:
                    history = history[:-1]
                else:
                    return True

                def load():
                    items, cursor = fetch(history[-1])
                    half = int(action == "newer" and len(items) > 4)
                    data.update(rows=items, history=history, next=cursor, half=half)
                    return "已同步本页文字插件"

                self.run_async(load)
            elif action == "prev":
                data["half"] = 0
            elif action == "next":
                data["half"] = 1
            elif action.startswith("read-"):
                row = data["rows"][int(action[5:])]
                if self.paired() and self.account[0] == row.get("source") and row.get("post_id"):
                    self.goto(
                        "详情",
                        dict(
                            title=row["name"],
                            button="确认撤回我的发布",
                            action="community:remove",
                            alt="返回",
                            alt_action="community:return",
                            post_id=row["post_id"],
                            author=row["source"],
                            body=row["description"] + "\n\n" + row["instruction"],
                            return_to=(PAGE, data, self.pos),
                        ),
                    )
                    return True
                self.goto(
                    "详情",
                    dict(
                        title=row["name"],
                        button="导入并保持停用",
                        body="作者  "
                        + row["source"]
                        + "\n"
                        + row["description"]
                        + "\n\n"
                        + row["instruction"],
                        action="community:install",
                        alt_action="community:return",
                        community_card=row,
                        sid=self.library().sid,
                        return_to=(PAGE, data, self.pos),
                    ),
                )
        return True

    def community_content(self):
        if self.page not in (PAGE, "社区账号", "选择发布"):
            return False
        from chat_ui import MINT, MUTE, TEXT, TINT, CARD

        if self.page == "选择发布":
            self.lab_rows(
                [
                    (r["name"], r["description"], "community:choose-" + str(i))
                    for i, r in enumerate(self.item["rows"])
                ]
            )
            return True
        if self.page == "社区账号":
            if self.paired():
                self.text(25, 121, "已登录 · " + self.account[0], 25, TEXT, 580)
                self.text(25, 192, "仅发布自己选择的文字插件，先核对全文。", 20, MUTE)
                self.text(25, 236, "在社区列表中打开自己的帖子可撤回。", 20, MUTE)
                self.button((17, 365, 287, 461), "解除配对", "community:logout", CARD, 20)
                self.button((301, 365, 623, 461), "选择插件发布", "community:select", MINT, 20)
            else:
                for i, line in enumerate(
                    (
                        "1. 在电脑的自托管社区注册或登录。",
                        "2. 打开板端社区隧道，点「配对松果 CAM」。",
                        "3. 输入 12 位一次性配对码，2 分钟内有效。",
                        "账号只在本次应用中使用，最长 1 小时。",
                    )
                ):
                    self.text(23, 120 + 53 * i, line, 19, TEXT, 590)
                if self._call_in_progress():
                    self.text(25, 410, "请先结束通话，再输入配对码。", 20, MUTE)
                else:
                    self.button((18, 365, 622, 461), "输入配对码", "community:pair", MINT, 21)
            return True
        if not self._call_in_progress():
            self.button((192, 9, 380, 58), "账号与发布", "community:account", TINT, 19)
        data = self.item
        rows = data.get("rows", [])
        offset = 4 * data.get("half", 0)
        if "rows" not in data:
            self.text(28, 137, "连接电脑上的文字社区", 25, TEXT)
            self.text(28, 194, "1. 电脑上启动「打开自托管社区」", 20, MUTE)
            self.text(28, 239, "2. 在「远程主机」中点击「板端社区」并登录", 20, MUTE)
            self.text(28, 284, "3. 点下方刷新，只读取公开的文字插件", 20, MUTE)
            if self._call_in_progress():
                self.text(28, 340, "通话结束后，可在顶部进入「账号与发布」。", 18, MUTE)
        elif not rows:
            self.text(32, 190, "本页没有公开的文字插件", 22, MUTE)
        for i, row in enumerate(rows[offset : offset + 4]):
            y = 74 + i * 80
            self.box((18, y, 622, y + 72), "community:read-" + str(offset + i), CARD, 15)
            self.text(34, y + 22, row["name"], 21, TEXT, 572)
            self.text(34, y + 51, row["source"] + "  ·  " + row["description"], 17, MUTE, 572)
        if not self.sync:
            if offset or len(data["history"]) > 1:
                self.button(
                    (17, 401, 191, 467),
                    "上一页",
                    "community:prev" if offset else "community:newer",
                    CARD,
                )
            if len(rows) > offset + 4 or data.get("next"):
                self.button(
                    (449, 401, 623, 467),
                    "下一页",
                    "community:next" if len(rows) > offset + 4 else "community:older",
                    CARD,
                )
        self.button(
            (202, 401, 438, 467),
            "连接中…" if self.sync else "刷新列表",
            "noop" if self.sync else "community:refresh",
            TINT if self.sync else MINT,
        )
        return True
