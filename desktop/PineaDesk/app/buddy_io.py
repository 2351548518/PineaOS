"""Private event transport and bounded one-shot MAP replies for PineaDesk."""

import json
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import time

UI = Path("/var/lib/minicpm-go-ui")
STATE = Path("/run/pineadesk")
BUSY = Path("/maixapp/modelbest/run/busy")
GO = Path("/maixapp/apps/minicpm_go")
LIB = Path("/maixapp/apps/pinea_desk/libcamera_vo.so")
REPLY = Path("/opt/pineacam/minicpm-go/app/ambient_reply.py")
VOICE = REPLY.with_name("ambient_voice.py")
LIMIT = 120
LIVE_SECONDS = 300
CAPTION_CHARS = 160
CAPTION_BYTES = 1 + 4 * CAPTION_CHARS
CALL_POSES = frozenset(
    (
        "tilt",
        "angry",
        "wink",
        "wave",
        "heart",
        "dance",
        "stretch",
        "surprise",
        "shy",
        "highfive",
        "nod",
        "hug",
        "joy",
        "play",
        "nap",
        "eat",
        "talk",
        "blink",
    )
)
VIDEO_MAX = 131072
DATA = Path("/var/lib/minicpm-go")
QUIET = {"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "MALLOC_ARENA_MAX": "2"}


def read(path):
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 4096:
            return None
        with path.open("rb") as f:
            return json.loads(f.read(4097))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        return None


def save(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
            f.close()
            os.replace(tmp, path)
            if os.name == "posix":
                parent = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
                try:
                    os.fsync(parent)
                finally:
                    os.close(parent)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def trusted(file):
    if file.resolve() != file or not file.is_file():
        return False
    for path in (file, file.parent):
        info = path.stat()
        if info.st_uid or info.st_mode & 0o022:
            return False
    return True


class Budget:
    """One writer (the active desktop). Reserve before sending, even on failure."""

    def __init__(self, base=UI, clock=time.time):
        self.clock = clock
        self.path = base / "buddy-usage.json"
        data = read(self.path)
        self.history = None
        if data == {}:
            self.history = []
        elif (
            isinstance(data, list)
            and len(data) <= LIMIT
            and all(type(v) is int and 1600000000 <= v < 10000000000 for v in data)
            and data == sorted(data)
        ):
            self.history = data

    def remaining(self):
        if self.history is None:
            return 0
        now = int(self.clock())
        if self.history and self.history[0] + 3600 <= now:
            self.history = [n for n in self.history if n + 3600 > now]
        return LIMIT - len(self.history)

    def reserve(self, manual=False):
        if not self.remaining():
            return False
        now = int(self.clock())
        if now < 1600000000 or self.history and now - self.history[-1] < (0 if manual else 30):
            return False
        pending = self.history + [now]
        try:
            save(self.path, pending)
        except OSError:
            return False
        self.history = pending
        return True


class MediaBusy(FileExistsError):
    """Another client owns the shared media endpoint, not a sensor fault."""

    def __init__(self, path):
        super().__init__("Media in use")
        self.path = path


class MediaLease:
    """Publish an initialized PID without replacing an existing client.

    The private link pins our inode until release. Its Linux flock belongs to
    this open file description and disappears on exit, including a power cut.
    The public PID and three-field sidecar still match MiniCPM Go's protocol.
    """

    def __init__(self, path=BUSY, base=UI):
        self.path = path
        self.owner = base / ".buddy-media"
        self.pin = path.with_name("." + path.name + ".pineadesk31")
        self.token = self.hold = None

    @staticmethod
    def _lock(fd):
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    @staticmethod
    def _same(path, key):
        try:
            st = path.lstat()
        except FileNotFoundError:
            return False
        return stat.S_ISREG(st.st_mode) and [st.st_dev, st.st_ino] == key

    def token_at_path(self):
        st = self.path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > 20:
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(self.path, flags)
        try:
            if not os.path.samestat(st, os.fstat(fd)):
                return None
            raw = os.read(fd, 21)
        finally:
            os.close(fd)
        if len(raw) > 20 or not raw.isascii():
            return None
        return [st.st_dev, st.st_ino, raw.decode("ascii").strip()]

    def _legacy(self):
        # No private pin on older releases. Require the full original record
        # and positive proof of a vanished process. Never guess from file age.
        old = read(self.owner)
        if (
            not isinstance(old, list)
            or len(old) != 3
            or type(old[0]) is not int
            or type(old[1]) is not int
            or not isinstance(old[2], str)
            or not old[2].isascii()
            or not old[2].isdigit()
            or not 1 < int(old[2]) <= 4194304
            or not Path("/proc/self").exists()
        ):
            return
        if Path("/proc", old[2]).exists():
            return
        if (
            self.path.lstat().st_nlink == 1
            and self.token_at_path() == old
            and self._same(self.path, old[:2])
        ):
            self.path.unlink()
            if read(self.owner) == old:
                self.owner.unlink(missing_ok=True)

    def _retire(self, key, token, torn=False):
        if not self._same(self.pin, key):
            return
        if self._same(self.path, key):
            if not torn and token is not None and self.token_at_path() != token:
                return
            if self._same(self.path, key):
                self.path.unlink()
        if token is not None and read(self.owner) == token:
            self.owner.unlink(missing_ok=True)
        if self._same(self.pin, key):
            self.pin.unlink()

    def recover(self):
        if self.token is not None or os.name != "posix":
            return
        try:
            try:
                st = self.pin.lstat()
            except FileNotFoundError:
                self._legacy()
                return
            if (
                not stat.S_ISREG(st.st_mode)
                or st.st_nlink not in (1, 2)
                or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) != 0o600
            ):
                return
            fd = os.open(self.pin, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                self._lock(fd)
                if not os.path.samestat(st, os.fstat(fd)):
                    return
                # Even if both records were torn, only a matching hard link
                # of this unlocked private inode can retire the public name.
                key = [st.st_dev, st.st_ino]
                old = read(self.owner)
                token = old if isinstance(old, list) and len(old) == 3 and old[:2] == key else None
                # A torn PID may be empty or contain only erased bytes. Do
                # not treat a different well-formed PID as a torn record.
                torn = st.st_size <= 20 and not os.read(fd, 21).strip(b"\0\xff")
                self._retire(key, token, torn)
            finally:
                os.close(fd)
        except (OSError, ValueError):
            pass

    def acquire(self):
        if self.token is not None:
            raise MediaBusy(self.path)
        self.recover()
        if self.path.exists():
            raise MediaBusy(self.path)
        try:
            fd = os.open(self.pin, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            raise MediaBusy(self.path) from None
        self.hold = fd
        try:
            if os.name == "posix":
                self._lock(fd)
            st = os.fstat(fd)
            self.token = [st.st_dev, st.st_ino, str(os.getpid())]
            data = self.token[2].encode("ascii")
            if os.write(fd, data) != len(data):
                raise OSError("Short PID write")
            os.fsync(fd)
            if os.name != "posix":
                os.close(fd)
                self.hold = None
            save(self.owner, self.token)
            if not self._same(self.pin, self.token[:2]):
                raise MediaBusy(self.path)
            # link(2) has exclusive-create semantics. A competing foreground
            # can win while we are writing, but it cannot see a partial PID.
            try:
                os.link(self.pin, self.path)
            except FileExistsError:
                raise MediaBusy(self.path) from None
        except BaseException:
            self.release()
            raise

    def release(self):
        try:
            # Windows test fixtures cannot unlink open files. The target
            # always holds its lock through the final private unlink.
            if os.name != "posix" and self.hold is not None:
                os.close(self.hold)
                self.hold = None
            if self.token is not None:
                self._retire(self.token[:2], self.token)
        except (OSError, ValueError):
            pass
        finally:
            if self.hold is not None:
                os.close(self.hold)
            self.token = self.hold = None


class Camera:
    """One shared capture lease. Video JPEGs use a separate per-call sequence."""

    _scratch = None
    preview = None
    preview_id = preview_seq = 0
    preview_token = b""
    hand = ""
    hand_at = 0
    draining = False
    video_token = b""
    video_seq = 0
    video_at = video_start = 0
    latest = None

    def __init__(self, now):
        self.proc = self.sock = None
        self.lease = MediaLease()
        self.ready = False
        self.timeout = now + 9
        files = [LIB, GO / "ambient_sensor.py", GO / "pet_vision.py"]
        shared = [GO / "pinea_models.py", GO / "pinea_device.py"]
        if any(p.exists() or p.is_symlink() for p in shared):
            files.extend(shared)
        if not all(trusted(p) for p in files):
            raise ValueError("untrusted sensor")
        self.lease.acquire()
        try:
            self.sock, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
            with child:
                self.sock.setblocking(False)
                env = dict(
                    QUIET,
                    HOME="/root",
                    OPENBLAS_NUM_THREADS="1",
                    OMP_NUM_THREADS="1",
                    MALLOC_ARENA_MAX="1",
                    LD_LIBRARY_PATH="/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib",
                    LD_PRELOAD=str(LIB) + ":/opt/lib/libax_sys.so",
                )
                self.proc = subprocess.Popen(
                    [sys.executable, "-IBu", str(GO / "ambient_sensor.py"), str(child.fileno())],
                    cwd=GO,
                    env=env,
                    pass_fds=(child.fileno(),),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    os.setpriority(os.PRIO_PROCESS, self.proc.pid, 5)
                except OSError:
                    pass
        except BaseException:
            self.close()
            raise

    def set_preview(self, enabled):
        if not self.sock or not self.ready:
            return False
        if not enabled:
            self._scratch = None
        self.preview = None
        self.preview_seq = (self.preview_seq + 1) % 256
        token = b"P" + bytes([self.preview_seq]) if enabled else b""
        self.preview_token = b""
        try:
            self.sock.send(token or b"p")
        except BlockingIOError:
            return False
        self.preview_token = token
        return True

    def set_video(self, enabled, now):
        """Start only on a confirmed tap, discard any packet of a previous call."""
        if not self.ready or not self.sock or (enabled and not self.preview_token):
            return False
        self._scratch = None
        self.video_token = b""
        self.latest = None
        self.video_at = 0
        self.video_start = now
        self.hand = ""
        self.hand_at = 0
        self.video_seq = (self.video_seq + 1) % 256
        token = b"V" + bytes([self.video_seq]) if enabled else b"v"
        try:
            self.sock.send(token)
        except OSError:
            return False
        if enabled:
            self.video_token = b"J" + token[1:]
        return True

    def take_video(self):
        packet, self.latest = self.latest, None
        return packet

    def _packet(self):
        # A live preview polls far more often than frames arrive. recv(n)
        # allocates n bytes even on EAGAIN. Keep one scratch buffer only for
        # the active stream. Never let a mutable view escape poll().
        limit = VIDEO_MAX + 11 if self.video_token else 192 * 144 * 3 + 3
        if not hasattr(type(self.sock), "recv_into"):
            return self.sock.recv(limit)
        if self._scratch is None or len(self._scratch) != limit:
            self._scratch = memoryview(bytearray(limit))
        size = self.sock.recv_into(self._scratch)
        msg = self._scratch[:size]
        return bytes(msg) if size < 32 else msg

    def poll(self, now):
        if self.proc.poll() is not None:
            raise OSError("sensor stopped")
        # A drag can own input for longer than the heartbeat timeout. Keep
        # the live camera, but never replay queued gestures or stale previews.
        if now > self.timeout:
            self.draining = True
        for _ in range(6):
            # On the ordinary desktop there are only short event packets.
            try:
                msg = (
                    self._packet() if self.preview_token or self.video_token else self.sock.recv(32)
                )
            except BlockingIOError:
                self.draining = False
                if now > self.timeout:
                    raise OSError("sensor timeout")
                return
            self.timeout = now + 7
            if msg == b"ready":
                self.ready = True
            elif not self.ready or not msg or msg == b"error":
                raise OSError("sensor stopped")
            elif self.draining:
                continue
            elif msg[:1] == b"J":
                if (
                    msg[:2] != self.video_token
                    or not 14 <= len(msg) <= VIDEO_MAX + 10
                    or msg[10:12] != b"\xff\xd8"
                    or msg[-2:] != b"\xff\xd9"
                ):
                    continue
                stamp = struct.unpack_from("!d", msg, 2)[0]
                if not (
                    self.video_start <= stamp
                    and self.video_at < stamp
                    and -0.2 <= now - stamp <= 1.5
                ):
                    continue
                self.video_at = stamp
                self.latest = b"J" + msg[2:]
            elif msg[:1] == b"P":
                if len(msg) == 192 * 144 * 3 + 2 and msg[:2] == self.preview_token:
                    self.preview = bytes(msg[2:])
                    self.preview_id += 1
            elif msg[:1] == b"H":
                if msg[1:] in (
                    b"",
                    b"hand",
                    b"partial",
                    b"wave",
                    b"thumb",
                    b"palm",
                    b"ok",
                    b"point",
                    b"fist",
                    b"victory",
                ):
                    self.hand = msg[1:].decode("ascii")
                    self.hand_at = now
            elif msg != b"alive" and len(msg) < 32:
                return msg.decode("ascii")

    def close(self):
        self._scratch = None
        self.video_token = b""
        self.latest = None
        self.preview = None
        self.preview_token = b""
        self.hand = ""
        if self.sock:
            self.sock.close()
        if self.proc:
            try:
                self.proc.wait(1.4 if self.ready else 2.2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
            self.proc = None
        self.lease.release()


def _helper(program, request, channel=None):
    """Send just one bounded request via an anonymous RAM file, never argv or disk."""
    if (
        program not in (VOICE, REPLY)
        or not trusted(program)
        or not trusted(REPLY.with_name("ambient_persona.py"))
    ):
        raise ValueError("companion helper unavailable")
    if channel is not None:
        if program != VOICE or request.get("mode") != "talk":
            raise ValueError("unexpected video transport")
        request = dict(request, video_fd=channel.fileno())
    payload = json.dumps(request, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n"
    if len(payload) > 90000:
        raise ValueError("oversized request")
    with os.fdopen(os.memfd_create("pet-request", os.MFD_CLOEXEC), "w+b") as fd:
        fd.write(payload)
        fd.seek(0)
        return subprocess.Popen(
            [
                "/usr/bin/setpriv",
                "--reuid=minicpm-go",
                "--regid=minicpm-go",
                "--groups=audio" if program == VOICE else "--clear-groups",
                "--no-new-privs",
                "--pdeathsig=KILL",
                sys.executable,
                "-IBu",
                str(program),
                "-",
            ],
            cwd=DATA,
            env=dict(QUIET, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1"),
            close_fds=True,
            pass_fds=(channel.fileno(),) if channel is not None else (),
            stdin=fd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )


class Reply:
    """A model can select one local animation. It cannot invoke tools."""

    pose = "joy"

    def __init__(self, request, now):
        self.until = now + (19 if request["event"] == "scene" else 11)
        self.proc = _helper(REPLY, request)

    def poll(self, now):
        code = self.proc.poll()
        if code is None:
            return None if now < self.until else ""
        if code:
            return ""
        line = self.proc.stdout.read(512).decode("utf8").strip()
        if line.startswith("{"):
            obj = json.loads(line)
            if not isinstance(obj, dict) or set(obj) != {"pose", "text"}:
                return ""
            if obj["pose"] not in (
                "tilt",
                "angry",
                "wink",
                "wave",
                "heart",
                "dance",
                "stretch",
                "surprise",
                "shy",
                "highfive",
                "nod",
                "hug",
                "joy",
                "play",
                "nap",
                "eat",
            ):
                return ""
            self.pose = obj["pose"]
            line = obj["text"]
            if not isinstance(line, str):
                return ""
        return line if 2 <= len(line) <= 20 and line.isprintable() else ""

    def close(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdout.close()


NETWORK = Path("/run/pinea-network")
VOICE_ERRORS = {
    "voice_auth": "MAP 鉴权失败，请检查 Key",
    "voice_quota": "请检查 MAP 账户额度",
    "voice_limit": "MAP 请求受限，请稍后重试",
    "voice_cert": "证书校验失败，请检查系统时间",
    "voice_tls": "MAP 安全连接失败",
    "voice_dns": "MAP 域名解析失败，请检查 DNS",
    "voice_timeout": "连接超时，请在设置中检测网络",
    "voice_network": "连接失败，请在设置中检测网络",
    "voice_queue": "已连 MAP，等待语音模型超时",
    "voice_device": "音频设备暂时不可用",
    "voice_stalled": "等待语音回复超时，请检查网络",
    "voice_dropped": "语音中断，请检查网络后重试",
}


def voice_notice(code):
    """Recent link hints apply only if MAP never accepted the connection."""
    fallback = VOICE_ERRORS[code]
    if code not in ("voice_network", "voice_timeout", "voice_dns"):
        return fallback
    try:
        with (NETWORK / "status").open("rb") as f:
            raw = f.read(4097)
        if len(raw) > 4096:
            return fallback
        fields = dict(line.split("=", 1) for line in raw.decode("utf8").splitlines() if "=" in line)
        if not 0 <= time.time() - float(fields["updated"]) <= 90:
            return fallback
    except (KeyError, ValueError, OSError):
        return fallback
    finally:
        # Read first. A new probe replaces the previous state with 'checking'.
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
                probe.setblocking(False)
                probe.sendto(b"check", str(NETWORK / "check.sock"))
        except (AttributeError, OSError):
            pass
    state = fields.get("state")
    if code == "voice_dns" and state not in ("no_wifi", "no_ip", "no_route", "gateway"):
        return fallback
    return {
        "no_wifi": "Wi-Fi 未连接，请检查热点",
        "no_ip": "未获取地址，请重新连接 Wi-Fi",
        "no_route": "没有外网路由，请检查热点共享",
        "gateway": "热点网关不可达，请重连 Wi-Fi",
        "dns": VOICE_ERRORS["voice_dns"],
        "tcp": "无法连接 MAP，请检查热点外网",
        "tls": VOICE_ERRORS["voice_tls"],
    }.get(state, fallback)


class Voice:
    """TTS holds its own lease. O5 shares the confirmed foreground Camera lease."""

    mic_sample = connected_at = None
    video_closed_at = None
    cut_status = ""
    cut_until = 0.0

    def __init__(self, mode, skin, text, now):
        if mode not in ("say", "talk"):
            raise ValueError("unknown operation")
        self.lease = MediaLease() if mode == "say" else None
        self.proc = self.video = None
        if self.lease:
            self.lease.acquire()
        # Startup includes queue and handshake. A connected call owns a
        # separate 300 s deadline, so none of its time is spent connecting.
        self.until = now + (LIVE_SECONDS + 50 if mode == "talk" else 30)
        self.pose = ""
        self.caption_barrier = 0.0
        self.tail = b""
        self.status = "connecting"
        try:
            request = dict(mode=mode, skin=skin)
            if mode == "say":
                request["text"] = text
                self.proc = _helper(VOICE, request)
            else:
                self.video, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
                with child:
                    self.video.setblocking(False)
                    self.video.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 192 * 1024)
                    self.proc = _helper(VOICE, request, child)
            os.set_blocking(self.proc.stdout.fileno(), False)
        except BaseException:
            self.close()
            raise

    def submit(self, packet):
        if self.video is None or packet[:1] != b"J" or len(packet) > VIDEO_MAX + 9:
            raise ValueError("invalid video packet")
        if self.video_closed_at is not None:
            return
        try:
            self.video.send(packet)
        except BlockingIOError:
            pass  # Do not accumulate a backlog of camera images.
        except (BrokenPipeError, ConnectionResetError):
            # The child closes the media socket before flushing its terminal
            # error code on stdout. Give it time without blocking the UI.
            self.video_closed_at = time.monotonic()

    def interrupt(self):
        if self.video is None:
            return False
        self.pose = ""
        try:
            if self.video.send(b"I") != 1:
                return False
        except OSError:
            return False
        # Older snapshots may still be in the reverse socket queue. Ignore
        # those until the worker has flushed the speaker and sent C.
        self.caption_barrier = time.monotonic() + 1.5
        return True

    def take_caption(self):
        """Drain the return socket once. Keep only the latest level and caption."""
        if self.video is None:
            return None
        latest = None
        for _ in range(64):
            try:
                raw = self.video.recv(CAPTION_BYTES + 1)
            except OSError:
                break  # includes EAGAIN and the final peer close
            if not raw:
                break
            if raw[:1] == b"M":
                # Input activity is independent of playback. In particular,
                # clearing a caption after an interruption never mutes the mic.
                if len(raw) == 3 and raw[1] <= 100 and raw[2] < 16:
                    self.mic_at = time.monotonic()
                    self.mic_sample = (raw[1], raw[2])
                continue
            if raw == b"C":
                self.caption_barrier = 0.0
                latest = ("pet", "")
                continue
            if len(raw) > CAPTION_BYTES or raw[:1] not in (b"P", b"U"):
                continue
            if self.caption_barrier and time.monotonic() < self.caption_barrier:
                continue
            try:
                text = raw[1:].decode("utf8")
            except UnicodeDecodeError:
                continue
            if len(text) > CAPTION_CHARS:
                continue
            # Treat model output strictly as one line of display text.
            text = "".join(c if c.isprintable() else " " for c in text).strip()
            if text:
                latest = ("pet" if raw[:1] == b"P" else "user", text)
        return latest

    def mic_status(self, now):
        """None while opening, -1 on stale data. Zero means valid quiet input."""
        if self.mic_sample is None:
            if self.connected_at is None or now - self.connected_at < 1.0:
                return None
            return (-1, 0)
        if now - self.mic_at >= 1.0:
            return (-1, 0)
        return self.mic_sample

    def take_pose(self):
        value, self.pose = self.pose, ""
        return value

    def poll(self, now):
        if now >= self.until:
            return "error"
        code = self.proc.poll()
        try:
            data = os.read(self.proc.stdout.fileno(), 512)
        except BlockingIOError:
            data = b""
        if data:
            lines = (self.tail + data).split(b"\n")
            self.tail = lines.pop()
            if len(self.tail) > 64:
                return "error"
            for raw in lines:
                status = raw.decode("ascii").strip()
                if status.startswith("pose:"):
                    if self.video is not None and status[5:] in CALL_POSES:
                        self.pose = status[5:]
                    continue
                if status not in VOICE_ERRORS and status not in (
                    "connecting",
                    "speaking",
                    "listening",
                    "done",
                    "error",
                    "interrupted_auto",
                    "camera_error",
                    "service_error",
                    "interrupted",
                    "session_timeout",
                ):
                    return "error"
                if status in ("interrupted", "interrupted_auto"):
                    # "listening" can arrive in the very same read. Preserve
                    # why playback stopped without delaying a new answer.
                    self.cut_status = status
                    self.cut_until = now + 1.5
                    self.pose = ""
                    status = "interrupted"
                elif status == "speaking":
                    self.cut_until = 0.0
                if status in ("listening", "speaking") and self.connected_at is None:
                    self.connected_at = now
                self.status = status
        if self.status in VOICE_ERRORS or self.status in (
            "camera_error",
            "service_error",
            "session_timeout",
        ):
            return self.status
        if code is not None:
            return "error" if code else "done"
        if self.video_closed_at is not None and now - self.video_closed_at > 0.4:
            return "service_error"
        return self.status

    def close(self):
        self.mic_sample = None
        self.connected_at = None
        self.cut_status = ""
        self.cut_until = 0.0
        try:
            if self.video is not None:
                self.video.close()
                self.video = None
            if self.proc is not None:
                if self.proc.poll() is None:
                    self.proc.terminate()
                    try:
                        self.proc.wait(timeout=0.4)
                    except subprocess.TimeoutExpired:
                        self.proc.kill()
                        self.proc.wait()
                self.proc.stdout.close()
                self.proc = None
        finally:
            if self.lease:
                self.lease.release()
