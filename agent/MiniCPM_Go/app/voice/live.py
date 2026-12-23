"""Foreground duplex session. Only explicit UI actions instantiate DeviceMedia."""

import asyncio
import base64
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager, suppress
import errno
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import threading
import time

from harness import Harness, VoiceAgent, call, context, SCHEMA, voice52, voice_gate
from harness import (
    execution_mode,
    voice_workspace_action,
    voice_workspace_review,
    workspace_verbatim,
)
import protocol as wire

BUSY = Path("/maixapp/modelbest/run/busy")


DESK_MEDIA = Path("/var/lib/minicpm-go-ui/.buddy-media")
NETWORK = Path("/run/pinea-network")


def transient_open(exc):
    if (
        isinstance(exc, ssl.SSLError)
        or isinstance(exc.__cause__, ssl.SSLError)
        or getattr(exc, "response", None) is not None
    ):
        return False
    if isinstance(exc, socket.gaierror):
        return exc.errno == socket.EAI_AGAIN
    return isinstance(exc, (TimeoutError, ConnectionRefusedError)) or exc.errno in (
        errno.EHOSTUNREACH,
        errno.ENETUNREACH,
    )


@asynccontextmanager
async def initial_socket(connect, seconds):
    """Retry a transient DNS/TCP failure once, never an established conversation."""
    async with AsyncExitStack() as sockets:
        async with asyncio.timeout(seconds):
            first = None
            try:
                async with asyncio.timeout(seconds * 0.55):
                    first = connect()
                    ws = await sockets.enter_async_context(first)
            except OSError as exc:
                # websockets sets connection before it sends the HTTP upgrade.
                if getattr(first, "connection", None) is not None or not transient_open(exc):
                    raise
                await asyncio.sleep(2)
                ws = await sockets.enter_async_context(connect())
        # Both deadlines and the retry scope end before session.init or media.
        yield ws


def network_hint(dns=False):
    """Advisory only. No DNS or waits here, no automatic retry of a voice turn."""
    try:
        with (NETWORK / "status").open("rb") as f:
            raw = f.read(4097)
        if len(raw) > 4096:
            return ""
        fields = dict(line.split("=", 1) for line in raw.decode("utf8").splitlines() if "=" in line)
        if not 0 <= time.time() - float(fields["updated"]) <= 90:
            return ""
    except (KeyError, ValueError, OSError):
        return ""
    finally:
        # Read first. A new probe replaces the previous state with 'checking'.
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as probe:
                probe.setblocking(False)
                probe.sendto(b"check", str(NETWORK / "check.sock"))
        except (AttributeError, OSError):
            pass
    state = fields.get("state")
    if dns and state not in ("no_wifi", "no_ip", "no_route", "gateway"):
        return ""
    return {
        "no_wifi": "Wi-Fi 未连接，请检查热点",
        "no_ip": "未获取网络地址，请重新连接 Wi-Fi",
        "no_route": "没有外网路由，请检查热点共享",
        "gateway": "热点网关不可达，请重连 Wi-Fi",
        "dns": "MAP 域名解析失败，请检查 DNS",
        "tcp": "无法连接 MAP，请检查热点外网",
        "tls": "MAP 安全连接失败，请检查系统时间",
    }.get(state, "")


class SessionError(ValueError):
    """Trusted, local reason for stopping an unbound or stale call."""


async def check_session(sid):
    # Probe the active session, never a caller-selected one. Older services
    # ignore op and return the full timeline, with the same session/key fields.
    try:
        state = await asyncio.to_thread(call, "timeline", op="probe")
        current = str(state["session"]["id"])
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise SessionError("无法核验本机会话，语音已停止") from exc
    if current != sid:
        raise SessionError("已切换会话，请重新开始语音")
    if state.get("key") == "no":
        raise SessionError("请先配置个人 Key")


