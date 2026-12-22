"""On-device catalog with explicit install previews. No shell or package hooks."""

from pathlib import Path
from pinea_tools import Tool, download, hub_url, safe
import os, re, stat, hashlib, tempfile, zipfile, shutil

APPS = Path("/maixapp/apps")
INBOX = Path("/maixapp/share/packages")
LIMIT = 96 * 1024**2


def digest(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(z):
    if not 1 <= len(z.infolist()) <= 1500 or sum(i.file_size for i in z.infolist()) > 2 * LIMIT:
        raise ValueError
    paths = {}
    for f in z.infolist():
        n = f.filename.rstrip("/")
        mode = f.external_attr >> 16
        if (
            not n
            or n in paths
            or len(n) > 240
            or not n.isprintable()
            or "\\" in n
            or ":" in n
            or any(k in ("", ".", "..") for k in n.split("/"))
            or f.flag_bits & 1
            or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)
        ):
            raise ValueError
        paths[n] = f
    names = [k for k in paths if k.split("/")[-1] == "app.yaml" and k.count("/") <= 1]
    if len(names) != 1 or paths[names[0]].file_size > 32768:
        raise ValueError
    base = names[0][:-8]
    fields = {}
    for line in z.read(names[0]).decode("utf8").splitlines():
        key, _, val = line.partition(":")
        if key in ("id", "name", "version", "exec", "icon", "name[zh]"):
            if key in fields:
                raise ValueError
            fields[key] = safe(val.strip().strip("'\""), 90)
    name = fields["id"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,47}", name) or name in (
        "launcher",
        "basic",
        "pinea_desk",
        "app",
        "system",
    ):
        raise ValueError
    entry = fields.get("exec") or next(
        (s for s in ("main.py", name, "main.sh") if base + s in paths), None
    )
    if (
        entry not in ("main.py", name, "main.sh")
        or base + entry not in paths
        or paths[base + entry].file_size < 1
    ):
        raise ValueError
    fields["exec"] = entry
    if "icon" in fields and (
        not re.fullmatch(r"[a-zA-Z0-9_/-]+\.(png|jpg|json)", fields["icon"])
        or fields["icon"].startswith("/")
    ):
        del fields["icon"]
    return fields, base


def save(file, contents):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=file.parent, delete=False) as f:
            tmp = Path(f.name)
            f.write(contents)
            f.flush()
            os.fsync(f.fileno())
        tmp.chmod(0o644)
        os.replace(tmp, file)
    finally:
        if tmp:
            tmp.unlink(missing_ok=True)


def install(package, expected, apps=APPS):
    import fcntl

    reg = apps / "app.info"
    if apps.resolve() != apps or reg.is_symlink() or package.is_symlink():
        raise ValueError
    lock = apps / ".pinea-install.lock"
    if lock.is_symlink() or not package.is_file():
        raise ValueError
    with package.open("rb") as raw, lock.open("a+b") as fp:
        fcntl.flock(fp, fcntl.LOCK_EX)
        if (
            os.fstat(raw.fileno()).st_size > LIMIT
            or hashlib.file_digest(raw, "sha256").hexdigest() != expected
        ):
            raise ValueError
        before = reg.read_bytes()
        with (
            zipfile.ZipFile(raw) as z,
            tempfile.TemporaryDirectory(prefix=".pinea-", dir=apps) as stage,
        ):
            fields, base = check(z)
            target = apps / fields["id"]
            if os.path.lexists(target) or ("[" + fields["id"] + "]").encode() in before:
                raise ValueError
            out = Path(stage) / "contents"
            out.mkdir()
            for f in z.infolist():
                if f.is_dir() or not f.filename.startswith(base):
                    continue
                rel = f.filename[len(base) :]
                dst = out / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                with z.open(f) as src, dst.open("xb") as stream:
                    shutil.copyfileobj(src, stream, 131072)
                if rel == fields["exec"]:
                    dst.chmod(0o755)
            raw.seek(0)
            if (
                hashlib.file_digest(raw, "sha256").hexdigest() != expected
                or reg.read_bytes() != before
            ):
                raise ValueError
            section = (
                "\n["
                + fields.pop("id")
                + "]\n"
                + "".join(k + "=" + v + "\n" for k, v in fields.items())
            )
            if os.path.lexists(target):
                raise ValueError
            os.rename(out, target)
            try:
                save(reg, before + section.encode())
            except Exception:
                os.rename(target, out)
                raise
            return target.name


