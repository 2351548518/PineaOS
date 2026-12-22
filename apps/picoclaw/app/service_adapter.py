"""PicoClaw loopback client. The application never launches a command from chat."""

import asyncio, inspect, json, os, time, uuid
from pathlib import Path
from pinea_tools import Tool, safe

PROMPTS = (
    "请介绍你能帮我完成哪些任务。",
    "请用三句话解释什么是边缘计算。",
    "请介绍在嵌入式设备上减少内存占用的办法。",
)
BASE = Path("/root/.picoclaw")


def local_secret():
    import yaml

    path = BASE / ".security.yml"
    if (
        path.resolve() != path
        or path.stat().st_size > 65536
        or path.stat().st_uid
        or path.stat().st_mode & 0o022
    ):
        raise ValueError
    data = yaml.safe_load(path.read_bytes())
    for group in ("channels", "channel_list"):
        value = data.get(group, {}).get("pico", {}).get("token")
        if isinstance(value, str) and value and not any(ord(ch) < 32 for ch in value):
            return value
    raise ValueError


def packet(sid, question):
    return json.dumps(
        dict(
            type="message.send",
            id=str(uuid.uuid4()),
            session_id=sid,
            timestamp=int(time.time() * 1000),
            payload=dict(content=question),
        ),
        ensure_ascii=False,
    )


def update(message, last):
    evt = message.get("type")
    p = message.get("payload") or {}
    if evt == "error":
        raise ValueError
    if p.get("thought") or p.get("kind") in ("thought", "tool_calls") or p.get("tool_calls"):
        return last
    if evt == "message.create" or (
        evt == "message.update" and last and p.get("message_id") == last[0]
    ):
        if isinstance(p.get("content"), str):
            return (p.get("message_id"), p["content"][:3000])
    if evt == "message.delete" and last and p.get("message_id") == last[0]:
        return None
    return last


async def ask(question, sid, closed):
    import websockets

    params = inspect.signature(websockets.connect).parameters
    headers = "additional_headers" if "additional_headers" in params else "extra_headers"
    opts = {headers: {"Authorization": "Bearer " + local_secret()}}
    if "proxy" in params:
        opts["proxy"] = None
    url = "ws://127.0.0.1:18790/pico/ws?session_id=" + sid
    async with websockets.connect(
        url, open_timeout=4, close_timeout=1, max_size=131072, **opts
    ) as ws:
        await ws.send(packet(sid, question))
        end = time.monotonic() + 50
        last = None
        while not closed.is_set() and time.monotonic() < end:
            try:
                msg = await asyncio.wait_for(ws.recv(), 2.5)
            except asyncio.TimeoutError:
                if last and last[1]:
                    return last[1]
                continue
            event = json.loads(msg)
            if event.get("session_id", sid) != sid:
                continue
            last = update(event, last)
            if event.get("type") == "typing.stop" and last and last[1]:
                return last[1]
    raise TimeoutError


class ServiceAdapter(Tool):
    def __init__(self):
        super().__init__()
        self.sid = str(uuid.uuid4())
        self.history = []

    def home(self):
        conf = (BASE / ".security.yml").is_file()
        return self.show(
            "本机智能体",
            "127.0.0.1  ·  18790   /   " + ("已找到网关配置" if conf else "请先配置 PicoClaw 网关"),
            (
                "发消息",
                "输入英文或数字，发送前可预览",
                lambda: self.input("消息发给本机 PicoClaw 网关", self.propose),
            ),
            ("语音选题", "本地识别数字 1、2、3，需确认开麦", self.voice),
            ("常用问题", "中文快捷提问", self.prompts),
            ("会话历史", str(len(self.history)) + " 条，仅本次打开期间保留", self.recent),
            ("检查连接", "只检测本机端口，不发送消息", self.test),
            ("新会话", "清空本次本地记录", self.reset),
            kind="root",
        )

    def reset(self):
        self.history.clear()
        self.sid = str(uuid.uuid4())
        return self.home()

    def test(self):
        import socket

        try:
            with socket.create_connection(("127.0.0.1", 18790), timeout=0.4):
                pass
            return self.message("网关端口可用", "发送前仍需校验本机身份")
        except OSError:
            return self.message("网关尚未启动", "请先在板端配置并启动 PicoClaw")

    def prompts(self):
        return self.pages(
            "选择问题",
            "点选后确认发送",
            [
                (str(i + 1) + "  " + q[:20], q[20:], lambda p=q: self.propose(p))
                for i, q in enumerate(PROMPTS)
            ],
        )

    def voice(self):
        return self.confirm(
            "语音选择问题",
            "将打开麦克风约 5 秒，仅本机识别",
            ["说一，了解功能", "说二，解释边缘计算", "说三，学习内存优化"],
            lambda: self.work("请说一、二或三", self.listen),
        )

    def listen(self):
        from pinea_hal import npu

        with npu.compute("microphone"):
            return self._listen()

    def _listen(self):
        from pinea_hal import models
        from maix import nn

        r = nn.Speech(models.model_path("speech"))
        result = []
        try:
            if int(r.init(nn.SpeechDevice.DEVICE_MIC, "")) != 0:
                raise RuntimeError
            if int(r.digit(640, lambda text, n: result.append(str(text).strip()))) != 0:
                raise RuntimeError
            until = time.monotonic() + 5
            while not self.closed.is_set() and time.monotonic() < until and not result:
                r.run(1)
        finally:
            r.deinit()
        if result and result[0] in ("1", "2", "3"):
            return self.propose(PROMPTS[int(result[0]) - 1])
        return self.message("未听到有效数字", "请说一、二或三")

    def propose(self, text):
        q = safe(text, 156)
        # The user must see the whole request before sending it.
        if len(q) > 46:
            return self.message("问题过长", "请分成每条不超过 46 字的短句")
        return self.confirm(
            "发送给 PicoClaw",
            "网关可能调用外部模型和工具",
            [q[:23], q[23:], "仅在信任本机网关配置时发送"],
            lambda: self.work("正在等待网关回复", lambda: self.run(q)),
        )

    def run(self, q):
        try:
            text = asyncio.run(ask(q, self.sid, self.closed))
        except Exception:
            return self.message("本机网关未返回有效消息", "请检查网关服务、配置和模型连接")
        self.history = ([(q, text)] + self.history)[:12]
        return self.answer(text)

    def recent(self):
        return self.pages(
            "本次会话",
            "退出后本地清除",
            [(q, r, lambda s=r: self.answer(s)) for q, r in self.history],
        )

    def answer(self, text):
        t = safe(text, 3000)
        return self.pages(
            "PicoClaw 回复",
            "左右滑动翻页",
            [(t[i : i + 22], t[i + 22 : i + 48], self.recent) for i in range(0, len(t), 48)],
        )

    def close(self):
        self.history.clear()
        super().close()
