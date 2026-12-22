"""One preview slot shared with one short-lived on-board camera process."""

import json
import mmap
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
WIDTH, HEIGHT = 320, 240
SIZE = WIDTH * HEIGHT * 3
LIMIT = 4096


def health():
    with open("/proc/meminfo") as f:
        available = next(
            int(row.split()[1]) // 1024 for row in f if row.startswith("MemAvailable:")
        )
    if available < 124:
        raise ValueError("可用内存不足，请先结束其他任务")
    try:
        t = int(Path("/sys/class/thermal/thermal_zone0/temp").read_text())
    except (OSError, ValueError):
        return
    if t >= 73000:
        raise ValueError("板温较高，休息一会再玩")


def environment():
    env = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "HOME": "/root",
        "LD_LIBRARY_PATH": "/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "MALLOC_ARENA_MAX": "2",
    }
    # Preserve the foreground desktop's common pools. Only trust its installed adapter.
    lib = Path("/maixapp/apps/pinea_desk/libcamera_vo.so")
    if lib.exists():
        for p in (lib, lib.parent):
            if p.resolve() != p or p.stat().st_uid or p.stat().st_mode & 0o022:
                raise ValueError("请检查桌面显示组件")
        env["LD_PRELOAD"] = str(lib) + ":/opt/lib/libax_sys.so"
    elif Path("/run/pineadesk/inflight").exists():
        raise ValueError("需要更新松果桌面")
    return env


class Feed:
    def __init__(self, mode, model=None):
        from live import resources

        health()
        self.proc = self.slot = self.link = None
        self.guard = resources()
        self.guard.__enter__()
        try:
            self.link, other = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with other:
                fd = os.memfd_create("pineapet", os.MFD_CLOEXEC)
                try:
                    os.ftruncate(fd, SIZE)
                    self.slot = mmap.mmap(fd, SIZE)
                    self.proc = subprocess.Popen(
                        [
                            sys.executable,
                            "-IBu",
                            str(HERE / "pet_local.py"),
                            mode,
                            model or "-",
                            str(other.fileno()),
                            str(fd),
                        ],
                        cwd=str(HERE),
                        env=environment(),
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        pass_fds=(other.fileno(), fd),
                    )
                finally:
                    os.close(fd)
            self.link.setblocking(False)
            self.waiting = False
            self.delay = 1 / {
                "ocr": 2,
                "depth": 4,
                "segment": 5,
                "tag": 4,
                "barcode": 5,
                "qr": 6,
                "super": 5,
                "hand": 12,
                "face": 12,
                "pose": 10,
                "smile": 9,
            }.get(mode, 8)
            self.first = True
            self.next = self.check = 0
        except BaseException:
            self.close()
            raise

    def poll(self, now):
        if now >= self.check:
            health()
            self.check = now + 3
        if not self.waiting:
            if now >= self.next:
                self.link.send(b"N")
                self.deadline = now + (10 if self.first else 5)
                self.next = now + self.delay
                self.waiting = True
            return
        if now > self.deadline:
            raise ValueError("镜头或模型超时，请重试")
        try:
            packet = self.link.recv(LIMIT)
        except BlockingIOError:
            return
        except ConnectionError:
            raise ValueError("本地视觉启动失败，请检查系统库") from None
        if not packet:
            raise ValueError("本地识别已停止，请重试")
        meta = json.loads(packet)
        if "error" in meta:
            raise ValueError(meta["error"])
        self.waiting = self.first = False
        return meta, self.slot[:]

    def close(self):
        if self.link:
            self.link.close()
        if self.proc:
            try:
                self.proc.wait(0.75)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(0.45)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait()
            self.proc = None
        if self.slot:
            self.slot.close()
            self.slot = None
        if self.guard:
            self.guard.__exit__(None, None, None)
            self.guard = None


class Preview:
    def __init__(self, slot, path=HERE / "libpreview.so"):
        import ctypes as c

        self.fn = c.CDLL(str(path)).go_preview
        self.fn.argtypes = (c.c_char_p, c.c_size_t, c.c_void_p, c.c_size_t, c.c_int)
        self.fn.restype = c.c_int
        self.slot = slot
        self.addr = c.addressof(c.c_char.from_buffer(slot))

    def write(self, img, mirror):
        from maix import image

        if img.width() != 640 or img.height() != 480:
            raise ValueError("preview dimensions")
        if img.format() != image.Format.FMT_RGB888:
            img = img.to_format(image.Format.FMT_RGB888)
        # The SDK's default copy duplicates all 900 KiB before the Python bytes conversion.
        raw = img.to_bytes(copy=False)
        if self.fn(raw, len(raw), self.addr, SIZE, int(mirror)):
            raise ValueError("preview format")


def metadata(row, ms):
    def pt(x, y):
        return [max(0, min(639, int(x))), max(0, min(479, int(y)))]

    data = dict(
        title=str(row["title"])[:32],
        detail=str(row["detail"])[:64],
        score=int(row.get("score") == 1),
        action=str(row["action"])[:12],
        ms=ms,
    )
    if row.get("bbox"):
        x, y, w, h = row["bbox"]
        data["box"] = pt(x, y) + pt(x + w, y + h)
    if row.get("points"):
        data["points"] = [pt(*p) for p in row["points"][:32]]
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()


def work(link, slot, mode, model):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    sys.path.insert(0, str(HERE))
    from pinea_device import acquire, release

    leases = ()
    engine = cam = None
    error = "无法启动本地视觉"
    try:
        from maix import camera, image, key, comm

        comm.rm_default_comm_listener()
        key.rm_default_listener()
        import pet_vision, pet_world, pet_peek

        module = (
            pet_peek if mode == "peek" else pet_vision if mode in pet_vision.MODES else pet_world
        )
        mirror = module is not pet_world
        preview = Preview(slot)
        link.settimeout(5)
        if link.recv(1) != b"N":
            return
        error = "模型不可用，试试别的型号"
        leases = acquire("camera", "npu")
        engine = module.Engine(mode, model=model)
        error = "镜头忙或不可用，请稍后重试"
        cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
        end = time.monotonic() + 100
        while time.monotonic() < end:
            error = "未收到画面，请重试"
            img = cam.read(block_ms=900)
            if img is None:
                raise RuntimeError()
            error = "本地识别失败，请更换模式"
            start = time.monotonic()
            row = engine.step(img)
            ms = round((time.monotonic() - start) * 1000)
            preview.write(row.pop("preview", img), mirror)
            link.send(metadata(row, ms))
            del img, row
            if link.recv(1) != b"N":
                break
    except (BrokenPipeError, ConnectionResetError, socket.timeout):
        pass
    except Exception:
        try:
            link.send(json.dumps({"error": error}).encode())
        except OSError:
            pass
    finally:
        try:
            if cam is not None:
                cam.close()
        finally:
            try:
                if engine is not None:
                    engine.close()
            finally:
                release(leases)


if __name__ == "__main__":
    mode, model, control, mem = sys.argv[1:]
    with socket.socket(fileno=int(control)) as link, mmap.mmap(int(mem), SIZE) as slot:
        work(link, slot, mode, None if model == "-" else model)
