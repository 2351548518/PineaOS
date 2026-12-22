"""Replay only the timing and allowlisted IDs of the synthetic five-minute probe."""

from pathlib import Path
from contextlib import ExitStack
from types import SimpleNamespace
from collections import deque
from unittest.mock import patch
import sys

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "qa35"
if STAGE.is_dir():
    ROOT, LOG = STAGE, STAGE / "five.log"
else:
    LOG = ROOT / "docs" / "system35" / "five.log"
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "app")]
import test_video as video
import buddy_ui as ui
import buddy_io as io
from PIL import Image, ImageDraw


def circle(color):
    image = Image.new("RGB", (192, 144), "white")
    ImageDraw.Draw(image).ellipse((36, 12, 156, 132), fill=color)
    return image.tobytes()


def replay(export=False):
    events = deque()
    ask = []
    tiles = (circle("blue"), circle("red"))
    for row in LOG.read_text("utf8").splitlines():
        if row.startswith("state "):
            _, time, status = row.split()
            assert status in ("speaking", "listening") or status in {
                "pose:" + s for s in io.CALL_POSES
            }
            events.append((float(time), status))
        if row.startswith("question "):
            ask.append(float(row.split()[2]))
    assert len(ask) == 6
    e = video.DesktopVideo()
    with ExitStack() as cleanup:
        cleanup.callback(e.doCleanups)
        e.setUp()
        e.b.skin = 4
        e.start()
        voice = io.Voice.__new__(io.Voice)
        voice.video, voice.pose, voice.tail, voice.status = object(), "", b"", "listening"
        voice.until = e.f.clock() + 350
        voice.proc = SimpleNamespace(stdout=SimpleNamespace(fileno=lambda: 0), poll=lambda: None)
        e.worker.poll = voice.poll
        e.worker.take_pose = voice.take_pose
        e.cam.take_video.return_value = b"Jfresh"
        chunks = deque()
        redraws = 0
        sequence = []
        seen = None
        gallery = []
        with patch.object(io, "os", SimpleNamespace(read=lambda fd, n: chunks.popleft())):
            for i in range(2400):
                t = i / 8
                block = b""
                while events and events[0][0] <= t:
                    block += (events.popleft()[1] + "\n").encode("ascii")
                chunks.append(block)
                e.cam.preview = tiles[max(0, sum(a <= t for a in ask) - 1) % 2]
                e.cam.preview_id += 1
                e.f.step(0.125 if i else 0)
                assert e.b.sheet == "live"
                pose, frame = e.b.call_motion.sample(e.f.clock())
                if pose != seen and pose in ("wave", "hug"):
                    sequence.append((t, pose))
                seen = pose
                pixels = e.b.picture(e.screen, packed=True)
                assert len(pixels) == 640 * 480 * 3
                redraws += 1
                if export and (6.5 <= t < 9.5 or 288.5 <= t < 291.5):
                    gallery.append(Image.frombytes("RGB", (640, 480), pixels).quantize(256))
        assert not events and [s for t, s in sequence] == ["wave", "hug"] * 3
        assert ui._partner_tile.cache_info().currsize <= 8
        print("8 Hz replay", redraws, "frames. Visible poses", sequence)
        e.f.step(0.125)
        e.worker.close.assert_called_once()
        assert e.b.sheet == "note" and e.b.live_until == 0 and e.b.notice == "实时对话已结束"
        e.b.picture(e.screen, packed=True)
        assert not ui._partner_tile.cache_info().currsize
        print("At 300 s closed, cleared partner cache and displayed completion notice")
        if export:
            gallery[0].save(
                LOG.with_name("replay.gif"),
                save_all=True,
                append_images=gallery[1:],
                loop=0,
                duration=[120, 130] * 24,
                optimize=False,
                disposal=1,
            )


if __name__ == "__main__":
    if not __debug__ or sys.argv[1:] not in ([], ["--gif"]):
        raise SystemExit(2)
    replay(len(sys.argv) > 1)
