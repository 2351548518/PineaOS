"""Audio/video transport for the native client. No display or input device access.

A private socketpair exchanges snapshots and narrowly typed control messages.
Neither captions nor service responses are evaluated as desktop commands.
"""

import os
from pathlib import Path
import signal
import socket
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))


from pinea_models import REMOTE


class Port:
    def __init__(self, sock, owner):
        self.sock = sock
        self.owner = owner
        self.sock.settimeout(0.15)

    def send(self, *fields):
        data = "\t".join(
            str(x).replace("\t", " ").replace("\n", " ").replace("\r", " ") for x in fields
        ).encode("utf8")
        if len(data) > 15000:
            raise ValueError("信息过长，未执行")
        try:
            self.sock.send(data)
        except socket.timeout:
            # A slow renderer may skip levels, never a confirmation or action.
            if fields[0] != "S":
                raise

    def read(self, delay=0.13, *, final_ack=False):
        if self.owner != os.getppid() and not final_ack:
            return "quit"
        self.sock.settimeout(delay)
        try:
            return self.sock.recv(32).decode("ascii") or "quit"
        except socket.timeout:
            return ""
        except OSError:
            return "quit"

    def wait(self, command, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            # The foreground exits immediately after a successful switch.
            # Consume its queued acknowledgment before checking parent death.
            msg = self.read(final_ack=command == "accepted")
            if msg:
                return msg == command
            if self.owner != os.getppid():
                return False
        return False


def selected(sid, state, key=False):
    if not sid or not sid.isascii() or not sid.isdecimal() or str(state["session"]["id"]) != sid:
        raise ValueError("会话已变更，请返回对话重新开始")
    if key and state.get("key") != "yes":
        raise ValueError("请先配置个人 Key")


def review(port, title, text):
    # Reject invisible transport characters, never change the approved goal.
    if not text or not text.isprintable() or len(text.encode("utf8")) > 11980:
        raise ValueError("语音任务内容无效，未执行")
    port.send("R", title, text)
    if not port.wait("approve", 120):
        port.send("D")
        return False
    return True


def handoff(port, sid, item):
    import harness as h
    import background

    origin, target, preset, stamp, *chain = item
    if sid != origin or not 0 <= time.monotonic() - stamp <= 8:
        raise ValueError("交接已失效，请重新发起")

    def check(mode):
        selected(sid, h.call("timeline", op="probe"))
        if mode not in ("ask", "full") or h.execution_mode(sid) != mode:
            raise ValueError("执行权限已改变，未执行")
        if background.remaining():
            raise ValueError("请先结束后台语音")

    if len(chain) == 2 and not target and not preset:
        if chain[0] == "workspace":
            name, args, mode = chain[1]
            check(mode)
            args = dict(args)
            title, body = h.voice_workspace_review(name, args)
            if not review(port, "核对" + title, body):
                return
            check(mode)
            # Keep the original restricted voice token, confirmation policy
            # and service-side checks. This receipt never authorizes a goal.
            result = h.Harness(sid, foreground=True).invoke("reviewed", name, args)
            if result.get("error"):
                raise ValueError(str(result["error"])[:48])
            port.send("D")
            return
        if chain[0] == "agent":
            text, mode, verify, asr = chain[1]
            check(mode)
            if not text or not text.isprintable() or len(text.encode()) > 11980:
                raise ValueError("语音任务内容无效，未执行")
            if verify or mode == "ask":
                if not review(port, "确认语音任务" if asr else "核对 O5 转述后执行", text):
                    return
                check(mode)
            key = os.urandom(16).hex()
            try:
                job = h.call(
                    "agent", op="local", text="agent-goal " + text, _sid=sid, request_id=key
                )
            except OSError:
                job = h.call("agent", op="lookup", _sid=sid, request_id=key)
            if not str(job.get("id", "")).isdecimal():
                raise ValueError("任务回执异常，请在任务页核对")
            port.send("D")
            return
        import sequence
        import run_receipt

        steps, mode = chain
        check(mode)
        steps = h.check_sequence(steps, sid, h.call)
        if mode == "ask":
            if not review(port, "确认连续操作", sequence.describe_sequence(steps)):
                return
            check(mode)
            h.check_sequence(steps, sid, h.call)

        class Sink:
            def run_sequence(self, plan, tag):
                wire = tag + "|" + ",".join(plan)
                if len(wire.encode("ascii")) > 128:
                    raise ValueError("连续操作超长，未执行")
                port.send("Q", wire)

        run_receipt.dispatch(Sink(), steps, sid)
        return
    if chain or bool(target) == bool(preset):
        raise ValueError("操作无效，未执行")
    check("full")
    if preset:
        from gestures import PRESETS

        if preset not in ("mode", "axis", "swipe"):
            raise ValueError("操作不支持")
        _, target, steps = PRESETS[preset]
    if target not in h._catalog(h.call, sid):
        raise ValueError("应用不可用")
    if not preset:
        port.send("O", target)
        return
    background.start_gesture(target, steps)
    delivered = False
    try:
        port.send("O", target)
        delivered = port.wait("accepted", 3)
    finally:
        if not delivered:
            background.stop_session(background.GESTURE)


def background_call(port, mode, sid):
    import background

    remaining = background.remaining()
    if not remaining:
        port.send("P")
        if not port.wait("begin", 120):
            port.send("D")
            return
        from harness import call

        selected(sid, call("timeline", op="probe"), key=True)
        background.start_talk(sid)
        port.send("H")
        return
    last = None
    while remaining:
        if remaining != last:
            port.send("B", remaining)
            last = remaining
        cmd = port.read(0.25)
        if cmd == "quit":
            return  # the independent, bounded service keeps its own lease
        if cmd == "end-bg":
            background.stop_session(background.ENGINE)
            if background.remaining():
                raise ValueError("后台通话仍在运行，请再次检查")
            break
        remaining = background.remaining()
    port.send("D")


class Meter:
    """Sample a tiny subset of live PCM. No samples cross the socket."""

    def __init__(self, engine):
        self.on_packet = engine.heard
        self.at = -10.0
        self.level = 0

    def packet(self, data):
        self.on_packet(data)  # preserve voice admission and echo suppression
        samples = memoryview(data).cast("h")[::8]
        peak = max(samples, default=0) - min(samples, default=0)
        self.level = min(10, max(0, peak.bit_length() - 5))
        self.at = time.monotonic()

    def read(self, muted):
        if muted:
            return 0
        return self.level if time.monotonic() - self.at < 0.35 else -1


def foreground(port, mode, sid):
    import background
    import live

    if background.remaining():
        raise ValueError("请先结束后台语音")
    selected(sid, live.call("timeline", op="probe"), key=True)
    if mode == "video":
        # The native page is shown before this process exists. Require its
        # matching single-use control message as well as the selected session.
        if not port.wait("begin", 120):
            port.send("D")
            return
    # Unlike the old in-process client, the desktop is our grandparent.
    # A short grace period lets its pet release the device; never remove locks.
    until = time.monotonic() + 1.45
    while live.BUSY.exists() and time.monotonic() < until:
        if port.read(0.04) == "quit":
            return
    engine = live.Live()
    engine.expected_sid = sid
    meter = Meter(engine)
    engine.heard = meter.packet
    start = time.monotonic()
    last = None
    try:
        engine.start(mode)
        while engine.active:
            state = (
                int(time.monotonic() - start),
                meter.read(engine.muted),
                int(engine.muted),
                engine.status[:40],
                engine.draft[-240:],
                engine.agent_status[:60],
            )
            if state != last:
                port.send("S", *state)
                last = state
            cmd = port.read()
            if cmd == "quit":
                return
            if cmd == "mute":
                engine.muted = not engine.muted
            elif cmd == "interrupt":
                engine.interrupt()
        if engine.error:
            raise ValueError(engine.error)
        item = engine.take_handoff()
        if item:
            handoff(port, sid, item)
        else:
            port.send("D")
    finally:
        if engine.active:
            engine.stop(wait=True)


def playback(port, task, sid):
    import stat
    import subprocess
    import background
    import harness
    from live import resources

    if not (task.isascii() and task.isdecimal() and len(task) <= 18):
        raise ValueError("任务编号无效")
    selected(sid, harness.call("timeline", op="probe"))
    info = harness.call("tasks", op="get", id=task, _sid=sid)
    if (
        str(info.get("id")) != task
        or str(info.get("sid", sid)) != sid
        or info.get("state") != "done"
        or info.get("model") != REMOTE["synthesis"]
    ):
        raise ValueError("此任务没有可播放的语音")
    if background.remaining():
        raise ValueError("请先结束后台语音")
    path = harness.DATA / ("audio-" + task + ".wav")
    with (
        resources(),
        os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as audio,
    ):
        if not stat.S_ISREG(os.fstat(audio.fileno()).st_mode):
            raise ValueError("无法读取音频文件")
        player = subprocess.Popen(
            ["aplay", "-q", "-D", "plughw:0,1", "--period-time=20000", "--buffer-time=100000"],
            stdin=audio,
        )
        start = time.monotonic()
        last = None
        try:
            while player.poll() is None:
                elapsed = int(time.monotonic() - start)
                if elapsed != last:
                    port.send("W", elapsed)
                    last = elapsed
                if port.read() == "quit":
                    return
            if player.returncode:
                raise ValueError("播放失败，请检查音频设备")
            port.send("D")
        finally:
            if player.poll() is None:
                player.terminate()
                try:
                    player.wait(1)
                except subprocess.TimeoutExpired:
                    player.kill()
                    player.wait()


def main(args):
    if args == ["collect"]:
        from harness import call
        from run_receipt import collect

        collect(call)
        return
    mode, sid, owner = args
    with socket.socket(fileno=os.dup(0)) as sock:
        # Players, recorders and transient systemd helpers must not inherit
        # the control channel as their standard input.
        with open(os.devnull, "rb") as empty:
            os.dup2(empty.fileno(), 0)
        port = Port(sock, int(owner))
        if os.getppid() != port.owner:
            return
        try:
            if mode in ("background", "start-bg"):
                background_call(port, mode, sid)
            elif mode.startswith("play:"):
                playback(port, mode[5:], sid)
            elif mode in ("voice", "video", "casual"):
                foreground(port, mode, sid)
            else:
                raise ValueError("语音模式不支持")
        except ValueError as exc:
            port.send("E", str(exc)[:48])
        except Exception:
            port.send("E", "语音服务暂时不可用，请返回后重试")


if __name__ == "__main__":

    def terminate(*_):
        raise SystemExit

    signal.signal(signal.SIGTERM, terminate)
    main(sys.argv[1:])
