"""Single request broker and a separate, local-only viewfinder process."""

import base64
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import struct
import sys
import time

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from pinea_models import REMOTE

MODES = {
    "fast": ("MiniCPM-V-4.7-1B", "用简洁中文描述画面，突出主要物体和位置。"),
    "deep": (REMOTE["vision"], "分析这张图片或图表，给出关键细节、数字和结论，模糊处标注不确定。"),
    "ocr": (REMOTE["ocr"], "将这份文档解析成 Markdown"),
    "verify": (REMOTE["ocr"], "识别单段文字并用 Jev 核验"),
}


RGB_SIZE = 320 * 240 * 3
MAX_B64 = 1024 * 1024
HEADER = struct.Struct("!cI")


def _read_exact(channel, size):
    data = bytearray()
    while len(data) < size:
        block = channel.recv(size - len(data))
        if not block:
            raise EOFError
        data.extend(block)
    return data


def _frame(cam):
    img = cam.read(block_ms=900)
    if img is None or img.width() != 640 or img.height() != 480:
        raise RuntimeError("Camera read failed")
    return img


def _check_link(channel):
    # A quick Back tap can arrive while importing the camera driver. A queued
    # first credit must not turn on the lens after the UI has gone away.
    if (
        isinstance(channel, socket.socket)
        and select.select([channel], [], [], 0)[0]
        and not channel.recv(1, socket.MSG_PEEK)
    ):
        raise EOFError


def _preview_loop(channel, cam, image, preview, slot, *, warm=0.65, duration=120):
    """One outstanding request, at most two full frames, no photo before P.

    F numbers advance only on N. P names the frame on screen at touch-down.
    The previous frame remains available if another F was already in flight.
    """
    start = time.monotonic()
    while time.monotonic() - start < warm:
        _check_link(channel)
        _frame(cam)
    seq = 0
    current = previous = None
    next_frame = start
    cmd = b"N"  # first N was received before acquiring the camera
    while time.monotonic() - start < duration:
        if cmd == b"P":
            index = int.from_bytes(_read_exact(channel, 4), "big")
            _check_link(channel)
            raw = current if index == seq else previous if index == seq - 1 else None
            if raw is None:
                raise ValueError("Preview expired")
            pic = image.from_bytes(640, 480, image.Format.FMT_RGB888, raw, copy=False)
            data = bytes(pic.to_jpeg(91).to_bytes())
            if not (
                4 < len(data) <= 3 * MAX_B64 // 4
                and data.startswith(b"\xff\xd8")
                and data.endswith(b"\xff\xd9")
            ):
                raise ValueError("Invalid image")
            return base64.b64encode(data)
        if cmd != b"N":
            return None
        pause = next_frame - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        next_frame = time.monotonic() + 1 / 16
        previous, current = current, None
        img = _frame(cam)
        if img.format() != image.Format.FMT_RGB888:
            img = img.to_format(image.Format.FMT_RGB888)
        # Camera buffers may be recycled by the next read. Keep one independent
        # copy per candidate and use the existing NEON downscaler for display.
        current = memoryview(img.to_bytes(copy=False)).tobytes()
        if len(current) != RGB_SIZE * 4:
            raise ValueError("Invalid camera format")
        preview.write(img, False)
        del img
        seq += 1
        channel.sendall(HEADER.pack(b"F", seq))
        channel.sendall(slot)
        cmd = channel.recv(1)
    raise TimeoutError


def viewfinder(channel):
    if "GO54_NO_CAPTURE" in os.environ:
        raise PermissionError
    channel.settimeout(6)
    if channel.recv(1) != b"N":
        return
    _check_link(channel)
    try:
        channel.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, RGB_SIZE * 2)
    except OSError:
        pass
    from live import resources
    from pet_local import Preview

    with resources():
        from maix import camera, image, comm, key

        comm.rm_default_comm_listener()
        key.rm_default_listener()
        slot = bytearray(RGB_SIZE)
        preview = Preview(slot)
        _check_link(channel)
        from pinea_device import acquire, release

        leases = acquire("camera")
        try:
            cam = camera.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=3)
            try:
                photo = _preview_loop(channel, cam, image, preview, slot)
            finally:
                cam.close()
        finally:
            release(leases)
    # The UI sees the completion packet only after the media lease is free.
    if photo is not None:
        channel.sendall(HEADER.pack(b"J", len(photo)))
        channel.sendall(photo)


