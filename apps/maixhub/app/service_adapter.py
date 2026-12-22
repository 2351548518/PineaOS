"""Explicit acquisition and data-only model imports for MaixCAM2."""

import json, os, shutil, stat, zipfile, tempfile, time
from pathlib import Path
from pinea_tools import Tool, hub_url, download, safe

DATA = Path("/maixapp/share/maixhub")
SIZES = ((320, 240), (640, 480), (1280, 720))


def connection(payload, kind):
    if not isinstance(payload, str) or len(payload) > 2048:
        raise ValueError
    info = json.loads(payload)
    if not isinstance(info, dict) or info.get("t") != kind:
        raise ValueError
    if kind == "d" and str(info.get("p", "")).lower() not in (
        "maixcam2",
        "ax630c",
        "maixcam2_ax630c",
    ):
        raise ValueError
    key = info["k"]
    if (
        not isinstance(key, str)
        or not key.isascii()
        or not key.isprintable()
        or not 1 <= len(key) <= 512
    ):
        raise ValueError
    return hub_url(info["u"]), key


def import_data(archive, root):
    if root.is_symlink():
        raise ValueError
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=root) as tmp:
        if (
            not 1 <= len(z.infolist()) <= 120
            or sum(i.file_size for i in z.infolist()) > 224 * 1024**2
        ):
            raise ValueError
        safe_ext = {".txt", ".mud", ".json", ".axmodel", ".bin", ".labels", ".yaml"}
        model = False
        for f in z.infolist():
            if f.is_dir():
                continue
            p = Path(f.filename)
            if (
                p.suffix.lower() not in safe_ext
                or p.is_absolute()
                or "\\" in f.filename
                or ":" in f.filename
                or any(v.startswith(".") for v in p.parts)
                or stat.S_ISLNK(f.external_attr >> 16)
            ):
                raise ValueError
            dest = Path(tmp) / p
            dest.parent.mkdir(exist_ok=True, parents=True)
            with z.open(f) as inp, dest.open("xb") as out:
                shutil.copyfileobj(inp, out, 131072)
            if p.suffix == ".axmodel":
                model = True
        if not model:
            raise ValueError
        folder = root / ("model-" + str(time.time_ns()))
        os.rename(tmp, folder)
        return folder


class ServiceAdapter(Tool):
    def __init__(self):
        super().__init__()
        self.res = 1
        self.kind = None
        self.access = None
        self.pic = None

    def home(self):
        self.access = self.pic = None
        w, h = SIZES[self.res]
        return self.show(
            "数据与模型",
            f"本地采集   ·   {w} × {h}",
            ("采集样本", "打开镜头，手动拍摄并保存 JPEG", self.local),
            ("扫码上传样本", "扫描采集码后，逐张确认上传", lambda: self.scan("u")),
            ("扫码下载模型", "仅导入适用于本机的模型数据", lambda: self.scan("d")),
            ("采集分辨率", "宽度可选 320、640 或 1280 像素", self.sizes),
            ("本机模型", "查看已导入的数据包", self.library),
            kind="root",
        )

    def library(self):
        root = DATA / "models"
        return self.pages(
            "已导入的模型",
            "仅保存数据文件，不会执行包内代码",
            [
                (p.parent.name, p.name, lambda q=p: self.message(q.name, str(q.parent)))
                for p in sorted(root.glob("model-*/**/*.axmodel"))[:80]
            ],
        )

    def sizes(self):
        def choose(i):
            self.res = i
            return self.home()

        return self.pages(
            "取景和采集分辨率",
            "仅对本次会话生效",
            [
                (f"{w} × {h}", "当前" if i == self.res else "选择", lambda n=i: choose(n))
                for i, (w, h) in enumerate(SIZES)
            ],
        )

    def local(self):
        self.access = None
        return self.capture()

    def scan(self, kind):
        self.access = None
        self.kind = kind
        return self.preview("扫描采集码" if kind == "u" else "扫描模型码", "仅本机识码")

    def capture(self):
        return self.preview("取景中", "拍照后确认", ("拍一张", "", self.shoot), SIZES[self.res])

    def shoot(self):
        if self.frame is None:
            return
        self.pic = self.frame.to_jpeg(92).to_bytes()
        self.end_camera()
        upload = bool(self.access)
        return self.confirm(
            "上传这张样本" if upload else "保存这张样本",
            "仅提交给扫码指定的 MaixHub 项目" if upload else "保存到本机共享目录",
            [
                "JPEG   " + str(len(self.pic) // 1024) + " KiB",
                "如包含个人信息请先取消",
                "取消将丢弃未保存的照片",
            ],
            lambda: self.work("正在提交样本", self.store),
        )

    def store(self):
        if self.access:
            import requests

            url, key = self.access
            r = requests.post(
                hub_url(url),
                headers={"token": key, "type": "file", "format": "jpeg"},
                data=self.pic,
                timeout=12,
                allow_redirects=False,
            )
            if r.status_code != 200 or r.json().get("code") != 0:
                raise ValueError
            msg = "上传完成"
        else:
            folder = DATA / "dataset"
            if DATA.is_symlink() or folder.is_symlink():
                raise ValueError
            folder.mkdir(mode=0o700, exist_ok=True, parents=True)
            dst = folder / (str(time.time_ns()) + ".jpg")
            with dst.open("xb") as out:
                os.fchmod(out.fileno(), 0o600)
                out.write(self.pic)
            msg = "已保存到本机"
        self.pic = None
        return self.show(msg, "镜头已关闭", ("继续采集", "", self.capture), ("完成", "", self.home))

    def scanned(self, payload):
        try:
            self.access = connection(payload, self.kind)
        except Exception:
            return self.message("无法使用该二维码", "请检查类型、板型和 MaixHub HTTPS 地址")
        return self.confirm(
            "连接 MaixHub",
            "仅提交本次扫码的项目凭证",
            ["不会上传取景画面", "数据采集需要逐张确认", "下载的模型不会自动加载"],
            lambda: self.work("正在连接", self.handshake),
        )

    def handshake(self):
        import requests

        url, key = self.access
        headers = {"token": key}
        if self.kind == "u":
            headers["type"] = "heartbeat"
        with requests.post(
            hub_url(url), headers=headers, timeout=10, allow_redirects=False, stream=True
        ) as r:
            if r.status_code != 200:
                raise ValueError
            j = json.loads(r.raw.read(32768, decode_content=True))
            if j.get("code") != 0:
                raise ValueError
            if self.kind == "u":
                return self.show("项目已连接", "上传前会再次确认", ("打开镜头", "", self.capture))
            m = j["data"]
            url = hub_url(m["model"])
            return self.confirm(
                "导入模型",
                safe(m.get("name", "MaixCAM2")),
                [
                    "下载到本机的数据目录",
                    "不会覆盖已有应用和内置模型",
                    "只接受包含 AX 模型的数据包",
                ],
                lambda: self.work("下载并检查数据", lambda: self.fetch(url)),
            )

    def fetch(self, url):
        if DATA.is_symlink():
            raise ValueError
        DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=DATA) as folder:
            path = Path(folder) / "package.zip"
            download(url, path, 128 * 1024**2)
            out = import_data(path, DATA / "models")
        return self.message("已导入本机模型库", out.name)

    def close(self):
        self.access = self.pic = None
        super().close()
