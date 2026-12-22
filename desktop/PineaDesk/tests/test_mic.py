"""No hardware or cloud access. O5 level, transport, cut reason and UI pixels."""

from pathlib import Path
import random
import socket
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageChops

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_video as video
import buddy_ui as ui
import buddy_io as io

PREVIEW = random.Random(44).randbytes(192 * 144 * 3)
RECT = (392, 132, 602, 234)


def draw(
    mic=None, state="speaking", packed=False, caption="我喜欢吃小鱼干！", sheet="live", skin=4
):
    return ui.detail(
        skin,
        sheet,
        "",
        state,
        {},
        False,
        "",
        PREVIEW,
        remaining=176,
        packed=packed,
        pose="talk",
        frame=2,
        caption=caption,
        mic=mic,
    )


def worker(*data):
    v = io.Voice.__new__(io.Voice)
    v.video = Mock()
    v.video.recv.side_effect = [*data, BlockingIOError()]
    v.video.send.return_value = 1
    v.pose = v.status = ""
    v.tail = b""
    v.caption_barrier = 0.0
    v.proc = Mock()
    v.proc.poll.return_value = None
    v.until = 380
    v.lease = None
    return v


class Wire(unittest.TestCase):
    def test_newest_levels_and_caption_are_independent(self):
        v = worker(
            b"M\x10\x01",
            "P月薪喵".encode(),
            b"M\x28\x07",
            b"M",
            b"M\x01",
            b"M\x04\x04x",
            b"M\x10\x10",
            b"M\x65\x01",
        )
        self.assertIsNone(v.mic_status(0))
        with patch.object(io.time, "monotonic", return_value=10.0):
            self.assertEqual(v.take_caption(), ("pet", "月薪喵"))
        self.assertEqual(v.mic_status(10.1), (40, 7))
        self.assertEqual(v.mic_status(10.999), (40, 7))
        self.assertEqual(v.mic_status(11.0), (-1, 0))
        v.close()
        self.assertIsNone(v.mic_status(11.2))

    def test_interrupt_barrier_filters_captions_but_keeps_input(self):
        v = worker(b"Pold", b"M\x00\x02", BlockingIOError(), b"C", b"M\x64\x0f", b"Uhello")
        with patch.object(io.time, "monotonic", return_value=13.0):
            self.assertTrue(v.interrupt())
            self.assertIsNone(v.take_caption())
            self.assertEqual(v.mic_status(13.0), (0, 2))
            self.assertEqual(v.take_caption(), ("user", "hello"))
            self.assertEqual(v.mic_status(13.0), (100, 15))

    def test_no_level_after_connection_and_recovery(self):
        v = worker(b"M\x00\x00")
        with patch.object(io.os, "read", return_value=b"listening\n"):
            self.assertEqual(v.poll(42.0), "listening")
            self.assertIsNone(v.mic_status(42.3))
            self.assertEqual(v.poll(43.0), "listening")
            self.assertEqual(v.mic_status(43.0), (-1, 0))
        with patch.object(io.time, "monotonic", return_value=43.1):
            self.assertIsNone(v.take_caption())
        self.assertEqual(v.mic_status(43.2), (0, 0))

    def test_split_interrupt_status_and_instant_listen_do_not_lose_reason(self):
        v = worker()
        with patch.object(
            io.os,
            "read",
            side_effect=[
                b"speaking\ninterrupted_a",
                b"uto\nlistening\n",
                b"speaking\n",
                b"interrupted\n",
            ],
        ):
            self.assertEqual(v.poll(40.0), "speaking")
            self.assertEqual(v.poll(41.0), "listening")
            self.assertEqual((v.cut_status, v.cut_until), ("interrupted_auto", 42.5))
            self.assertEqual(v.poll(41.5), "speaking")
            self.assertLess(v.cut_until, 41.5)
            self.assertEqual(v.poll(45.0), "interrupted")
            self.assertEqual((v.cut_status, v.cut_until), ("interrupted", 46.5))

    @unittest.skipUnless(
        hasattr(socket, "SOCK_SEQPACKET") and hasattr(socket, "AF_UNIX"), "Linux packets"
    )
    def test_unix_transport_no_text_affecting_mic(self):
        left, right = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        with left, right:
            left.setblocking(False)
            v = worker()
            v.video = left
            for packet in (b"M\x00\x00", b"Pfirst", b"M\x4b\x03", b"C"):
                right.send(packet)
            self.assertEqual(v.take_caption(), ("pet", ""))
            self.assertEqual(v.mic_status(io.time.monotonic()), (75, 3))


