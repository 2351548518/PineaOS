"""PC-only smoke test. Temporary loopback community and a fresh, offline Chromium profile.

Requires Chrome or Edge and websocket-client. No drivers or downloads.
Run python -I -B tests/community_browser.py --picture to regenerate the example PNG.
"""

from contextlib import contextmanager
from datetime import datetime
from http.client import HTTPConnection
import argparse
import base64
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import websocket

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import community

POSTS = [
    (
        "文字编辑",
        "会议简报",
        "整理决定、负责人和时间节点",
        "保留明确决定，注明每项工作的负责人和截止时间。",
    ),
    ("松果实验室", "读数核对", "对照单位和小数位", "逐项列出单位不一致的数据，保留原值。"),
    (
        "开发小组",
        "故障交接单",
        "记录异常现象和下一步",
        "从记录里提取故障现象、已排除的原因和待查项目。",
    ),
    ("文字编辑", "双语标签", "保留单位、型号和品牌", "按中英文两列排版，不改变数字。"),
    (
        "开发小组",
        "发布检查",
        "将升级步骤整理成验收清单",
        "只根据给出的升级记录列出验收项和回退条件。",
    ),
    ("松果实验室", "测点对照", "比较不同位置的传感器读数", "按位置列出测量结果，标注缺失项。"),
    (
        "开发小组",
        "实验计划审阅",
        "检查采样间隔、重复次数和对照组",
        "检查实验步骤是否可复现，明确哪些变量需要控制。",
    ),
    (
        "文字编辑",
        "一分钟演示稿",
        "把项目说明整理成适合现场讲解的短稿",
        "保留项目亮点、操作步骤和演示注意事项。",
    ),
    (
        "松果实验室",
        "温度校准记录",
        "按测点整理温度读数，标注偏差和待复测项。",
        "将给出的数据按测点分组，列出参考温度、实测温度和偏差。\n统一用摄氏度，保留原始精度。缺失的读数标为待复测。",
    ),
]


def seed(app):
    tokens = {}
    for i, (author, title, summary, prompt) in enumerate(POSTS):
        if author not in tokens:
            tokens[author] = app.post(
                "/api/register",
                dict(name=author, invite=app.invite, password=secrets.token_urlsafe(20)),
                "",
            )["token"]
        token = tokens[author]
        draft = app.post("/api/preview", dict(title=title, summary=summary, prompt=prompt), token)
        post = app.post("/api/publish", dict(nonce=draft["nonce"], confirm=True), token)
        with app.db:
            app.db.execute(
                "UPDATE posts SET created=? WHERE id=?",
                (int(datetime(2026, 6, 18, 8 + i, 15).timestamp()), post["id"]),
            )
    for token in tokens.values():
        app.post("/api/logout", {}, token)


def chromium():
    for app in ("chromium", "google-chrome", "chrome", "msedge"):
        exe = shutil.which(app)
        if exe:
            return exe
    for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        if key not in os.environ:
            continue
        for name in (
            "Google/Chrome/Application/chrome.exe",
            "Microsoft/Edge/Application/msedge.exe",
        ):
            exe = Path(os.environ[key]) / name
            if exe.is_file():
                return str(exe)
    raise RuntimeError("Chrome or Edge required")


