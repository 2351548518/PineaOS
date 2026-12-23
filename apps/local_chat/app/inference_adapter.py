"""Single foreground inference session. One worker per explicit action, bounded IPC and RAM-only media."""

from pathlib import Path
import io
import json
import os
import signal
import socket
import subprocess
import sys
import time

JOBS = {
    "local_chat": {"board", "qwen", "cpm", "voice", "heard"},
    "local_vlm": {"detect", "read", "smol", "intern", "q3", "small", "voice", "heard"},
    "speech": {"dictate", "digits", "kws", "sense", "transcribe"},
    "image_generation": {"scene", "txt2img", "style", "img2img", "voice", "heard"},
    "map_ocr_cam2": {"ocr", "score", "read"},
    "map_vision_cam2": {"small", "large", "detect", "voice", "heard"},
    "map_omni_cam2": {"o5", "video", "casual"},
    "map_voxcpm_cam2": {"say", "clone", "play", "sample", "voice", "heard"},
}
PICTURE = {
    "detect",
    "read",
    "smol",
    "intern",
    "q3",
    "small",
    "large",
    "ocr",
    "score",
    "style",
    "img2img",
}
HEAVY = {"qwen", "smol", "intern", "q3", "sense", "txt2img", "img2img"}
LIMIT = 12 * 1024 * 1024


def capacity():
    try:
        from maix import sys as board

        return int(board.memory_info()["hw_total"]) // (1 << 30)
    except Exception:
        return 0


def memory():
    # Retain uncompressed personal media in anonymous memory only.
    return os.fdopen(os.memfd_create("pinea-inference", os.MFD_CLOEXEC), "w+b")


from pinea_hal import models