class Artwork(unittest.TestCase):
    def setUp(self):
        ui._clear_call()
        self.addCleanup(ui._clear_call)

    def test_only_the_meter_rect_changes_without_chrome_redraw(self):
        a = draw((0, 2))
        b = draw((75, 7))
        self.assertEqual(ui._call_surface.cache_info().misses, 1)
        self.assertTrue(ui._caption_band.pixels)
        box = ImageChops.difference(a, b).getbbox()
        self.assertTrue(
            box
            and box[0] >= RECT[0]
            and box[1] >= RECT[1]
            and box[2] <= RECT[2]
            and box[3] <= RECT[3]
        )
        self.assertEqual(a.crop(ui._SHARE).tobytes(), b.crop(ui._SHARE).tobytes())
        self.assertEqual(ui.mic_key((100, 1)), (21, 1))
        self.assertEqual(ui.mic_key((0, 0)), (0, 0))
        self.assertEqual(ui.mic_key((78, 1)), ui.mic_key((79, 1)))
        self.assertTrue(draw((78, 1)).tobytes() == draw((79, 1)).tobytes())

    def test_distinct_waiting_quiet_activity_transport_and_stale_states(self):
        states = (None, (-1, 0), (0, 0), (0, 2), (0, 6), (61, 6), (61, 7), (61, 15))
        self.assertEqual(len({draw(m).crop(RECT).tobytes() for m in states}), len(states))
        for state in ("preparing", "connecting"):
            self.assertTrue(draw(None, state).tobytes() == draw((76, 7), state).tobytes())
        self.assertTrue(draw(None, sheet="talk").tobytes() == draw((76, 7), sheet="talk").tobytes())
        self.assertNotEqual(
            draw(None, "interrupted_auto").tobytes(), draw(None, "interrupted").tobytes()
        )

    def test_all_labels_fit_and_meter_cache_is_bounded(self):
        texts = set()
        original = ui._text

        def label(d, x, y, msg, size, color, width, *args, **kwargs):
            self.assertLessEqual(ui._font(size).getlength(msg), width, msg)
            texts.add(msg)
            return original(d, x, y, msg, size, color, width, *args, **kwargs)

        with patch.object(ui, "_text", label):
            for mic in (None, (-1, 0), (0, 0), (0, 2), (78, 7), (77, 15)):
                draw(mic, caption="")
            draw((41, 3), "interrupted_auto", caption="")
            draw((41, 3), "interrupted", caption="")
        for msg in (
            "已发送",
            "云端有响应",
            "音频有延迟",
            "检测到声音",
            "麦克风安静",
            "收音未更新",
            "已手动打断",
            "检测到插话",
            "等待响应",
            "待发送",
        ):
            self.assertIn(msg, texts)
        self.assertLessEqual(ui._mic_base.cache_info().currsize, 4)
        self.assertEqual(ui._mic_tile.cache_info().currsize, 1)
        self.assertNotIn(PREVIEW[7000:7300], ui._mic_tile(4, 7))
        ui._clear_call()
        self.assertEqual(ui._mic_base.cache_info().currsize, 0)
        self.assertEqual(ui._mic_tile.cache_info().currsize, 0)

    def test_same_pixels_across_native_and_portable_paths(self):
        def compositor(base, preview, mask, pet, band, meter):
            template = Image.frombytes("RGB", (640, 480), base)
            self.assertNotIn(PREVIEW[3000:3400], base)
            self.assertNotIn(PREVIEW[3000:3400], meter)
            template.paste(
                Image.frombytes("RGB", (192, 144), preview),
                (35, 91),
                Image.frombytes("L", (192, 144), mask),
            )
            template.paste(Image.frombytes("RGB", (140, 144), pet), (237, 91))
            if band:
                template.paste(Image.frombytes("RGB", (640, 101), band), (0, 259))
            if meter:
                template.paste(Image.frombytes("RGB", (210, 102), meter), (392, 132))
            return template.tobytes()

        def previous(*args):
            return compositor(*args, b"")

        for mic in ((0, 2), (30, 3), (-1, 0), (98, 15)):
            reference = draw(mic).tobytes()
            for active, legacy in ((None, None), (None, previous), (compositor, previous)):
                ui._clear_call()
                with patch.object(ui, "_panel44", active), patch.object(ui, "_panel36", legacy):
                    self.assertTrue(draw(mic, packed=True) == reference)


class LifeCycle(unittest.TestCase):
    def test_live_without_camera_refresh_and_releasing_meter(self):
        env = video.DesktopVideo()
        self.addCleanup(env.doCleanups)
        env.setUp()
        env.worker.take_caption.return_value = None
        env.worker.take_pose.return_value = ""
        env.worker.mic_status.return_value = (11, 2)
        env.start()
        b = env.b

        def show():
            return b.picture(env.screen, packed=True)

        with patch.object(ui, "detail", wraps=ui.detail) as draw_live:
            low = show()
            self.assertIsNone(show())
            env.worker.mic_status.return_value = (78, 7)
            self.assertNotEqual(low, show())
            env.worker.mic_status.return_value = (79, 7)
            self.assertIsNone(show())
            env.worker.cut_status = "interrupted_auto"
            env.worker.cut_until = env.f.clock() + 1.5
            self.assertIsNotNone(show())
            self.assertEqual(draw_live.call_args.args[3], "interrupted_auto")
            env.f.step(1.6)
            self.assertIsNotNone(show())
            self.assertEqual(draw_live.call_args.args[3], "listening")
        b.leave()
        self.assertFalse(b.last_frame)
        self.assertEqual(ui._mic_tile.cache_info().currsize, 0)


if __name__ == "__main__":
    unittest.main()