class Tab:
    def __init__(self, ws):
        self.ws = ws
        self.serial = 0
        self.errors = 0
        self.dialogs = []

    def send(self, method, **params):
        self.serial += 1
        self.ws.send(json.dumps(dict(id=self.serial, method=method, params=params)))
        return self.serial

    def rpc(self, method, **params):
        tag = self.send(method, **params)
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("method") == "Runtime.exceptionThrown":
                self.errors += 1
            if msg.get("method") == "Page.javascriptDialogOpening":
                if not self.dialogs:
                    raise AssertionError("unexpected native dialog")
                self.send("Page.handleJavaScriptDialog", accept=self.dialogs.pop(0))
            if msg.get("id") == tag:
                if "error" in msg:
                    raise RuntimeError("Chromium failed " + method)
                return msg["result"]

    def js(self, expr):
        out = self.rpc("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        if out.get("exceptionDetails"):
            raise AssertionError("unexpected JavaScript error")
        return out["result"].get("value")

    def wait(self, check):
        end = time.monotonic() + 8
        while time.monotonic() < end:
            if self.js(check):
                return
            time.sleep(0.035)
        raise TimeoutError("page condition not reached: " + check)

    def viewport(self, width, height):
        self.rpc(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )
        self.js("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))")
        assert self.js("document.documentElement.scrollWidth<=innerWidth"), "horizontal overflow"

    def fill(self, **values):
        self.js(
            "Object.entries("
            + json.dumps(values)
            + ").forEach(([k,v])=>document.getElementById(k).value=v)"
        )

    def click(self, selector):
        assert self.js(
            '''(()=>{const el=document.querySelector('''
            + json.dumps(selector)
            + ''');
            if(!el||el.disabled||!el.getClientRects().length)return false;
            el.click();return true})()'''
        ), selector


@contextmanager
def browser(profile):
    args = [
        chromium(),
        "--headless=new",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-proxy-server",
        "--user-data-dir=" + str(profile),
        "--remote-debugging-port=0",
        "--remote-debugging-address=127.0.0.1",
        "--disable-extensions",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-default-apps",
        "--disable-component-update",
        "--disable-domain-reliability",
        "--disable-gpu",
        "--disable-search-engine-choice-screen",
        "--disable-features=OptimizationHints,MediaRouter,AutofillServerCommunication",
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
        "--lang=zh-CN",
        "about:blank",
    ]
    proc = subprocess.Popen(
        args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    ws = None
    try:
        f = profile / "DevToolsActivePort"
        end = time.monotonic() + 12
        while not f.is_file() and time.monotonic() < end and proc.poll() is None:
            time.sleep(0.07)
        if not f.is_file():
            raise RuntimeError("temporary Chrome profile could not start")
        port = int(f.read_text().splitlines()[0])
        con = HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            con.request("GET", "/json/list")
            pages = json.loads(con.getresponse().read())
        finally:
            con.close()
        url = next(p["webSocketDebuggerUrl"] for p in pages if p["type"] == "page")
        assert url.startswith(f"ws://127.0.0.1:{port}/")
        ws = websocket.create_connection(
            url, timeout=8, suppress_origin=True, http_no_proxy=["127.0.0.1"]
        )
        tab = Tab(ws)
        tab.rpc("Page.enable")
        tab.rpc("Runtime.enable")
        tab.rpc("Network.enable")
        tab.rpc("Network.setBlockedURLs", urls=["https://*", "ws://*", "wss://*", "ftp://*"])
        yield tab
    finally:
        if ws:
            try:
                tab.send("Browser.close")
            except (OSError, websocket.WebSocketException):
                pass
            ws.close()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5)


def pairing(tab, app):
    """Only booleans leave this page. No code or device token in test diagnostics."""
    ready = r"""!document.querySelector('#pair').disabled &&
        /^一次性配对码 \d{4} \d{4} \d{4}\s/.test(document.querySelector('#pairCode').textContent)"""
    claim = r"""(async (expire)=> {
        const label=document.querySelector('#pairCode').textContent;
        const code=label.match(/(\d{4} \d{4} \d{4})/)[1].replaceAll(' ','');
        const post=(path,data,auth='')=>fetch('/api/'+path,{method:'POST',redirect:'error',
            credentials:'omit',headers:{'Content-Type':'application/json',
                ...(auth?{Authorization:'Bearer '+auth}:{})},body:JSON.stringify(data)});
        const response=await post('claim',{code});
        if(expire)return response.status===403;
        if(response.status!==200)return false;
        const device=await response.json();
        if(!device.token || device.name!==document.querySelector('#me').textContent)return false;
        const replay=await post('claim',{code});
        const nested=await post('pair',{},device.token);
        const preview=await post('preview',{title:'合成草稿',summary:'临时数据',prompt:'整理成列表。'},device.token);
        return replay.status===403 && nested.status===403 && preview.status===200;
    })"""
    tab.click("#pair")
    tab.wait(ready)
    # Move only the synthetic server's deadline, without waiting for 120 seconds.
    with app.lock:
        assert len(app.sessions) == 1
        parent = next(iter(app.sessions.values()))
        assert 0 < parent["pair_until"] - time.monotonic() <= 120
        parent["pair_until"] = 0
    assert tab.js(claim + "(true)"), "expired code accepted"
    tab.click("#pair")
    tab.wait(ready)
    tab.viewport(360, 780)
    assert tab.js(claim + "(false)"), "pairing or single-use validation failed"
    assert tab.js("!document.cookie && !localStorage.length && !sessionStorage.length")
    with app.lock:
        assert len(app.sessions) == 2 and "pair" not in parent
        child = next(s for s in app.sessions.values() if "parent" in s)
        assert 0 < child["until"] - time.monotonic() <= 3600 and child["until"] <= parent["until"]


def exercise(tab, srv, picture):
    app = srv.community
    tab.rpc("Emulation.setLocaleOverride", locale="zh-CN")
    tab.rpc("Page.navigate", url=f"http://127.0.0.1:{srv.server_port}/")
    tab.wait("document.querySelectorAll('#feed article').length===8")
    tab.viewport(390, 844)
    tab.click("#older")
    tab.wait("document.querySelectorAll('#feed article').length===1")
    tab.click("#newer")
    tab.wait("document.querySelectorAll('#feed article').length===8")
    tab.viewport(1280, 960)
    name = "演示工坊"
    password = secrets.token_urlsafe(24)
    invite = app.invite
    tab.fill(name=name, password=password, invite=invite)
    tab.click("#register")
    tab.wait(
        "!document.querySelector('#writer').hidden && !document.querySelector('#register').disabled"
    )
    assert tab.js("document.querySelector('#me').textContent") == name
    assert app.invite != invite
    tab.fill(title="临时回归条目", summary="一次性测试", prompt="保留给定的 <标记> 与单位。")
    tab.click("#review")
    tab.wait("document.querySelector('#check').open")
    assert tab.js("document.querySelector('#publish').disabled")
    tab.click("#cancel")
    assert app.feed(10**12)["items"][0]["title"] == POSTS[-1][1]
    tab.click("#review")
    tab.wait("document.querySelector('#check').open")
    tab.click("#agree")
    tab.click("#publish")
    tab.wait("!!document.querySelector('#feed article:first-child button.danger')")
    assert tab.js("document.querySelectorAll('button.danger').length") == 1
    tab.click("#feed summary")
    assert (
        tab.js("document.querySelector('#feed article pre').textContent")
        == "保留给定的 <标记> 与单位。"
    )
    pack = tab.js("fetch(document.querySelector('#feed a').href).then(r=>r.text())")
    assert community.ext.preview_text(pack, "item.dshgo.json")[0]["name"] == "临时回归条目"
    tab.dialogs = [False, True]
    tab.click("button.danger")
    tab.wait("document.querySelector('button.danger')?.disabled===false")
    tab.click("button.danger")
    tab.wait("!document.querySelector('button.danger')")
    assert not tab.dialogs
    tab.click("#logout")
    tab.wait(
        "!document.querySelector('#entry').hidden && !document.querySelector('#logout').disabled"
    )
    tab.fill(name=name, password=password)
    tab.click("#login")
    tab.wait(
        "!document.querySelector('#writer').hidden && !document.querySelector('#login').disabled"
    )
    tab.viewport(360, 780)
    tab.fill(
        title="温室巡检清单",
        summary="把巡检记录整理为可复查的行动项",
        prompt="按区域整理传感器记录。逐项列出异常读数、可能原因和下一步检查方法。\n\n缺少信息时注明待确认，不推测测量结果。",
    )
    tab.click("#feed summary")
    tab.viewport(1280, 960)
    tab.js("window.scrollTo(0,0)")
    tab.wait("document.fonts.status==='loaded'")
    assert not tab.errors
    visible = tab.js(
        "document.body.innerText+'\\n'+Array.from(document.querySelectorAll('input,textarea')).map(e=>e.value).join('\\n')"
    )
    assert not any(x in visible for x in [password, invite, app.invite, *app.sessions])
    assert tab.js("!document.cookie && !localStorage.length && !sessionStorage.length")
    if picture:
        assert tab.js("!document.querySelector('#pairCode').textContent")
        png = base64.b64decode(tab.rpc("Page.captureScreenshot", format="png")["data"])
        target = ROOT / "docs" / "v06-community-pc.png"
        assert not target.is_symlink()
        target.write_bytes(png)
    # Deliberately start pairing only after any optional screenshot.
    pairing(tab, app)
    tab.click("#logout")
    tab.wait(
        "!document.querySelector('#entry').hidden && !document.querySelector('#logout').disabled"
    )
    assert tab.js("!document.querySelector('#pairCode').textContent")
    assert not tab.errors
    assert not app.sessions


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--picture", action="store_true", help="write docs/v06-community-pc.png")
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit("run without -O")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        srv = community.server(folder / "tmp.db", 0)
        seed(srv.community)
        thread = threading.Thread(target=srv.serve_forever, args=(0.03,), daemon=True)
        thread.start()
        try:
            with browser(folder / "browser") as tab:
                exercise(tab, srv, args.picture)
        finally:
            srv.shutdown()
            thread.join(3)
            srv.server_close()
            srv.community.close()
    print(
        "PASS local browser registration, paging, publishing, download, withdrawal, login, mobile, desktop, pairing, expiry, replay denial and logout"
    )


if __name__ == "__main__":
    main()
