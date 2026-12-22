"""One local sample/second. Pairing reads a LAN address only on user request."""

from pathlib import Path
from urllib.parse import urlsplit
import datetime
import ipaddress
import math
import time


def _number(v, limit=2**60):
    if (
        isinstance(v, bool)
        or not isinstance(v, (int, float))
        or not 0 <= v <= limit
        or not math.isfinite(v)
    ):
        raise ValueError("Out of range")
    return int(v)


def metrics(d):
    cpu = d["cpu"]["usage"]
    m = d["mem"]
    if not isinstance(cpu, list) or not cpu:
        raise ValueError()
    percent = [_number(i, 100) for i in cpu[:65]]
    used, total, swap, capacity = [
        _number(m.get(k, 0)) for k in ("used", "total", "swap_used", "swap_total")
    ]
    if not total or used > total or swap > capacity:
        raise ValueError()
    interfaces = d.get("net", {})
    if len(interfaces) > 96:
        raise ValueError()
    rx = sum(_number(n["speed_rx"], 2**48) for n in interfaces.values())
    tx = sum(_number(n["speed_tx"], 2**48) for n in interfaces.values())
    temp = d.get("temp", {}).get("cpu", [])
    degree = (
        _number(temp[0] * 10, 2000)
        if temp and isinstance(temp[0], (int, float)) and 0 <= temp[0] <= 200
        else -1
    )
    return " ".join(
        map(
            str,
            [
                used,
                total,
                swap,
                capacity,
                rx,
                tx,
                degree,
                datetime.datetime.now().strftime("%H:%M:%S"),
                *percent,
            ],
        )
    )


def endpoint(value):
    if not isinstance(value, str) or not value.isascii() or len(value) > 72:
        raise ValueError()
    parsed = urlsplit(value)
    if parsed.scheme != "http" or parsed.path not in ("", "/") or parsed.username is not None:
        raise ValueError()
    addr = ipaddress.IPv4Address(parsed.hostname)
    if not any(
        addr in ipaddress.IPv4Network(s) for s in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
    ):
        raise ValueError()
    if (
        parsed.port is None
        or parsed.port < 1024
        or value.rstrip("/") != f"http://{addr}:{parsed.port}"
    ):
        raise ValueError()
    return str(addr), parsed.port