class Adapter:
    def __init__(self, app_id):
        self.app = app_id
        self.cam = self.live = self.pic = None
        self.preview_at = 0.0
        self.proc = self.sock = self.output = None
        self.pcm = self.wav = None
        self.job = ""
        self.generated = False
        self.cache = None
        self.deadline = self.killed = 0.0
        self.error = None

    def _camera_off(self):
        cam, self.cam = self.cam, None
        self.live = None
        if cam is not None:
            try:
                cam.close()
            except Exception:
                pass
        lease, self._camera_lease = getattr(self, "_camera_lease", None), None
        if lease is not None:
            from pinea_hal import device

            device.release(lease)

    def _finish(self, kill=False):
        p, self.proc = self.proc, None
        if p is not None:
            if kill and self.sock is not None and self.job in ("o5", "video", "casual"):
                # EOF lets the worker cancel its tasks and release the camera's
                # IVPS group before exit. Stay within the host's 1.5 s grace.
                try:
                    self.sock.shutdown(socket.SHUT_WR)
                    p.wait(timeout=1.1)
                    kill = False
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if kill:
                # The worker has a private process group, including any ALSA child.
                try:
                    os.killpg(p.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            try:
                p.wait(timeout=0.22)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    p.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    pass
        for name in ("sock", "output"):
            f = getattr(self, name)
            if f:
                f.close()
            setattr(self, name, None)
        self.job = ""

    def close(self):
        self._camera_off()
        self._finish(True)
        self.pic = self.cache = self.pcm = self.wav = None
        self.generated = False

    def _run(self, job, prompt):
        if self.proc or self.cam or job not in JOBS[self.app]:
            return "error", "任务冲突，请先结束当前操作"
        if not isinstance(prompt, str) or len(prompt) > 384:
            return "error", "请缩短输入"
        if job in HEAVY and capacity() < 4:
            return "error", "此模型需 4 GB 机型，请切换右上角的模式"
        if job in PICTURE and not self.pic:
            return "error", "请先打开镜头并定格"
        if job == "clone" and not self.pcm:
            return "error", "请先录制本人声音"
        if job == "play" and not self.wav:
            return "error", "请先合成语音"
        if job in {"say", "clone"}:
            self.wav = None
        self.sock, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.sock.setblocking(False)
        self.job = job
        self.deadline = time.monotonic() + (
            635 if job in ("o5", "video", "casual") else 150 if job in HEAVY | {"score"} else 90
        )
        with other, memory() as inp:
            inp.write((json.dumps([job, prompt], ensure_ascii=False) + "\n").encode())
            if job in PICTURE:
                inp.write(self.pic)
            if job == "clone":
                inp.write(self.pcm)
            if job == "play":
                inp.write(self.wav)
            inp.seek(0)
            self.output = memory()
            self.proc = subprocess.Popen(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(Path(__file__).with_name("worker_adapter.py")),
                    str(other.fileno()),
                    str(self.output.fileno()),
                    str(os.getpid()),
                ],
                stdin=inp,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                pass_fds=(other.fileno(), self.output.fileno()),
            )
        return "progress", "正在准备"

    def request(self, key, value):
        if key != "ai":
            return None
        try:
            if value == "status":
                low = capacity() < 4
                hint = ""
                if low and self.app in ("local_vlm", "local_chat", "image_generation"):
                    hint = "小内存版 · 当前使用离线算法，右上角切换模式"
                elif (
                    self.app == "speech"
                    and not (Path(models.MODEL_ROOT) / "lmS/lg_6m.sfst").is_file()
                ):
                    hint = "未安装普通话词库，请选择数字或唤醒词"
                return "ready", (
                    "cloud"
                    if not (Path(models.MODEL_ROOT) / "lmS/lg_6m.sfst").is_file()
                    else "local"
                ) + "\n" + hint
            if value == "clear":
                self.close()
                return
            if value == "cancel":
                self._camera_off()
                self._finish(True)
                return
            if value == "mode":
                self.pcm = self.wav = None
                return
            if value in ("mute", "unmute", "interrupt"):
                if self.job in ("o5", "video", "casual") and self.sock:
                    try:
                        self.sock.send(value.encode("ascii"))
                    except (BrokenPipeError, BlockingIOError):
                        return "progress", "请稍后重试"
                return
            if value == "preview" and JOBS[self.app] & PICTURE and not self.proc:
                self.pic = self.cache = None
                self.generated = False
                self._camera_off()
                from pinea_hal import device

                self._camera_lease = device.acquire("camera")
                from maix import camera, image

                w, h = (1280, 720) if self.app == "map_ocr_cam2" else (640, 480)
                self.cam = camera.Camera(w, h, image.Format.FMT_RGB888, fps=30, buff_num=3)
                self.preview_at = 0.0
                return "preview", ""
            if value == "freeze" and self.cam is not None:
                if self.live is None:
                    return "preview", ""
                try:
                    self.pic = bytes(self.live.to_jpeg(92).to_bytes())
                    self.generated = False
                    self.cache = None
                finally:
                    self._camera_off()
                return "still", ""
            if value.startswith("run\n"):
                _, job, prompt = value.split("\n", 2)
                return self._run(job, prompt)
            if value == "save" and self.generated and self.app == "image_generation":
                return self._save()
            return "error", "操作已失效，请重试"
        except Exception:
            self._camera_off()
            self._finish(True)
            return "error", "镜头不可用，请稍后重试" if value in (
                "preview",
                "freeze",
            ) else "任务未启动，请检查存储和系统组件"

    def _save(self):
        from datetime import datetime
        from maix import app

        now = datetime.now()
        root = Path(app.get_picture_path())
        if not root.is_absolute() or root.resolve() != root:
            raise ValueError()
        dest = root / now.strftime("%Y-%m-%d")
        dest.mkdir(parents=True, exist_ok=True)
        if dest.is_symlink():
            raise ValueError()
        path = dest / now.strftime("art_%H%M%S_%f.jpg")
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(self.pic)
                f.flush()
                os.fsync(f.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return "saved", ""

    def _receive(self):
        if time.monotonic() > self.deadline:
            self._finish(True)
            return "error", "任务超时，已停止"
        try:
            line = self.sock.recv(61900)
        except BlockingIOError:
            return
        if not line:
            self._finish(True)
            return "error", "推理进程已退出，请切换模式或检查模型"
        op, msg = line.decode("utf8").split("\n", 1)
        if op in ("progress", "draft"):
            return op, msg
        if op in ("image", "sample", "clip"):
            amount = os.fstat(self.output.fileno()).st_size
            if not 12 <= amount <= LIMIT:
                raise ValueError()
            self.output.seek(0)
            raw = self.output.read(amount)
            if op == "image":
                if raw[:2] != b"\xff\xd8":
                    raise ValueError()
                self.pic = raw
                self.generated = True
                self.cache = None
            else:
                if raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
                    raise ValueError()
                if op == "clip":
                    self.wav = raw
                else:
                    self.pcm = raw
        self._finish()
        return op, msg

    def read(self):
        try:
            if self.cam is not None:
                if time.monotonic() < self.preview_at:
                    return
                self.live = None
                self.live = self.cam.read(block_ms=400)
                if self.live is None:
                    raise OSError()
                self.preview_at = time.monotonic() + 0.055
                return "preview", ""
            if self.proc:
                return self._receive()
        except Exception:
            self._camera_off()
            self._finish(True)
            return "error", "读取失败，请重试"

    def media(self, key, w, h, zoom=False):
        if not (0 < w <= 640 and 0 < h <= 480):
            return
        if key == "@camera" and self.live is not None:
            from maix import image

            return w, h, self.live.resize(w, h, image.Fit.FIT_CONTAIN).to_bytes()
        if key != "@picture" or not self.pic:
            return
        if self.cache and self.cache[:2] == (w, h):
            return self.cache[2]
        from PIL import Image

        with Image.open(io.BytesIO(self.pic)) as im:
            im.draft("RGB", (w, h))
            im.thumbnail((w, h))
            im = im.convert("RGB")
            data = (im.width, im.height, im.tobytes())
        self.cache = w, h, data
        return data