def voice_failure(exc, phase):
    """Keep transport, server queue and local audio failures distinct."""
    if isinstance(exc, SessionError):
        return str(exc)
    if phase == "connect":
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if type(status) is int and 100 <= status <= 599:
            if status in (401, 403):
                return "MAP 鉴权失败，请检查 Key 和权限"
            if status == 402:
                return "请检查 MAP 账户额度"
            if status == 429:
                return "MAP 请求受限，请稍后重试"
            return f"语音服务拒绝连接 · HTTP {status}"
        if isinstance(exc, ssl.SSLCertVerificationError):
            return "MAP 证书校验失败，请检查系统时间"
        if isinstance(exc, ssl.SSLError):
            return "MAP 安全连接失败，请检查网络"
        if isinstance(exc, FileNotFoundError):
            return "请先配置个人 Key"
        if isinstance(exc, OSError):
            if isinstance(exc, socket.gaierror):
                return network_hint(dns=True) or "MAP 域名解析失败，请检查 DNS"
            hint = network_hint()
            if hint:
                return hint
            if isinstance(exc, TimeoutError):
                return "语音连接超时，请在设置中检测网络"
            return "无法连接语音服务，请在设置中检测网络"
        return "MAP 语音握手失败，请重试"
    if phase == "session":
        if isinstance(exc, TimeoutError):
            return "已连接 MAP，等待语音模型超时"
        return "MAP 语音会话未建立，请稍后重试"
    if phase == "media" and isinstance(exc, (TimeoutError, OSError)):
        return "音视频设备不可用，请检查占用"
    if phase == "talk" and isinstance(exc, TimeoutError):
        return "等待语音回复超时，请检查网络"
    if isinstance(exc, (asyncio.IncompleteReadError, BrokenPipeError)):
        return "音频设备不可用，请检查占用"
    if isinstance(exc, (ValueError, RuntimeError)):
        return str(exc)[:36]
    if phase == "talk" and (
        isinstance(exc, ConnectionError) or type(exc).__module__.startswith("websockets.")
    ):
        return "语音连接中断，请检查网络后重试"
    return "语音中断 · " + type(exc).__name__


def desktop_releasing():
    # A warm client can become interactive before its parent finishes closing
    # the sensor. Never wait for or remove a different owner's media lock.
    try:
        if DESK_MEDIA.is_symlink() or DESK_MEDIA.stat().st_size > 128:
            return False
        token = json.loads(DESK_MEDIA.read_bytes())
        st = BUSY.lstat()
        return (
            not BUSY.is_symlink()
            and st.st_size <= 20
            and BUSY.is_file()
            and token == [st.st_dev, st.st_ino, str(os.getppid())]
            and BUSY.read_text("ascii").strip() == token[-1]
        )
    except (OSError, ValueError, RecursionError):
        return False


@contextmanager
def resources():
    pid = str(os.getpid())
    deadline = time.monotonic() + 1.5
    while True:
        try:
            with BUSY.open("x") as f:
                f.write(pid)
            break
        except FileExistsError:
            if time.monotonic() >= deadline or (not desktop_releasing() and BUSY.exists()):
                raise ValueError("音视频设备忙，请稍后重试") from None
            time.sleep(0.025)
    try:
        yield
    finally:
        if BUSY.exists() and BUSY.read_text().strip() == pid:
            BUSY.unlink(missing_ok=True)


