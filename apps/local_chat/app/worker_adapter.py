"""Bounded one-job worker. Receives input through an anonymous file, never argv or shell."""

import ast, base64, datetime, io, json, math, operator, os, re, signal, socket, subprocess, sys, time, wave
from pathlib import Path

# The isolated worker runs alongside its installed SDK with Python -I.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sdk"))
from pinea_hal import models, npu, device

ROOT = Path(models.MODEL_ROOT)
GO = Path("/maixapp/apps/minicpm_go")
BIN = Path("/opt/pineacam/minicpm-go")
PERS = Path("/var/lib/minicpm-go")
LIMIT = 12 * 1024 * 1024
VLM = {"smol": "SmolVLM", "intern": "InternVL", "q3": "Qwen3VL"}


def _model(name):
    return Path(models.model_path(name))


class Fault(Exception):
    pass


def emit(topic, text=""):
    # Workers have no stdout/stderr. This socket carries UI state only.
    wire.send((topic + "\n" + str(text)[:12000]).encode("utf8", "replace"))


def say(status):
    emit("progress", status)


def check(path):
    if not path.is_file():
        raise Fault("缺少该模型或词库，请在右上角切换模式")
    return str(path)


def arithmetic(expr):
    if not re.fullmatch(r"[0-9.()+*/% \-]{1,80}", expr):
        return ""
    try:
        tree = ast.parse(expr.strip(), mode="eval").body
        binary = {
            ast.Add: operator.add,
            ast.Sub: operator.sub,
            ast.Mult: operator.mul,
            ast.Div: operator.truediv,
            ast.Mod: operator.mod,
        }

        def calc(node):
            if isinstance(node, ast.Constant) and type(node.value) in (int, float):
                v = node.value
            elif isinstance(node, ast.BinOp) and type(node.op) in binary:
                v = binary[type(node.op)](calc(node.left), calc(node.right))
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                v = calc(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
            else:
                raise ValueError()
            if not math.isfinite(v) or abs(v) > 1e16:
                raise ValueError()
            return v

        return f"{expr} = {calc(tree):.10g}"
    except (ValueError, ArithmeticError, SyntaxError):
        return "算式无法计算，请使用数字、括号和四则运算。"


def clock():
    now = datetime.datetime.now()
    return now.strftime("%Y-%m-%d   %H:%M:%S") + "  星期" + "一二三四五六日"[now.weekday()]


def board(text):
    result = arithmetic(text.replace("×", "*").replace("÷", "/"))
    if result:
        return result
    if re.search("星期|几号|时间|几点|日期|date|time", text, re.I) and not re.search(
        "运行|开机|uptime", text, re.I
    ):
        return clock()
    if not re.search(
        "存|磁盘|状态|开机|温度|多久|运行|容量|系统|板|disk|memory|status|uptime|cpu|ram|temp",
        text,
        re.I,
    ):
        return "本机助手可查内存、存储、开机时间或计算算式。开放式问题请从右上角选择对话模型。"
    mem = {}
    for row in Path("/proc/meminfo").read_text().splitlines():
        key, _, value = row.partition(":")
        if key in ("MemAvailable", "MemTotal"):
            mem[key] = int(value.split()[0]) // 1024
    st = os.statvfs("/maixapp")
    up = int(float(Path("/proc/uptime").read_text().split()[0]))
    rows = [
        clock(),
        f"内存可用 {mem['MemAvailable']} / {mem['MemTotal']} MiB",
        f"存储可用 {st.f_bavail * st.f_frsize / 2**30:.1f} / {st.f_blocks * st.f_frsize / 2**30:.1f} GiB",
        f"开机 {up // 86400} 天 {up // 3600 % 24} 时 {up // 60 % 60} 分",
    ]
    for sensor in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            temp = int(sensor.read_text()) / 1000
        except (ValueError, OSError):
            continue
        if 0 < temp < 130:
            rows.append(f"芯片温度 {temp:.1f} °C")
            break
    return "\n".join(rows)


def offline():
    # The display process already owns the board's default communication listener.
    from maix import comm, key

    comm.rm_default_comm_listener()
    key.rm_default_listener()


def speech(mode):
    offline()
    from maix import nn

    path = ROOT / "lmS"
    files = [path / k for k in ("lg_6m.sfst", "lg_6m.sym", "phones.bin", "words_utf.bin")]
    if mode in ("dictate", "voice"):
        for src in files:
            check(src)
    say("正在加载本地语音模型")
    decoder = nn.Speech(check(_model("speech")))
    decoder.init(nn.SpeechDevice.DEVICE_MIC)
    found = []

    def detected(data, n):
        if mode == "digits":
            s = str(data).strip()
        elif mode == "kws":
            kws = ("小爱同学", "天猫精灵", "天气怎么样")
            s = "  ".join(kws[i] for i, v in enumerate(data[:3]) if float(v) >= 0.1)
        else:
            s = "\n".join(v.strip() for v in data if isinstance(v, str) and v.strip())
        if s and (not found or s != found[-1]):
            found.append(s[:384])
            del found[:-24]
            emit("draft", "\n".join(found))

    if mode == "digits":
        decoder.digit(640, detected)
    elif mode == "kws":
        decoder.kws(
            ["xiao3 ai4 tong2 xue2", "tian1 mao1 jing1 ling2", "tian1 qi4 zen3 me yang4"],
            [0.1] * 3,
            detected,
            True,
        )
    else:
        decoder.lvcsr(*(str(p) for p in files), detected)
    say("正在收音 · 15 秒后结束")
    end = time.monotonic() + 15
    while time.monotonic() < end:
        if decoder.run(1) < 1:
            break
    if not found:
        raise Fault("未检测到有效内容，请重试或切换识别模式")
    return "\n".join(found)


def sense():
    offline()
    from maix import sensevoice, audio

    say("正在加载 SenseVoice")
    asr = sensevoice.Sensevoice(check(_model("sensevoice")), stream=False)
    asr.start()
    while not asr.is_ready(block=False):
        time.sleep(0.15)
    say("请说话 · 6 秒后结束")
    rec = audio.Recorder(sample_rate=16000, channel=1)
    pcm = rec.record(6000)
    del rec
    say("正在本机转写")
    return str(asr.refer(audio_data=pcm)).strip()


def local(mode, prompt, jpeg):
    offline()
    from maix import nn, image

    say("正在加载本地模型")
    if mode == "qwen":
        model = nn.Qwen(check(_model("qwen_small")))
        model.set_system_prompt("请用简短中文直接回答当前问题。")
    else:
        from PIL import Image

        with Image.open(io.BytesIO(jpeg)) as src:
            rgb = src.convert("RGB")
            pic = image.from_bytes(
                rgb.width, rgb.height, image.Format.FMT_RGB888, rgb.tobytes(), copy=True
            )

        def fit(model):
            fmt = model.input_format()
            frame = pic if fmt == image.Format.FMT_RGB888 else pic.to_format(fmt)
            return frame.resize(model.input_width(), model.input_height(), image.Fit.FIT_CONTAIN)

        if mode == "detect":
            detector = nn.YOLO11(model=check(_model("yolo11n")), dual_buff=False)
            pic = fit(detector)
            found = detector.detect(pic, conf_th=0.4, iou_th=0.45)
            objects = sorted(found, key=lambda o: -o.score)
            rows = []
            for o in objects[:24]:
                x, y = (o.x + o.w * 0.5) / pic.width(), (o.y + o.h * 0.5) / pic.height()
                where = ("左" if x < 0.33 else "右" if x > 0.67 else "正") + (
                    "上" if y < 0.33 else "下" if y > 0.67 else "中"
                )
                rows.append(f"{where}  {detector.labels[int(o.class_id)]}  {int(o.score * 100)}%")
            return (
                f"本机检测 · {len(objects)} 个目标\n" + "\n".join(rows)
                if rows
                else "未检测到明显物品，请靠近后重新拍摄。"
            )
        if mode == "read":
            detector = nn.PP_OCR(check(_model("pp_ocr")))
            pic = fit(detector)
            return (
                "\n".join(o.char_str() for o in detector.detect(pic))
                or "未检测到清晰文字，请对准文字重新拍摄。"
            )
        model = getattr(nn, VLM[mode])(check(_model(mode)))
        model.set_system_prompt("You are a helpful visual assistant.")
        if mode == "q3":
            while not model.is_ready():
                time.sleep(0.2)
        if mode == "smol":
            prompt = "Briefly describe this picture in English."
        model.set_image(pic, image.Fit.FIT_CONTAIN)
    say("正在本地推理")
    text = ["", 0.0]

    def callback(_, part):
        text[0] = (text[0] + part.msg_new)[:12000]
        if time.monotonic() > text[1]:
            emit("draft", text[0])
            text[1] = time.monotonic() + 0.22

    model.set_reply_callback(callback)
    result = model.send(prompt)
    return (getattr(result, "msg", "") or text[0]).strip()


def art(mode, prompt, jpeg):
    from PIL import Image, ImageDraw, ImageOps, ImageEnhance, ImageFilter
    import random, hashlib, tempfile

    say("正在绘制")
    if mode in ("txt2img", "img2img"):
        check(_model("diffusion"))
        offline()
        from maix import sdv1_5

        with tempfile.TemporaryDirectory(dir="/run", prefix="pinea-art-") as tmp:
            target = Path(tmp) / "new.png"
            model = sdv1_5.SDV1_5(str(_model("diffusion")))
            model.init(img2img=True)
            if mode == "img2img":
                src = Path(tmp) / "source.jpg"
                src.write_bytes(jpeg)
                model.refer(prompt=prompt, init_image_path=str(src), save_path=str(target), seed=1)
            else:
                model.refer(prompt=prompt, save_path=str(target))
            with Image.open(target) as image:
                im = image.convert("RGB")
    elif mode == "style":
        with Image.open(io.BytesIO(jpeg)) as src:
            im = ImageOps.fit(src.convert("RGB"), (800, 480))
        if re.search(r"夜|蓝|moon|night", prompt, re.I):
            im = ImageOps.colorize(im.convert("L"), "#0C1540", "#C9F8FC", mid="#486AAF")
        elif re.search(r"森林|绿|forest|morning", prompt, re.I):
            im = ImageOps.colorize(im.convert("L"), "#0E2734", "#F7EDBC", mid="#428975")
        else:
            im = ImageEnhance.Color(im).enhance(1.65)
        im = ImageOps.posterize(im.filter(ImageFilter.GaussianBlur(1.8)), 4)
    else:
        # Offline illustration renderer for 1 GiB boards. No diffusion claims.
        rng = random.Random(hashlib.sha256(prompt.encode() + os.urandom(4)).digest())
        night = bool(re.search(r"夜|蓝|moon|night", prompt, re.I))
        dawn = bool(re.search(r"森林|晨|绿|forest|dawn", prompt, re.I))
        pal = (
            ("#172258", "#CD8DC5", "#956EA3", "#614A88", "#34366A", "#142543", "#FFE9BA")
            if night
            else (
                ("#3B8386", "#FFF4C4", "#A9CAB3", "#589E96", "#35747A", "#1B4554", "#FFFBD5")
                if dawn
                else ("#773E84", "#FFC89E", "#D57884", "#A84170", "#663065", "#311F54", "#FFF0A5")
            )
        )
        im = ImageOps.colorize(Image.linear_gradient("L").resize((960, 365)), pal[0], pal[1])
        draw = ImageDraw.Draw(im)
        if night:
            for _ in range(180):
                x = rng.randrange(960)
                y = rng.randrange(220)
                draw.line((x, y, x + 1, y), fill="#FFF5E8")
        x = rng.randint(240, 740)
        draw.ellipse((x - 60, 83, x + 60, 203), fill=pal[-1])
        for i in range(4):
            y = 188 + i * 47
            pts = [(j, rng.randint(y - 43, y + 48)) for j in range(-1, 1041, 80)]
            draw.polygon(pts + [(970, 365), (0, 365)], fill=pal[2 + i])
            if i == 3:
                for (left, top), (right, next_y) in zip(pts, pts[1:]):
                    for xx in range(left, right, 4):
                        yy = top + (next_y - top) * (xx - left) / 80
                        h = rng.randint(9, 37)
                        draw.polygon(
                            [(xx, yy - h), (xx - 6, yy + 4), (xx + 6, yy + 4)], fill=pal[5]
                        )
        # Reflect the horizon; horizontal ripples grow with distance.
        im = im.crop((0, 0, 960, 350))
        whole = Image.new("RGB", (960, 540))
        whole.paste(im)
        mirror = ImageOps.flip(im).crop((0, 0, 960, 190))
        for y in range(190):
            dx = rng.randint(-y // 8, y // 8)
            whole.paste(mirror.crop((0, y, 960, y + 1)), (dx, 350 + y))
        draw = ImageDraw.Draw(whole)
        for _ in range(160):
            yy = rng.randrange(395, 540)
            xx = x + rng.randint(-110, 110)
            draw.line((xx, yy, xx + rng.randint(3, 50), yy), fill=pal[-1])
        im = whole
    dest = io.BytesIO()
    im.save(dest, "JPEG", quality=92)
    return dest.getvalue()


def map_worker():
    # Only the installed MiniCPM Go transport handles its own API credential.
    # No SQLite, stored history, remote config, official app, or device identity.
    sys.path.insert(0, str(BIN))
    import worker

    if Path(worker.__file__).resolve() != BIN / "worker.py":
        raise Fault("请检查 MiniCPM Go 的模型服务")
    os.chdir(PERS)
    return worker


def cloud(mode, prompt, jpeg):
    worker = map_worker()
    say("正在请求 MiniCPM")
    uri = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    if mode in ("ocr", "score"):
        result, _ = worker.complete(
            dict(model="MiniCPM-OCR-1.0", image=uri, upright=True, recognize_seal=True)
        )
        if mode == "ocr":
            return result
        say("正在核验识别结果")
        prompt = result[:1200]
    if mode == "cpm":
        model, content = "MiniCPM5-2B", prompt
    else:
        model = {
            "score": "MiniCPM-OCR-Jev",
            "small": "MiniCPM-V-4.7-1B",
            "large": "MiniCPM-V-4.7-35B-A3B",
        }[mode]
        content = [
            {"type": "image_url", "image_url": {"url": uri}},
            {"type": "text", "text": prompt},
        ]
    body = dict(
        model=model, messages=[{"role": "user", "content": content}], stream=False, max_tokens=1800
    )
    if mode == "score":
        body["minicpm_ocr_jev"] = {"mode": "score", "category": "text"}
    answer, _ = worker.complete(body)
    if mode == "score":
        return answer + "\n" + result
    return answer


def sample(seconds=4):
    from media_diag import decode_capture

    say(f"请说话 · 录制 {seconds} 秒")
    # MaixCAM2 supplies four int16 slots per 16 kHz sample although ALSA reports
    # two channels. arecord computes -d by byte count, so request all four slots.
    lease = device.acquire("microphone")
    try:
        buf = subprocess.run(
            [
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
                "-d",
                str(seconds * 2),
            ],
            timeout=seconds + 2,
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
        ).stdout
    finally:
        device.release(lease)
    raw = decode_capture(buf)
    if len(raw) != seconds * 32000:
        raise Fault("录音不完整")
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        f.writeframes(raw)
    return out.getvalue()


def vox(prompt, reference):
    worker = map_worker()
    say("正在合成语音")
    body = dict(model="VoxCPM2", input=prompt, response_format="wav")
    if reference:
        body["ref_audio"] = "data:audio/wav;base64," + base64.b64encode(reference).decode("ascii")
    audio = bytearray()
    with worker.send("https://api.modelbest.cn/v1/audio/speech", body) as reply:
        for row in reply:
            if not row.startswith(b"data:"):
                continue
            event = json.loads(row[5:])
            if event.get("type") == "speech.audio.done":
                break
            if event.get("type") == "speech.audio.delta":
                audio.extend(base64.b64decode(event.get("audio") or event["delta"], validate=True))
                if len(audio) > LIMIT:
                    raise Fault("合成结果过长，请缩短文本")
        else:
            raise Fault("未收到完整语音，请重试")
    if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise Fault("合成音频格式错误")
    return bytes(audio)


async def realtime(mode, task_socket):
    import asyncio
    from contextlib import suppress
    from types import SimpleNamespace
    import live, protocol

    transcribe = mode in ("transcribe", "heard")
    camera = mode == "video"
    casual = mode == "casual"
    raw = sample(5) if transcribe else None
    say("正在连接语音模型")
    if transcribe:
        protocol.PROMPT = "请只准确转写用户的这一次发言。调用 transcribe 工具，将所听到的完整原话传给 text。不要回答问题。"
        tools = [
            dict(
                name="transcribe",
                description="输出本次声音的逐字稿",
                parameters={
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
            )
        ]
    else:
        protocol.PROMPT = (
            "你是松果相机的中文语音伙伴，简洁回答。仅可查询本机时间和板子状态，拒绝其他设备操作。"
        )
        tools = (
            [
                dict(name=k, description=desc, parameters={"type": "object", "properties": {}})
                for k, desc in [
                    ("clock", "读取当前本地时间"),
                    ("status", "查询内存、存储和运行时间"),
                ]
            ]
            if mode == "o5"
            else []
        )
        if camera:
            protocol.PROMPT = (
                "你是松果相机的中文视频伙伴。请根据提供的画面和声音简洁回答。不要尝试操作设备。"
            )
    # Only connection setup can retry. Never replay session.init, a recording
    # or a tool call after a successful WebSocket upgrade.
    async with live.initial_socket(lambda: protocol.connect(casual, camera), 14) as ws:
        await protocol.handshake(ws, tools, "", say, casual)
        media = live.DeviceMedia()
        control = SimpleNamespace(muted=False)
        try:
            if transcribe:
                with wave.open(io.BytesIO(raw)) as f:
                    pcm = f.readframes(80000)
                say("正在转写录音")
            else:
                # The user can leave while DNS, TLS or session.init is pending.
                # Do not open media after the controller has already gone away.
                with suppress(BlockingIOError):
                    if not task_socket.recv(1, socket.MSG_PEEK):
                        return None
                if camera:
                    offline()
                await media.open(camera)
                say("请说话 · 视频传输中" if camera else "请说话 · 收音中")

            async def send():
                n = 0
                while True:
                    if transcribe:
                        if n > 12:
                            raise Fault("未识别到内容，请缩短发言后重试")
                        await asyncio.sleep(1)
                        samples = live.encode_pcm(
                            pcm[n * 32000 : (n + 1) * 32000].ljust(32000, b"\0")
                        )
                        frame = None
                    else:
                        samples, frame = await media.sample(control)
                    packet = (
                        {"type": "input.append", "input": {"audio": protocol.encode(samples)}}
                        if casual
                        else protocol.audio_packet(n, samples)
                    )
                    if casual and drop:
                        packet["input"]["force_listen"] = True
                    if frame:
                        packet["input"]["video_frames"] = [frame]
                    await ws.send(json.dumps(packet))
                    n += 1

            drop = False
            buf = ""

            async def commands():
                nonlocal drop, buf
                loop = asyncio.get_running_loop()
                while True:
                    msg = await loop.sock_recv(task_socket, 50)
                    if not msg:
                        return
                    if msg == b"interrupt":
                        drop = True
                        buf = ""
                        emit("draft", "")
                        await media.silence()
                        say("已停止播放，请说话")
                    elif msg in (b"mute", b"unmute"):
                        control.muted = msg == b"mute"
                        say("麦克风已静音" if control.muted else "收音中")

            async def receive():
                nonlocal drop, buf
                while True:
                    event = json.loads(await asyncio.wait_for(ws.recv(), 35))
                    t = event["type"]
                    if t == "error":
                        raise Fault("语音连接错误，请检查账户和网络")
                    if t == "session.closed":
                        return None
                    if t == "response.tool_call.done":
                        # O5 also emits a done event when it couldn't parse
                        # the proposed call. An invalid call is not a hangup.
                        cid = event.get("tool_call_id")
                        if not isinstance(cid, str) or not cid or len(cid) > 256:
                            continue
                        try:
                            key, args = protocol.parse_tool(event)
                        except (ValueError, KeyError, TypeError, AttributeError):
                            key, args = None, {}
                        if transcribe and key == "transcribe" and isinstance(args.get("text"), str):
                            return args["text"].strip()
                        result = "不可用"
                        if not drop and mode == "o5" and key in ("clock", "status"):
                            result = clock() if key == "clock" else board("状态")
                        await ws.send(json.dumps(protocol.tool_result(cid, result)))
                        continue
                    if casual and t == "response.output.delta":
                        t = {
                            "listen": "response.listen",
                            "text": "response.output_text.delta",
                            "audio": "response.output_audio.delta",
                        }.get(event.get("kind"), t)
                    if t in (
                        "response.spoken.delta",
                        "response.output_audio.delta",
                        "response.output_text.delta",
                    ):
                        if drop:
                            continue
                        piece = (
                            protocol.spoken(event)
                            if t == "response.spoken.delta"
                            else event.get("text")
                            or (event.get("delta") if t == "response.output_text.delta" else "")
                        )
                        if piece:
                            buf = (buf + piece)[-700:]
                            emit("draft", buf)
                        chunk = event.get("audio") or (
                            (event.get("audio_base64") or event.get("delta") or event.get("data"))
                            if t == "response.output_audio.delta"
                            else None
                        )
                        if not transcribe and chunk:
                            await media.play(live.decode_audio(chunk))
                    if (
                        t in ("response.done", "response.listen")
                        or t == "response.spoken.end"
                        and event.get("reason") in ("turn_eos", "listen")
                    ):
                        drop = False
                        if t != "response.listen":
                            buf = ""

            jobs = [asyncio.create_task(f()) for f in (send, receive, commands)]
            try:
                done, _ = await asyncio.wait(
                    jobs, return_when=asyncio.FIRST_COMPLETED, timeout=35 if transcribe else 600
                )
                result = None
                for completed in done:
                    result = completed.result() or result
                if transcribe and not result:
                    raise Fault("未取得转写，请重试")
                return result
            finally:
                for item in jobs:
                    item.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)
        finally:
            await media.close()
            with suppress(Exception):
                await ws.send('{"type":"session.close"}')


async def _video_session(channel):
    import asyncio
    from contextlib import suppress

    # The kernel sends SIGTERM if the bridge dies. Let the command reader
    # observe EOF and run the same media cleanup as an ordinary hangup.
    def hangup():
        with suppress(OSError):
            channel.shutdown(socket.SHUT_RD)

    loop = asyncio.get_running_loop()
    loop.add_signal_handler(signal.SIGTERM, hangup)
    try:
        return await realtime("video", channel)
    finally:
        loop.remove_signal_handler(signal.SIGTERM)


def run(job, prompt, data, out):
    if job in ("digits", "dictate", "kws", "voice", "sense"):
        with npu.compute("microphone"):
            return _run(job, prompt, data, out)
    if job in {"qwen", "detect", "read", "txt2img", "img2img", *VLM}:
        with npu.compute():
            return _run(job, prompt, data, out)
    return _run(job, prompt, data, out)


def _run(job, prompt, data, out):
    if job in ("o5", "casual", "video", "transcribe", "heard", "sample"):
        sys.path.insert(0, str(GO))
    if job == "board":
        text = board(prompt)
    elif job in ("digits", "dictate", "kws", "voice", "sense"):
        text = sense() if job == "sense" else speech(job)
        if job == "voice":
            return "dictated", text
    elif job in {"qwen", "detect", "read", *VLM}:
        text = local(job, prompt, data)
    elif job in ("scene", "txt2img", "style", "img2img"):
        out.write(art(job, prompt, data))
        return "image", ""
    elif job in ("cpm", "score", "ocr", "small", "large"):
        text = cloud(job, prompt, data)
    elif job == "sample":
        out.write(sample())
        return "sample", ""
    elif job in ("clone", "say"):
        out.write(vox(prompt, data))
        return "clip", ""
    elif job == "play":
        say("正在播放")
        # A short PCM queue keeps system mute responsive during long replies.
        lease = device.acquire("speaker")
        try:
            subprocess.run(
                [
                    "aplay",
                    "-q",
                    "-D",
                    "plughw:0,1",
                    "--period-time=20000",
                    "--buffer-time=100000",
                    "-t",
                    "wav",
                ],
                input=data,
                timeout=85,
                check=True,
            )
        finally:
            device.release(lease)
        return "finished", ""
    elif job in ("o5", "casual", "video", "transcribe", "heard"):
        import asyncio

        wire.setblocking(False)
        text = asyncio.run(_video_session(wire) if job == "video" else realtime(job, wire))
        if job == "heard":
            return "dictated", text
        if job != "transcribe":
            return "finished", ""
    else:
        raise Fault("当前模式不可用")
    if not text:
        raise Fault("结果为空，请重试")
    return "text", text


def main():
    import ctypes, resource

    global wire
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    channel, media, parent = map(int, sys.argv[1:])
    wire = socket.socket(fileno=channel)
    wire.set_inheritable(False)
    os.set_inheritable(media, False)
    if ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0) or os.getppid() != parent:
        return
    os.umask(0o077)
    try:
        job, prompt = json.loads(sys.stdin.buffer.readline(4096))
        raw = sys.stdin.buffer.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise Fault("输入过大")
        with os.fdopen(media, "wb") as output:
            topic, text = run(job, prompt, raw, output)
        emit(topic, text)
    except Fault as exc:
        emit("error", str(exc))
    except FileNotFoundError:
        emit("error", "缺少本机组件或个人 Key，请检查配置")
    except ImportError:
        emit("error", "缺少模型组件，请切换模式或安装运行库")
    except TimeoutError:
        emit("error", "处理超时，请稍后重试")
    except Exception as exc:
        if locals().get("job") in ("detect", "read"):
            info = exc.__traceback__
            while info.tb_next:
                info = info.tb_next
            return emit("error", f"本地识别失败 · {type(exc).__name__} L{info.tb_lineno}")
        code = getattr(exc, "code", None)
        emit(
            "error",
            f"MAP 请求失败 · HTTP {code}"
            if type(code) is int and code in range(400, 600)
            else "任务失败，请检查模型、网络或设备占用",
        )


if __name__ == "__main__":
    main()
