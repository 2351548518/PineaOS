"""Local native AEC. The controller opens it after explicit call approval only."""

import asyncio
import ctypes as c
from pathlib import Path
import time

SO = Path(__file__).resolve().with_name("libgoaudio.so")


def bind(path=SO):
    lib = c.CDLL(str(path))
    P, I, B = c.c_void_p, c.c_int, c.c_void_p
    for method, res, args in (
        ("open", P, []),
        ("close", None, [P]),
        ("push", I, [P, B, I]),
        ("pull", I, [P, B]),
        ("meter", None, [P, I, B]),
        ("stat", I, [P, I]),
        ("interrupt", None, [P]),
        ("filter", P, []),
        ("free_filter", None, [P]),
        ("step", I, [P, B, B, B]),
    ):
        f = getattr(lib, "go_" + method)
        f.argtypes = args
        f.restype = res
    return lib


def check(rc):
    if rc < 0:
        raise RuntimeError(
            {
                -1: "录音设备异常",
                -2: "播放设备异常",
                -3: "回声消除异常",
                -4: "采样槽与当前固件不匹配",
            }.get(rc, "音频长度无效")
        )
    return rc


class Duplex:
    def __init__(self, path=SO):
        self.epoch = 0
        self.lib = bind(path)
        self.ptr = self.lib.go_open()
        if not self.ptr:
            raise OSError("本机双工设备打开失败")
        self.buf = c.create_string_buffer(3200)

    def close(self):
        p, self.ptr = self.ptr, None
        if p:
            self.lib.go_close(p)

    def stat(self):
        if not self.ptr:
            raise RuntimeError("已结束通话")
        return tuple(self.lib.go_stat(self.ptr, i) for i in range(3))

    def playback(self):
        """Queued samples, rebuffer count, target ms and post-volume reference level."""
        if not self.ptr:
            return None
        version = getattr(self.lib, "go_audio_version", None)
        if version is None or version() < 2:
            return None
        return tuple(self.lib.go_stat(self.ptr, i) for i in range(4, 8))

    async def read(self):
        deadline = time.monotonic() + 3
        while self.ptr:
            if check(self.lib.go_pull(self.ptr, self.buf)):
                return self.buf.raw
            if time.monotonic() > deadline:
                raise TimeoutError()
            await asyncio.sleep(0.012)
        raise RuntimeError("已结束通话")

    async def write(self, pcm):
        if len(pcm) % 2:
            raise ValueError("音频长度无效")
        epoch = self.epoch
        for i in range(0, len(pcm), 24000):
            if self.epoch != epoch:
                return
            buf = pcm[i : i + 24000]
            deadline = time.monotonic() + 3
            while (
                self.ptr
                and self.epoch == epoch
                and not check(self.lib.go_push(self.ptr, buf, len(buf) // 2))
            ):
                if time.monotonic() > deadline:
                    raise TimeoutError()
                await asyncio.sleep(0.01)

    def silence(self):
        self.epoch += 1
        if self.ptr:
            self.lib.go_interrupt(self.ptr)
