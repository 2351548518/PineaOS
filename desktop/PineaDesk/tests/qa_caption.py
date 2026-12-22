"""Local round trip through the worker, Unix transport and desktop. No devices."""

from pathlib import Path
import socket, sys
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parents[1]
if (ROOT / "qa36").is_dir():
    ROOT = ROOT / "qa36"
    worker = ROOT / "helpers"
else:
    worker = ROOT.parents[1] / "agent/MiniCPM_Go/app/ambient"
    if not worker.is_dir():
        worker = ROOT.parent / "MiniCPM_Go" / "app"  # flat board fixture
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "app"), str(worker)]
import test_video as video
import ambient_voice as voice
import buddy_io, buddy_ui


def run():
    left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with left, right, ExitStack() as stack:
        left.setblocking(False)
        right.setblocking(False)
        sender = voice.Captions(right)
        stack.callback(sender.close)
        v = buddy_io.Voice.__new__(buddy_io.Voice)
        v.video = left
        v.caption_barrier = 0.0
        e = video.DesktopVideo()
        stack.callback(e.doCleanups)
        e.setUp()
        e.b.skin = 4
        e.worker.take_caption = v.take_caption
        e.worker.take_pose.return_value = ""
        e.worker.interrupt = v.interrupt
        e.start()
        e.cam.take_video.return_value = b"Jfake"

        def draw(delay=0, status="speaking"):
            e.worker.poll.return_value = status
            e.f.step(delay)
            return e.b.picture(e.screen, packed=True)

        normal = draw()
        sender.pet("圆形是", 10)
        first = draw()
        sender.pet("蓝色的！", 10.4)
        second = draw()
        assert first != normal and second != first
        assert (
            normal[: 259 * 1920] == second[: 259 * 1920]
            and normal[360 * 1920 :] == second[360 * 1920 :]
        )
        assert e.b.caption.text == "圆形是蓝色的！"
        sender.pet("队列里的旧字", 10.5)
        e.tap(420, 414)
        assert right.recv(8) == b"I"
        sender.interrupt()
        draw(0.1, "interrupted")
        assert not e.b.caption.text and not buddy_ui._caption_band.pixels
        sender.pet("现在是红色了！", 14.6)
        draw(4)
        assert e.b.caption.text == "现在是红色了！"
        draw(8.2, "listening")
        assert not e.b.caption.text
        sender.pet("新的一轮", 24.0)
        draw(1)
        e.tap(100, 413)
        assert not e.b.sheet and not e.b.caption.text and not buddy_ui._caption_band.pixels
        print(
            "PASS synthetic desktop bridge, incremental text, bounds, interruption, resume, expiry, exit"
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    run()
