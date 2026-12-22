"""Version, inspection and explicit hand-off to the installed signed OTA engine."""

import os, sys, subprocess, shutil, re
from pathlib import Path
from pinea_tools import Tool, safe

ROOT = Path("/maixapp/modelbest")
ENGINE = ROOT / "updater"


def engine():
    folder = (ENGINE / "current").resolve(strict=True)
    if folder.parent != ENGINE / "releases" or not re.fullmatch(
        r"[0-9]+(?:\.[0-9]+){2}", folder.name
    ):
        raise ValueError
    if any(os.environ.get(k) for k in ("MODELBEST_ROOT", "MAIXAPP_APPS")):
        raise ValueError
    for p in (folder, folder / "updater.py", folder / "contract.py", folder / "runtime_state.py"):
        if p.resolve() != p or p.stat().st_uid or p.stat().st_mode & 0o022:
            raise ValueError
    sys.path.insert(0, str(folder))
    try:
        import updater

        if Path(updater.__file__).resolve() != folder / "updater.py":
            raise ValueError
        return updater
    finally:
        if sys.path[0] == str(folder):
            sys.path.pop(0)


class ServiceAdapter(Tool):
    def home(self):
        self.meta = None
        try:
            self.core = engine()
            current = safe(self.core.current_version())
            prev = (
                (ROOT / "previous").resolve(strict=True).name
                if (ROOT / "previous").exists()
                else "无"
            )
            free = shutil.disk_usage(ROOT).free / 2**30
            job = self.core.pending()
            label = "继续更新" if job else "检查更新"
            return self.show(
                "当前版本   " + current,
                f"引擎 {self.core.UPDATER_VERSION}   ·   可用 {free:.1f} GiB",
                (
                    label,
                    ("目标版本 " + safe(job.get("to"))) if job else "连接官方服务验证新版签名",
                    lambda: self.resume(job) if job else self.ask(),
                ),
                ("启动文件校验", "仅读取本机文件", self.health),
                (
                    "版本记录",
                    "上一版本   " + prev,
                    lambda: self.message("当前 " + current, "上一版本   " + prev),
                ),
                kind="root",
            )
        except Exception:
            return self.show(
                "更新组件不可用", "检查系统版本及文件权限", ("重试", "", self.home), kind="root"
            )

    def health(self):
        ok = self.core.boot_ok()
        return self.message(
            "启动文件校验通过" if ok else "启动文件需要检查", "本步骤没有发送设备信息"
        )

    def ask(self):
        return self.confirm(
            "检查官方更新",
            "使用已安装的系统 OTA 服务",
            [
                "会发送设备标识和版本等认证信息",
                "只检查签名与兼容性，不会自动安装",
                "请保持网络连接",
            ],
            lambda: self.work("验证更新", self.check),
        )

    def check(self):
        meta = self.core.check("modelbest_update")
        if not meta:
            return self.message("已是最新版本", "未发现适用于本机的更新")
        self.meta = meta
        self.note = safe(meta.get("release_notes") or "暂无更新说明", 1200)
        return self.show(
            "发现新版本  " + safe(meta["version"]),
            f"安装包 {meta['size'] / 1048576:.1f} MiB",
            ("更新说明", self.note, self.notes),
            ("准备安装", "将替换预装应用并可能重启", lambda: self.resume(None)),
            ("稍后再说", "", self.home),
        )

    def notes(self):
        return self.pages(
            "更新说明",
            "点按任意行查看安装提示",
            [
                (self.note[i : i + 23], self.note[i + 23 : i + 50], lambda: self.resume(None))
                for i in range(0, len(self.note), 50)
            ],
        )

    def resume(self, job):
        target = job["to"] if job else self.meta["version"]
        return self.confirm(
            "更新至 " + safe(target),
            "请接通电源，安装期间不要关机",
            [
                "将使用官方更新服务，可能重启设备",
                "预装应用和本地修改可能被覆盖",
                "确认已备份，退出页面后任务仍会继续",
            ],
            lambda: self.submit(job),
        )

    def submit(self, job):
        if not Path("/usr/bin/systemd-run").is_file():
            return self.message("系统任务服务不可用", "未提交安装")
        if job:
            now = self.core.pending()
            if not now or now.get("to") != job["to"]:
                return self.home()
        else:
            if self.core.pending() or not self.meta:
                return self.home()
            self.core.confirm(self.meta)
        # Resume only the confirmed, signed job. Never perform a second
        # check-and-apply that could install a different release.
        r = subprocess.run(
            [
                "/usr/bin/systemd-run",
                "--collect",
                "--unit=pinea-official-update",
                "--property=StandardOutput=null",
                "--property=StandardError=null",
                sys.executable,
                "-I",
                "-B",
                str(self.core.HERE / "updater.py"),
                "resume",
            ],
            timeout=7,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if r.returncode:
            return self.message("未能启动任务", "稍后可在首页继续更新")
        return self.message("已交给系统更新服务", "保持供电，重新进入此页查看版本")
