"""UI protocol and bounded background work for foreground system utilities."""

import threading, time
from pathlib import Path
from pinea_hal import camera as capture


def safe(v, n=140):
    return ''.join(ch if ch.isprintable() else ' ' for ch in str(v)[:n]).strip()


class Tool(capture.CameraOwner):
    def __init__(self):
        self.task = None
        self.choice = []
        self.destination = None
        self.closed = threading.Event()
        self.camera = None
        self.frame = None
        self.scanning = False
        self.next = 0
        self.key = None

    def show(self, title, sub, *rows, kind="page"):
        self.choice = [r[2] for r in rows]
        return "sheet", "\n".join(
            ["\t".join((kind, safe(title), safe(sub)))]
            + [safe(a) + "\t" + safe(b) for a, b, _ in rows]
        )

    def message(self, title, sub):
        return self.show(title, sub, ("返回首页", "", self.home))

    def confirm(self, title, sub, lines, fn):
        self.destination = fn
        return self.show(title, sub, *[(r, "", None) for r in lines], kind="confirm")

    def pages(self, title, sub, rows):
        return self.show(title, sub, *(rows or [("暂无记录", "返回首页", self.home)]))

    def input(self, title, fn):
        self.key = fn
        return self.show(title, "", kind="keyboard")

    def work(self, title, fn):
        if self.task:
            return
        done = []

        def job():
            try:
                done.append(fn())
            except Exception:
                done.append(self.message("操作未完成", "请检查连接、格式和可用空间后重试"))

        t = threading.Thread(target=job, daemon=True)
        self.task = (t, done)
        t.start()
        return 'sheet', 'wait\t' + title + '\t请稍候'

    def request(self, key, value):
        if self.task:
            return
        try:
            if key in ("init", "back", "refresh"):
                self.end_camera()
                self.key = self.destination = None
                return self.home()
            if key == "select":
                i = int(value)
                if 0 <= i < len(self.choice) and self.choice[i]:
                    return self.choice[i]()
            if key == "commit" and self.destination:
                fn, self.destination = self.destination, None
                return fn()
            if key == "input" and self.key:
                fn, self.key = self.key, None
                return fn(value)
        except Exception:
            self.end_camera()
            return self.message("操作未完成", "未取得所需资源")

    def end_camera(self):
        cam, self.camera = self.camera, None
        self.frame = self.scanning = None
        if cam:
            try:
                cam.close()
            except Exception:
                pass
        self._release()

    def preview(self, title, sub, action=None, size=(640, 480)):
        from maix import camera, image

        self.end_camera()
        self._acquire(npu=False)
        try:
            self.camera = camera.Camera(*size, image.Format.FMT_RGB888, buff_num=3)
        except Exception:
            self.end_camera()
            raise
        self.scanning = not action
        self.next = time.monotonic() + 0.1
        self.expire = time.monotonic() + 60
        return self.show(
            title,
            sub,
            ("关闭镜头", "", lambda: self.request("back", "")),
            action or ("重新对准", "", lambda: None),
            kind="live",
        )

    def read(self):
        if self.task:
            t, done = self.task
            if not t.is_alive():
                self.task = None
                return done[0] if done else self.message("任务中止", "请重试")
        elif self.camera:
            try:
                now = time.monotonic()
                if now >= self.expire:
                    self.end_camera()
                    return self.message("镜头已关闭", "本次取景已超时")
                pic = self.camera.read(block_ms=350)
                if pic is None:
                    return
                self.frame = pic
                if self.scanning and now >= self.next:
                    self.next = now + 0.14
                    codes = pic.resize(320, 240).find_qrcodes()
                    if codes:
                        data = codes[0].payload()
                        self.end_camera()
                        return self.scanned(data)
                return "frame", "1"
            except Exception:
                self.end_camera()
                return self.message("取景已停止", "重新打开镜头或检查二维码")

    def media(self, key, w, h, zoom=False):
        if key == "@view" and self.frame is not None:
            p = self.frame.resize(384, 288)
            return 384, 288, p.to_bytes()

    def close(self):
        self.closed.set()
        self.end_camera()
        self.choice.clear()
        self.destination = self.key = None


def hub_url(url):
    from urllib.parse import urlsplit

    p = urlsplit(url)
    if (
        p.scheme != "https"
        or p.username
        or p.password
        or p.port not in (None, 443)
        or not (p.hostname == "maixhub.com" or (p.hostname or "").endswith(".maixhub.com"))
    ):
        raise ValueError("Source")
    return url


def download(url, path, maximum):
    import requests

    with requests.get(hub_url(url), stream=True, allow_redirects=False, timeout=(5, 12)) as r:
        if r.status_code != 200 or int(r.headers.get('content-length', 0)) > maximum:
            raise ValueError("Download")
        with path.open("xb") as dest:
            for chunk in r.iter_content(128 * 1024):
                if dest.tell() + len(chunk) > maximum:
                    raise ValueError("Size")
                dest.write(chunk)