def decode_audio(data):
    raw = base64.b64decode(data, validate=True)
    core = voice52()
    if core:
        return core.pcm(2, raw)
    import numpy as np

    samples = np.frombuffer(raw, "<f4")
    if not np.isfinite(samples).all():
        raise ValueError("语音数据无效")
    return (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()


def encode_pcm(data):
    core = voice52()
    if core:
        return core.pcm(1, data)
    import numpy as np

    return (np.frombuffer(data, "<i2").astype("<f4") / 32768).tobytes()


async def terminate(proc):
    if proc and proc.returncode is None:
        with suppress(ProcessLookupError):
            proc.kill()
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(proc.wait(), 1)


class DeviceMedia:
    def __init__(self):
        self.leases = ()
        self.mic = self.speaker = self.camera = None
        self.echo_until = 0
        self.duplex = None

    async def open(self, video=False):
        from pinea_device import acquire

        resources = ("microphone", "speaker") + (("camera",) if video else ())
        self.leases = acquire(*resources)
        try:
            await self._start_media(video)
        except BaseException:
            await self.close()
            raise

    async def _start_media(self, video):
        if video:
            from maix import camera

            self.camera = camera.Camera(640, 480)
        try:
            from duplex import Duplex

            self.duplex = Duplex()
            return
        except (OSError, ImportError, AttributeError):
            # Old firmware can lack ALSA/Speex libraries. Keep the previous
            # echo gate on that path only.
            pass
        self.mic = await asyncio.create_subprocess_exec(
            "arecord",
            "-q",
            "-D",
            "hw:0,0",
            "-f",
            "S16_LE",
            "-c",
            "2",
            "-r",
            "16000",
            "-t",
            "raw",
            "--period-size=1600",
            "--buffer-size=6400",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=32768,
        )

    async def sample(self, live):
        units = []
        for _ in range(10):
            if self.duplex:
                data = await self.duplex.read()
            else:
                raw = await asyncio.wait_for(self.mic.stdout.readexactly(12800), 3)
                core = voice52()
                if core:
                    data = core.pcm(3, raw)
                else:
                    from media_diag import decode_capture

                    data = decode_capture(raw)
            silent = live.muted or (not self.duplex and time.monotonic() < self.echo_until + 0.25)
            if not silent and hasattr(live, "heard"):
                live.heard(data)
            units.append(bytes(3200) if silent else data)
        frame = None
        if self.camera is not None:
            frame = wire.encode(self.camera.read().to_jpeg(80).to_bytes())
        return encode_pcm(bytes(32000) if live.muted else b"".join(units)), frame

    async def play(self, pcm):
        if self.duplex:
            return await self.duplex.write(pcm)
        if not self.speaker:
            self.speaker = await asyncio.create_subprocess_exec(
                "aplay",
                "-q",
                "-D",
                "plughw:0,1",
                "-f",
                "S16_LE",
                "-c",
                "1",
                "-r",
                "24000",
                "-t",
                "raw",
                "--period-size=1200",
                "--buffer-size=4800",
                stdin=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        self.echo_until = max(time.monotonic(), self.echo_until) + len(pcm) / 48000
        self.speaker.stdin.write(pcm)
        await asyncio.wait_for(self.speaker.stdin.drain(), 3)

    async def silence(self):
        if self.duplex:
            return self.duplex.silence()
        await terminate(self.speaker)
        self.speaker = None
        self.echo_until = 0

    async def close(self):
        from pinea_device import release

        try:
            if self.duplex:
                self.duplex.close()
                self.duplex = None
            await terminate(self.mic)
            self.mic = None
            await self.silence()
        finally:
            try:
                if self.camera is not None:
                    self.camera.close()
                    self.camera = None
            finally:
                release(self.leases)
                self.leases = ()


class Live:
    def __init__(self):
        self.thread = None
        self.expected_sid = None
        self.background = False
        self.loop = self.task = None
        self.active = self.muted = self.drop = self.video = self.casual = False
        self.status = self.draft = self.error = ""
        self.stopping = False
        self.media = None
        self._flush = None
        self._handoff = None
        self.agent_status = ""
        self._voice_at = -100.0
        self._spoken_frames = 0

    def take_handoff(self):
        # Only the UI can switch apps, after the media lease is released.
        if self.active:
            return None
        item, self._handoff = self._handoff, None
        return item if not self.stopping and not self.background else None

    def heard(self, data):
        if self.background or self.casual or self.muted or self.stopping:
            return
        core = voice52()
        if core:
            strong = core.strong(data)
        else:
            import numpy as np

            seq = np.frombuffer(data, "<i2").astype("f4")
            strong = bool(len(seq) and float(np.std(seq)) > 120)
        self._spoken_frames = self._spoken_frames + 1 if strong else 0
        if self._spoken_frames >= 2:
            self._voice_at = time.monotonic()

    def start(self, mode):
        if self.active:
            raise ValueError("正在通话")
        self.active = True
        self.video = mode == "video"
        self.casual = mode == "casual"
        self.status = "连接 MAP"
        self.draft = self.error = ""
        self.muted = self.drop = self.stopping = False
        self._flush = None
        self._handoff = None
        self.agent_status = ""
        self._voice_at = -100.0
        self._spoken_frames = 0
        self.thread = threading.Thread(target=self._thread, daemon=True)
        self.thread.start()

    def stop(self, wait=False):
        self.stopping = True
        self.muted = True
        self.status = "结束中"
        if self.loop and self.task:
            with suppress(RuntimeError):
                self.loop.call_soon_threadsafe(self.task.cancel)
        if wait and self.thread:
            self.thread.join(5)

    def interrupt(self):
        if self.active and self.loop and self.media and not self.drop:
            media, loop = self.media, self.loop
            # Remember the asynchronous device flush. Queued WebSocket frames
            # can otherwise yield the next reply before ALSA has been cleared.
            silence = media.silence()
            try:
                self._flush = asyncio.run_coroutine_threadsafe(silence, loop)
            except RuntimeError:
                silence.close()
                return
            self.drop = True
            self.draft = ""
            self.status = "请说话"

    def _thread(self):
        self.phase = "local"
        try:
            with resources():
                asyncio.run(self._run())
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            if not self.stopping:
                self.error = voice_failure(exc, self.phase)
        finally:
            self.loop = self.task = self.media = None
            self.draft = self.status = ""
            self.active = False

    async def _run(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        if self.stopping:
            return
        state = call("timeline")
        if self.expected_sid is not None and str(state["session"]["id"]) != self.expected_sid:
            raise SessionError("已切换会话，请重新开始语音")
        if state["key"] != "yes":
            raise ValueError("请先配置个人 Key")
        h = Harness(state["session"]["id"], foreground=not self.background)
        self.media = DeviceMedia()
        self.phase = "connect"
        async with initial_socket(lambda: wire.connect(self.casual, self.video), 14) as ws:
            self.phase = "local"
            tools = [
                v
                for k, v in SCHEMA.items()
                if not self.background
                or k not in ("go_plan", "go_sessions", "go_team", "go_sequence")
            ]
            if h.foreground and not self.casual:
                tools.extend(wire.foreground_tools())
            from agent_context import context as shared_context

            memory = shared_context(h.sid)
            self.phase = "session"
            await wire.handshake(
                ws,
                tools,
                context(state) + ("\n" + memory if memory else ""),
                self.notify,
                self.casual,
                before_init=lambda: check_session(h.sid),
            )
            await check_session(h.sid)
            try:
                self.phase = "media"
                await self.media.open(self.video)
                self.phase = "talk"
                if self.background:
                    h.record("voice", "后台语音已连接 · 3 分钟内自动停止")
                self.notify("请说话")
                await self.converse(ws, h, self.media)
            finally:
                await self.media.close()
                with suppress(Exception):
                    await ws.send('{"type":"session.close"}')

    def notify(self, message):
        self.status = message

    async def converse(self, ws, h, media):
        delivered = -100.0
        spoken_id = None
        agent = (
            VoiceAgent(h.sid) if h.foreground and not self.casual and not self.background else None
        )
        poll = asyncio.Event()

        async def observe():
            # A single coalescing reader. A slow HTTP probe must not stall the
            # one-second microphone cadence. Only the loop applies receipts.
            sequence = 0
            while True:
                await poll.wait()
                poll.clear()
                reports = []
                if agent and agent.job:
                    watch = agent.watch()
                    try:
                        row = await asyncio.to_thread(agent._get, watch)
                        if self.stopping or h.switched:
                            return
                        if watch == agent.watch():
                            report = agent.observation(watch, row)
                            self.agent_status = agent.status
                            if report:
                                reports.append(report)
                    except (ValueError, OSError, KeyError):
                        self.agent_status = "任务状态待核实"
                for jid, previous in list(h.jobs.items()):
                    try:
                        row = await asyncio.to_thread(h.read_job, jid)
                        report = h.job_update(jid, previous, row)
                        if report:
                            reports.append(report)
                    except (ValueError, OSError, KeyError):
                        self.agent_status = "任务状态待核实"
                for report in reports:
                    if self.stopping or h.switched:
                        return
                    sequence += 1
                    await ws.send(
                        json.dumps(
                            dict(
                                type="input.standalone_event",
                                content=report,
                                event_id=f"job_{sequence}",
                            ),
                            ensure_ascii=False,
                        )
                    )

        async def monitor():
            # A slow local read must not block mic samples or speaker playback.
            # At most one read is pending. No writes are delegated to the thread.
            while True:
                await asyncio.sleep(2)
                await check_session(h.sid)

        async def send():
            nonlocal delivered, spoken_id
            last = time.monotonic()
            n = 0
            while True:
                try:
                    pcm, frame = await media.sample(self)
                except TimeoutError:
                    raise RuntimeError("麦克风采集超时，请检查音频设备") from None
                if self.casual:
                    packet = {"type": "input.append", "input": {"audio": wire.encode(pcm)}}
                    if self.drop:
                        packet["input"]["force_listen"] = True
                else:
                    packet = wire.audio_packet(n, pcm)
                if self.video:
                    if not frame:
                        raise RuntimeError("画面暂时不可用")
                    packet["input"]["video_frames"] = [frame]
                edge = self._voice_at
                await ws.send(json.dumps(packet))
                if edge != delivered:
                    spoken_id = packet["input"].get("input_id")
                delivered = edge
                n += 1
                if n % 2 == 0 and (h.jobs or (agent and agent.job)):
                    poll.set()
                if time.monotonic() - last > 1800:
                    raise RuntimeError("通话已满 30 分钟，请按需重新开始")

        async def receive():
            transcript = None
            transcript_at = -100.0
            speaking_since = None
            calls = {}
            while True:
                e = json.loads(await asyncio.wait_for(ws.recv(), 35))
                t = e.get("type")
                if agent:
                    actual = wire.input_transcript(e)
                    if actual is not None:
                        if spoken_id and e.get("input_id") == spoken_id:
                            transcript, transcript_at = actual, delivered
                        continue
                # 4.5 also emits multiplexed output deltas. A listen decision
                # after speech marks the end of the previous utterance.
                if self.casual and t == "response.output.delta":
                    kind = e.get("kind")
                    t = {
                        "listen": "response.listen",
                        "text": "response.output_text.delta",
                        "audio": "response.output_audio.delta",
                    }.get(kind, t)
                    if t == "response.listen" and self.draft:
                        h.end_turn(self.draft)
                        self.draft = ""
                        self.notify("请说话")
                    if kind == "audio":
                        e["audio"] = e.get("audio") or e.get("audio_base64") or e.get("data")
                    if kind == "text":
                        e["text"] = e.get("text") or e.get("delta") or e.get("data")
                if t == "error":
                    raise RuntimeError("语音服务返回错误，请重试")
                if t == "session.closed":
                    if self.draft:
                        h.end_turn(self.draft)
                    return
                if t == "response.tool_call.done" and not self.casual:
                    cid = e.get("tool_call_id")
                    if not isinstance(cid, str) or not cid or len(cid) > 256:
                        continue
                    fingerprint = hashlib.sha256(
                        json.dumps([e.get("call"), e.get("error")], sort_keys=True).encode()
                    ).digest()
                    if cid in calls or self.drop or len(calls) >= 256:
                        previous = calls.get(cid)
                        if previous and previous[0] == fingerprint:
                            packet = previous[1]
                        else:
                            packet = wire.tool_result(
                                cid, {"error": "调用已中断、冲突或超限，未执行"}
                            )
                            if not previous and len(calls) < 256:
                                calls[cid] = (fingerprint, packet)
                        await ws.send(json.dumps(packet, ensure_ascii=False))
                        continue
                    self.notify("处理工具请求")
                    name = ""
                    try:
                        name, args = wire.parse_tool(e)
                        if self.background and name in (
                            "go_plan",
                            "go_sessions",
                            "go_team",
                            "go_sequence",
                        ):
                            raise ValueError("请在前台操作")
                        if agent and not wire.foreground_allowed(name, args):
                            raise ValueError("未开放此工具")
                        if self.stopping:
                            return
                        trusted = transcript if transcript_at == delivered else None
                        text = trusted if trusted is not None else args.get("utterance", "")
                        if not isinstance(text, str):
                            raise ValueError
                        route = agent.route(name, args, text, agent.waiting) if agent else None
                        workspace = agent and voice_workspace_action(name, args)
                        if (name in wire.VOICE_TOOLS or (agent and name == "go_heard")) and (
                            not agent
                            or set(args) != {"utterance"}
                            or not isinstance(args["utterance"], str)
                        ):
                            raise ValueError
                        action = (
                            route
                            or name in ("go_apps", "go_heard", "go_team", "go_note", "go_sequence")
                            or args.get("op", "list") not in ("list", "get", "read", "search")
                        )
                        gate = (
                            0
                            if self.background
                            else voice_gate(
                                action,
                                route or workspace or name == "go_heard",
                                self.muted,
                                route or workspace,
                                (route or workspace)
                                and (h.sequence_rejected or h.switched or h.effects),
                                agent,
                                time.monotonic(),
                                self._voice_at,
                                delivered,
                                agent.edge if agent else -100.0,
                            )
                        )
                        if gate == 1:
                            reply = {"error": "未检测到近期语音，请再说一次"}
                        elif gate == 2:
                            # A still-speaking user can add a condition or say “不要拍”.
                            # Never queue an incomplete tool for dispatch after silence.
                            reply = {
                                "error": "用户仍在说话，未执行。请等完整语音到达后再判断整句话。"
                            }
                        elif gate == 3:
                            reply = {"error": "本轮已有操作或否定，未再提交"}
                        elif gate:
                            reply = {"error": "这段语音已交给本机任务，未重复执行"}
                        elif workspace:
                            # A different FC name is not a second authorization
                            # for the same spoken turn or a pending question.
                            if agent.job or delivered <= agent.edge or cid in agent.calls:
                                raise ValueError("已处理或有任务等待中")
                            agent.edge = delivered
                            agent.calls[cid] = {"error": "这段语音已处理"}
                            args = dict(args, utterance=text)
                            mode = execution_mode(h.sid)
                            title, _ = voice_workspace_review(name, args)
                            if workspace_verbatim(name, args, trusted is not None, mode):
                                reply = h.invoke(cid, name, args, user_text=text)
                            else:
                                if self.stopping or self.muted:
                                    return
                                self.notify("请核对" + title)
                                self._handoff = (
                                    h.sid,
                                    None,
                                    None,
                                    time.monotonic(),
                                    "workspace",
                                    (name, args, mode),
                                )
                                reply = dict(state="review", message="等待板上核对，尚未执行")
                                with suppress(Exception):
                                    await asyncio.wait_for(
                                        ws.send(
                                            json.dumps(
                                                wire.tool_result(cid, reply), ensure_ascii=False
                                            )
                                        ),
                                        0.45,
                                    )
                                return
                        elif route:
                            try:
                                reply = agent.accept(
                                    cid, route, text, delivered, trusted is not None
                                )
                            except ValueError as exc:
                                reply = {"error": str(exc)[:100]}
                                h.sequence_rejected = True
                            except (KeyError, OSError):
                                reply = {"error": "任务回执不确定，请在任务页核对，不要再次提交"}
                            if reply.get("id"):
                                self.agent_status = (
                                    "任务 #"
                                    + reply["id"]
                                    + (" · 转述" if trusted is None else " · 已提交")
                                )
                            if agent.handoff and not self.stopping and not self.muted:
                                self.notify("正在交接任务")
                                self._handoff = (
                                    h.sid,
                                    None,
                                    None,
                                    time.monotonic(),
                                    "agent",
                                    agent.handoff,
                                )
                                with suppress(Exception):
                                    await asyncio.wait_for(
                                        ws.send(
                                            json.dumps(
                                                wire.tool_result(cid, reply), ensure_ascii=False
                                            )
                                        ),
                                        0.45,
                                    )
                                return
                        elif agent and name == "go_heard":
                            # Dictation is never a fallback launcher. In particular
                            # it must not enter Harness.invoke's v45 plan parser.
                            if text.strip() and text != h.utterance:
                                h.record("user", text)
                                h.utterance = text
                            reply = {"message": "请直接回答用户"}
                        else:
                            reply = h.invoke(cid, name, args, user_text=trusted)
                    except (ValueError, KeyError):
                        reply = {
                            "error": "参数无效，未执行。工具必须有 utterance 字段，请按用户完整原话填写。"
                        }
                    packet = wire.tool_result(cid, reply)
                    calls[cid] = (fingerprint, packet)
                    await ws.send(json.dumps(packet, ensure_ascii=False))
                    if h.switched:
                        raise RuntimeError("已切换会话，请重新开始语音")
                    self.notify("请说话")
                if t == "response.listen" and self.casual and e.get("transcript"):
                    h.record("user", e["transcript"])
                if t in (
                    "response.spoken.delta",
                    "response.output_audio.delta",
                    "response.output_text.delta",
                ):
                    if self.drop:
                        continue
                    if speaking_since is None:
                        speaking_since = time.monotonic()
                    self.draft += (
                        wire.spoken(e) if t == "response.spoken.delta" else e.get("text", "") or ""
                    )
                    audio = e.get("audio") or (
                        e.get("delta") if t == "response.output_audio.delta" else None
                    )
                    if audio and not self.drop:
                        self.notify("回答中")
                        try:
                            await media.play(decode_audio(audio))
                        except TimeoutError:
                            raise RuntimeError("语音播放超时，请检查音频设备") from None
                # O5 slot boundaries and non_spoken.end are not turn ends.
                # Flush queued audio only for a real return to listening with
                # near-end speech, never at the normal gaps between chunks.
                listening = t == "response.listen" or (
                    t == "response.spoken.end" and e.get("reason") == "listen"
                )
                cut = listening and speaking_since is not None and self._voice_at > speaking_since
                if cut and not self.drop:
                    await media.silence()
                if (
                    t == "response.done"
                    or (t == "response.spoken.end" and e.get("reason") == "turn_eos")
                    or (listening and (self.drop or cut or self.casual))
                ):
                    if self.drop and self._flush is not None:
                        await asyncio.wrap_future(self._flush)
                        self._flush = None
                    if self.drop or cut or self.draft or e.get("full_text") or not listening:
                        h.end_turn("" if self.drop or cut else e.get("full_text") or self.draft)
                    self.draft = ""
                    speaking_since = None
                    transcript = None
                    transcript_at = -100.0
                    self.drop = False
                    self.notify("请说话")

        tasks = [asyncio.create_task(t()) for t in (send, receive, monitor, observe)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