class MonitorAdapter:
    def __init__(self):
        self.cam = self.preview = self.target = self.connection = self.pending = self.thread = None
        self.gen = 0
        self.mode = "local"
        self.due = self.deadline = 0
        self.prev = None
        self.config = Path("/root/.pineadesk/desktop_monitor/server.txt")

    def _local(self):
        proc = Path("/proc")
        cores = []
        for line in (proc / "stat").read_text().splitlines()[:65]:
            if not line.startswith("cpu"):
                break
            v = list(map(int, line.split()[1:9]))
            cores.append((sum(v), v[3] + v[4]))
        mem = {
            s.split(":")[0]: int(s.split()[1]) * 1024
            for s in (proc / "meminfo").read_text().splitlines()
            if ":" in s
        }
        swap = mem["SwapTotal"]
        rx = tx = 0
        for row in (proc / "net/dev").read_text().splitlines()[2:]:
            name, numbers = row.split(":")
            if name.strip() != "lo":
                v = numbers.split()
                rx += int(v[0])
                tx += int(v[8])
        now = time.monotonic()
        prev, self.prev = self.prev, (now, cores, rx, tx)
        if not prev or len(prev[1]) != len(cores):
            self.due = now + 0.22
            return
        dt = max(0.01, now - prev[0])
        usage = [
            max(0, min(100, round(100 * (1 - (i - j) / (a - b))))) if a > b else 0
            for (a, i), (b, j) in zip(cores, prev[1])
        ]
        temp = []
        try:
            from maix import sys as board

            temp = [float(board.cpu_temp()["cpu"])]
        except Exception:
            try:
                temp = [int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000]
            except Exception:
                pass
        return metrics(
            dict(
                cpu=dict(usage=usage),
                mem=dict(
                    used=mem["MemTotal"] - mem["MemAvailable"],
                    total=mem["MemTotal"],
                    swap_used=max(0, swap - mem["SwapFree"]),
                    swap_total=swap,
                ),
                net={
                    "all": dict(
                        speed_rx=max(0, (rx - prev[2]) / dt), speed_tx=max(0, (tx - prev[3]) / dt)
                    )
                },
                temp=dict(cpu=temp),
            )
        )

    def _fetch(self, gen, dest):
        import http.client, json

        con = http.client.HTTPConnection(*dest, timeout=1.8)
        if self.gen != gen:
            return
        self.connection = con
        result = ("fault", "peer")
        try:
            if self.gen != gen:
                return
            con.request("POST", "/", b"", {"Connection": "close", "Accept": "application/json"})
            resp = con.getresponse()
            if resp.status == 200:
                body = resp.read(65537)
                if len(body) <= 65536:
                    result = ("metrics", metrics(json.loads(body)))
        except Exception:
            pass
        finally:
            con.close()
            if self.gen == gen:
                self.connection = None
                self.pending = result

    def _stop(self):
        self.gen += 1
        self.mode = "off"
        c, self.connection = self.connection, None
        if c:
            try:
                c.close()
            except Exception:
                pass
        self.pending = self.preview = self.prev = None
        camera, self.cam = self.cam, None
        if camera:
            try:
                camera.close()
            except Exception:
                pass
        lease, self._camera_lease = getattr(self, "_camera_lease", None), None
        if lease is not None:
            from pinea_hal import device

            device.release(lease)
        self.due = 0

    def close(self):
        self._stop()
        self.target = None
        if self.thread:
            self.thread.join(0.2)

    def request(self, key, value):
        if key != "monitor":
            return
        self._stop()
        if value == "scan":
            try:
                from pinea_hal import device

                self._camera_lease = device.acquire("camera")
                from maix import camera, image

                self.cam = camera.Camera(320, 240, image.Format.FMT_RGB888)
                self.mode = "scan"
                self.deadline = time.monotonic() + 30
                return "mode", "scan"
            except Exception:
                self._stop()
                return "fault", "camera"
        if value == "saved":
            try:
                if self.config.is_symlink() or self.config.stat().st_size > 72:
                    raise ValueError()
                self.target = endpoint(self.config.read_text("ascii"))
                return "target", "%s:%s" % self.target
            except Exception:
                self.target = None
                return "fault", "missing"
        if value in ("connect", "save") and self.target:
            if value == "save":
                import os, tempfile

                try:
                    self.config.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
                    if self.config.parent.resolve() != self.config.parent:
                        raise ValueError()
                    with tempfile.NamedTemporaryFile(dir=self.config.parent, delete=False) as f:
                        f.write(("http://%s:%s" % self.target).encode())
                    try:
                        os.replace(f.name, self.config)
                    finally:
                        Path(f.name).unlink(missing_ok=True)
                except Exception:
                    return "fault", "save"
            self.mode = "peer"
            return "mode", "peer"
        self.mode = "local" if value == "local" else "off"
        return "mode", self.mode

    def read(self):
        now = time.monotonic()
        if self.pending:
            data, self.pending = self.pending, None
            if data[0] == "fault":
                self._stop()
            return data
        if self.mode == "off" or now < self.due:
            return
        self.due = now + 1
        if self.mode == "scan":
            try:
                if now >= self.deadline:
                    self._stop()
                    return "fault", "timeout"
                self.due = now + 0.11
                self.preview = self.cam.read(block_ms=340)
                if self.preview is None:
                    return
                codes = self.preview.find_qrcodes()
                if codes:
                    self.target = None
                    try:
                        self.target = endpoint(codes[0].payload())
                    except Exception:
                        self._stop()
                        return "fault", "address"
                    self._stop()
                    return "target", "%s:%s" % self.target
                return "preview", ""
            except Exception:
                self._stop()
                return "fault", "camera"
        elif self.mode == "local":
            try:
                sample = self._local()
                if sample:
                    return "metrics", sample
            except Exception:
                self._stop()
                return "fault", "board"
        elif self.mode == "peer":
            import threading

            if self.thread and self.thread.is_alive():
                return
            self.thread = threading.Thread(
                target=self._fetch, args=(self.gen, self.target), daemon=True
            )
            self.thread.start()

    def media(self, key, w, h, zoom=False):
        if key == "@pair" and (w, h) == (320, 240) and self.preview is not None:
            return w, h, self.preview.to_bytes()