class ServiceAdapter(Tool):
    def __init__(self):
        super().__init__()
        self.tmp = None

    def home(self):
        import registry

        apps = registry.list_apps()
        return self.show(
            "我的应用",
            f"{len(apps)} 个应用   ·   可用空间 {shutil.disk_usage(APPS).free / 2**30:.1f} GiB",
            ("从本机安装", "检查共享目录中的 ZIP 安装包", self.packages),
            (
                "扫描下载地址",
                "只接受 MaixHub HTTPS 安装包链接",
                lambda: self.preview("扫描二维码", "对准安装包链接"),
            ),
            ("已安装", "查看版本、入口和运行方式", self.catalog),
            kind="root",
        )

    def catalog(self):
        import registry

        rows = []
        from session import sdk_ready

        for item in registry.list_apps():
            n = item["id"]
            rows.append(
                (
                    item["name"],
                    n + "   ·   " + ("Rust" if sdk_ready(n) else "系统应用"),
                    lambda v=n: self.detail(v),
                )
            )
        return self.pages("已安装应用", "滑动翻页，点按查看详情", rows)

    def detail(self, n):
        from session import sdk_ready

        p = APPS / n
        yaml = p / "app.yaml"
        source = yaml.read_text("utf8")[:8192] if yaml.is_file() and not yaml.is_symlink() else ""
        match = re.search("^version: *([^\\n]+)", source, re.M)
        return self.show(
            n,
            "PineaSDK 16" if sdk_ready(n) else "系统注册入口",
            ("版本", match[1] if match else "未标注", self.catalog),
            ("应用位置", str(p), self.catalog),
            ("查看其他应用", "", self.catalog),
        )

    def packages(self):
        rows = [
            (p.name, f"{p.stat().st_size / 1048576:.2f} MiB", lambda f=p: self.inspect(f))
            for p in sorted(INBOX.glob("*.zip"))[:120]
            if not p.is_symlink() and p.is_file()
        ]
        return self.pages("本机安装包", str(INBOX), rows)

    def scanned(self, value):
        try:
            link = hub_url(value)
        except Exception:
            return self.message("无法识别链接", "需使用 MaixHub HTTPS 直链或本地 ZIP")
        return self.confirm(
            "获取应用包",
            "将连接 MaixHub",
            ["只下载到临时目录", "安装前将显示包名及文件摘要", "不会自动执行应用"],
            lambda: self.work("下载中", lambda: self.fetch(link)),
        )

    def fetch(self, link):
        self.tmp = tempfile.TemporaryDirectory(dir=APPS.parent)
        p = Path(self.tmp.name) / "app.zip"
        download(link, p, LIMIT)
        return self.inspect(p, True)

    def inspect(self, p, inline=False):
        if not inline:
            return self.work("正在检查安装包", lambda: self.inspect(p, True))
        if p.stat().st_size > LIMIT:
            raise ValueError
        sha = digest(p)
        with zipfile.ZipFile(p) as z:
            info, _ = check(z)
        if os.path.lexists(APPS / info["id"]):
            return self.message("已存在同名应用", "请不要覆盖预装应用或用户数据")

        def perform():
            name = install(p, sha)
            return self.message("已安装 " + name, "返回桌面后查看")

        return self.confirm(
            "安装 " + info["id"],
            "文件未签名，仅安装你信任的包",
            ["此应用运行时有系统权限", "SHA256  " + sha[:32], sha[32:]],
            lambda: self.work("正在安装", perform),
        )

    def close(self):
        super().close()
        if self.tmp and not self.task:
            self.tmp.cleanup()