def _run_viewfinder():
    def stop(*_):
        raise TimeoutError

    signal.signal(signal.SIGALRM, stop)
    signal.signal(signal.SIGTERM, stop)
    signal.alarm(145)
    with socket.socket(fileno=0) as channel:
        try:
            viewfinder(channel)
            return
        except (EOFError, BrokenPipeError, ConnectionResetError):
            return
        except TimeoutError:
            code = 2
        except ValueError as exc:
            code = 1 if "设备忙" in str(exc) else 3
        except Exception:
            code = 3
        try:
            channel.sendall(HEADER.pack(b"E", code))
        except OSError:
            pass


def image_request(call, sid, action, mode, text, confirmed, photo):
    model, default = MODES[mode]
    if action != "send" or not confirmed or not photo or len(photo) > MAX_B64:
        raise ValueError("请重新核对预览")
    jpeg = base64.b64decode(photo, validate=True)
    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise ValueError("预览图无效")
    call(
        "tasks",
        op="add",
        kind="chat",
        text=text.strip() or default,
        model=model,
        image=photo,
        _sid=sid,
        verify="yes" if mode == "verify" else "no",
    )
    return dict(home=True)


def handle(request, call):
    sid, op, arg, text, confirmed, photo = [
        request[k] for k in ("sid", "op", "arg", "text", "confirmed", "photo")
    ]
    if not re.fullmatch(r"[1-9][0-9]{0,17}", sid) or type(confirmed) is not bool:
        raise ValueError("无效会话")
    if not all(isinstance(x, str) and "\x00" not in x for x in (op, arg, text, photo)):
        raise ValueError("无效输入")
    if str(call("timeline")["session"]["id"]) != sid:
        raise ValueError("会话已改变，请回到对话重新打开")
    group, _, mode = op.partition(".")
    key = request.get("request_id", "")
    if key and (group == "send" or op == "attach.send"):
        if not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key):
            raise ValueError("附件消息标识无效")
        service = call

        def call(path, **fields):
            if path != "tasks" or fields.get("op") != "add":
                return service(path, **fields)
            try:
                return service(path, request_id=key, **fields)
            except OSError:
                # Resolve this exact send. Do not replay a media request.
                return service("agent", op="lookup", _sid=sid, request_id=key)

    if group == "send" and mode in MODES:
        return image_request(call, sid, group, mode, text, confirmed, photo)
    if group == "attach":
        from attachments57 import handle
    elif group == "ws":
        from workspace54 import handle
    elif group == "addon":
        from addons54 import handle
    elif op in ("pet.lab", "pet.model"):
        from lab54 import catalog

        return catalog(op, arg)
    elif group == "pet":
        from companion54 import handle
    else:
        raise ValueError("未知操作")
    return handle(sid, op, arg, text, confirmed, call)


def main():
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if sys.argv[1:] == ["--viewfinder"]:
        if "GO54_NO_CAPTURE" in os.environ:
            raise SystemExit(2)
        # The same checked display-pool shim as the other local vision tools.
        # execve preserves the socket but does not create a grandchild.
        from pet_local import environment

        os.execve(
            sys.executable,
            [sys.executable, "-IBu", str(Path(__file__).resolve()), "--viewfinder-worker"],
            environment(),
        )
    if sys.argv[1:] == ["--viewfinder-worker"]:
        _run_viewfinder()
        return
    signal.alarm(65)
    with os.fdopen(os.dup(1), "wb") as out:
        # Neither driver output nor extension logs may be deserialized as UI actions.
        os.dup2(2, 1)
        try:
            from harness import call

            data = handle(json.loads(sys.stdin.buffer.read(1500000)), call)
            pixels = data.pop("_pixels", b"")
            if len(pixels) not in (0, 76800, 230400):
                raise ValueError("预览格式不正确")
            payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf8")
        except Exception as exc:
            msg = "操作未完成，请检查任务记录或返回重试。"
            if isinstance(exc, ValueError) and str(exc) and len(str(exc)) <= 128:
                msg = str(exc)
            payload = json.dumps(dict(title="操作未完成", body=msg, rows=[])).encode()
            pixels = b""
        out.write(payload + b"\n" + pixels)


if __name__ == "__main__":
    main()
