"""Host coverage. No device calls, explicit fake transport, no credentials."""

import asyncio, io, json, socket, sys, unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
sys.path.insert(0, str(ROOT / "app"))
import worker_adapter as worker
import inference_adapter as bridge


class LeaseTests(unittest.TestCase):
    def test_playback_failure_releases(self):
        with (
            patch.object(worker.device, "acquire") as grant,
            patch.object(worker.device, "release") as release,
            patch.object(worker, "emit"),
            patch.object(worker.subprocess, "run", side_effect=OSError),
        ):
            self.assertRaises(OSError, worker.run, "play", "", b"", None)
            grant.assert_called_once_with("speaker")
            release.assert_called_once_with(grant.return_value)

    def test_record_failure_releases(self):
        with (
            patch.object(worker.device, "acquire") as grant,
            patch.object(worker.device, "release") as release,
            patch.object(worker, "emit"),
            patch.object(worker.subprocess, "run", side_effect=OSError),
            patch.dict(sys.modules, media_diag=Mock()),
        ):
            self.assertRaises(OSError, worker.sample, 1)
            grant.assert_called_once_with("microphone")
            release.assert_called_once_with(grant.return_value)


class UI(unittest.TestCase):
    def test_hangup_gives_worker_eof_before_signals(self):
        for job in ("video", "o5", "casual"):
            page = bridge.Adapter("map_omni_cam2")
            page.job = job
            page.sock, peer = socket.socketpair()
            peer.settimeout(0.2)
            page.proc = Mock()
            page.proc.wait.side_effect = lambda timeout: self.assertEqual(peer.recv(1), b"")
            with peer, patch.object(bridge.os, "killpg", create=True) as kill:
                page.close()
                kill.assert_not_called()
                self.assertIsNone(page.proc)
                self.assertIsNone(page.sock)

    def test_unresponsive_worker_still_has_a_deadline(self):
        page = bridge.Adapter("map_omni_cam2")
        page.job = "video"
        page.sock, peer = socket.socketpair()
        page.proc = Mock(pid=123)
        page.proc.wait.side_effect = [bridge.subprocess.TimeoutExpired("worker", 1.1), 0]
        with peer, patch.object(bridge.os, "killpg", create=True) as kill:
            page.close()
            kill.assert_called_once_with(123, bridge.signal.SIGTERM)

    def setUp(self):
        mute = patch.object(worker, "emit")
        self.emit = mute.start()
        self.addCleanup(mute.stop)

    def test_starts_with_no_devices(self):
        for name in bridge.JOBS:
            page = bridge.Adapter(name)
            self.assertIsNone(page.proc)
            self.assertIsNone(page.cam)
            self.assertIsNone(page.read())
            page.close()
            page.close()

    def test_unknown_or_confused_job(self):
        page = bridge.Adapter("local_chat")
        with patch.object(bridge.subprocess, "Popen", side_effect=AssertionError("No process")):
            for mode in ("say", "clone", "upload", "o5", "board;ls", "sh", "../"):
                self.assertEqual(page.request("ai", "run\n" + mode + "\ntest")[0], "error")
            self.assertEqual(page.request("ai", "preview")[0], "error")
            self.assertEqual(page.request("ai", "run\nboard\n" + "b" * 400)[0], "error")

    def test_big_models_blocked_on_small_board(self):
        with patch.object(bridge, "capacity", return_value=1):
            for job in bridge.HEAVY:
                name = next(n for n, v in bridge.JOBS.items() if job in v)
                self.assertIn("4 GB", bridge.Adapter(name)._run(job, "x")[1])

    def test_missing_input_cannot_go_online(self):
        page = bridge.Adapter("map_vision_cam2")
        self.assertEqual(page._run("small", "test")[0], "error")
        vox = bridge.Adapter("map_voxcpm_cam2")
        self.assertEqual(vox._run("clone", "test")[0], "error")
        self.assertEqual(vox._run("play", "")[0], "error")

    def test_arithmetic_sandbox(self):
        self.assertTrue(worker.board("640 * 480 * 3 / 1024").endswith("900"))
        self.assertIn("无法", worker.arithmetic("1/0"))
        self.assertIn("无法", worker.arithmetic("2**10000"))
        self.assertEqual(worker.arithmetic("eval('1+2')"), "")
        self.assertNotIn("2020", worker.board("hello"))

    def test_local_art(self):
        for p in ("晚霞", "蓝色月夜", "清晨森林"):
            pic = worker.art("scene", p, b"")
            self.assertEqual(pic[:2], b"\xff\xd8")
            style = worker.art("style", p, pic)
            self.assertNotEqual(style, pic)
            s = bridge.Adapter("image_generation")
            s.pic = pic
            w, h, _ = s.media("@picture", 584, 238)
            self.assertLessEqual(w, 584)
            self.assertLessEqual(h, 238)

    def test_ocr_and_score(self):
        conn = Mock()
        conn.complete.side_effect = [("some text", 3), ("score", 1)]
        with patch.object(worker, "map_worker", return_value=conn):
            got = worker.cloud("score", "", b"picture")
        self.assertIn("score", got)
        self.assertIn("some text", got)
        self.assertEqual(conn.complete.call_args_list[0].args[0]["model"], "MiniCPM-OCR-1.0")
        score = conn.complete.call_args_list[1].args[0]
        self.assertEqual(score["model"], "MiniCPM-OCR-Jev")
        self.assertEqual(score["messages"][0]["content"][1]["text"], "some text")

    def test_no_history_sent(self):
        for mode in ("cpm", "small", "large"):
            conn = Mock()
            conn.complete.return_value = ("result", 8)
            with patch.object(worker, "map_worker", return_value=conn):
                self.assertEqual(worker.cloud(mode, "test", b"picture"), "result")
            data = conn.complete.call_args.args[0]
            self.assertEqual(len(data["messages"]), 1)
            self.assertNotIn("tools", data)
            self.assertNotIn("key", data)
            self.assertEqual(
                data["model"],
                {
                    "cpm": "MiniCPM5-2B",
                    "small": "MiniCPM-V-4.7-1B",
                    "large": "MiniCPM-V-4.7-35B-A3B",
                }[mode],
            )

    def test_audio_sse(self):
        for raw in (b"", b"reference"):
            conn = Mock()
            msg = b"RIFFxxxxWAVE0"
            event = {"type": "speech.audio.delta", "audio": worker.base64.b64encode(msg).decode()}
            conn.send.return_value = io.BytesIO(
                b"data:" + json.dumps(event).encode() + b'\ndata:{"type":"speech.audio.done"}\n'
            )
            with patch.object(worker, "map_worker", return_value=conn):
                self.assertEqual(worker.vox("test", raw), msg)
            data = conn.send.call_args.args[1]
            self.assertEqual("ref_audio" in data, bool(raw))
            self.assertEqual(data["model"], "VoxCPM2")

    def test_capture_duration_with_board_slots(self):
        for n in (4, 5):
            codec = Mock()
            codec.decode_capture.side_effect = lambda raw: raw[::4]
            with (
                patch.dict(sys.modules, media_diag=codec),
                patch.object(worker.subprocess, "run") as mic,
            ):
                mic.return_value.stdout = bytes(n * 16000 * 8)
                wav = worker.sample(n)
                self.assertEqual(mic.call_args.args[0][-1], str(n * 2))
                with worker.wave.open(io.BytesIO(wav)) as stream:
                    self.assertEqual(stream.getnframes(), n * 16000)
                mic.return_value.stdout = bytes(n * 16000 * 4)
                with self.assertRaises(worker.Fault):
                    worker.sample(n)

    def test_missing_done_rejected(self):
        conn = Mock()
        conn.send.return_value = io.BytesIO(b"")
        with patch.object(worker, "map_worker", return_value=conn), self.assertRaises(worker.Fault):
            worker.vox("test", b"")

    def test_temporary_media_cleared(self):
        p = bridge.Adapter("map_voxcpm_cam2")
        p.pic = p.pcm = p.wav = b"x"
        p.request("ai", "clear")
        self.assertIsNone(p.pic)
        self.assertIsNone(p.pcm)
        self.assertIsNone(p.wav)
        self.assertIsNone(p.media("@picture", 36, 27))


class FakeMedia:
    def __init__(self):
        self.opened = None
        self.closed = False

    async def open(self, camera):
        self.opened = camera

    async def sample(self, control):
        await asyncio.sleep(10)
        raise AssertionError("unexpected send")

    async def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, tool):
        self.received = [
            {"type": "response.tool_call.done", "tool_call_id": "one", "name": tool},
            {"type": "session.closed"},
        ]
        self.sent = []
        self.tools = None

    async def recv(self):
        return json.dumps(self.received.pop(0))

    async def send(self, row):
        self.sent.append(json.loads(row))

    async def handshake(self, ws, tools, *rest):
        self.tools = [item["name"] for item in tools]

    @asynccontextmanager
    async def connect(self, *args):
        yield self

    def parse_tool(self, event):
        if event.get("error"):
            raise ValueError("Invalid tool frame")
        return event["name"], {"text": "模拟音频"}

    def tool_result(self, cid, result):
        return {"id": cid, "output": result}


class Realtime(unittest.IsolatedAsyncioTestCase):
    async def test_video_hangup_while_connecting_or_streaming(self):
        for early in (True, False):
            conn = FakeConnection("status")
            media = FakeMedia()
            live = Mock()
            live.initial_socket.side_effect = lambda connect, seconds: connect()
            live.DeviceMedia.return_value = media
            a, b = socket.socketpair()
            a.setblocking(False)

            async def wait_for_reply():
                await asyncio.sleep(10)

            conn.recv = wait_for_reply
            with (
                a,
                b,
                patch.dict(sys.modules, live=live, protocol=conn),
                patch.object(worker, "emit"),
                patch.object(worker, "offline"),
            ):
                task = asyncio.create_task(worker.realtime("video", a))
                if not early:
                    await asyncio.sleep(0)
                    self.assertTrue(media.opened)
                b.shutdown(socket.SHUT_WR)
                await asyncio.wait_for(task, 1)
                self.assertEqual(bool(media.opened), not early)
                self.assertTrue(media.closed)
                self.assertEqual(conn.sent, [{"type": "session.close"}])

    async def simulate(self, mode, tool, prefix=()):
        conn = FakeConnection(tool)
        conn.received[:0] = prefix
        media = FakeMedia()
        live = Mock()
        live.initial_socket.side_effect = lambda connect, seconds: connect()
        live.DeviceMedia.return_value = media
        a, b = socket.socketpair()
        a.setblocking(False)
        captured = io.BytesIO()
        with worker.wave.open(captured, "wb") as stream:
            stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            stream.writeframes(bytes(160000))
        with (
            a,
            b,
            patch.dict(sys.modules, live=live, protocol=conn),
            patch.object(worker, "emit"),
            patch.object(worker, "offline"),
            patch.object(worker, "sample", return_value=captured.getvalue()),
            patch.object(worker, "board", return_value="ok") as board,
        ):
            result = await worker.realtime(mode, a)
        self.assertTrue(media.closed)
        return conn, media.opened, result, board.called

    async def test_only_explicit_tool_mode_can_read_status(self):
        for mode in ("o5", "video", "casual"):
            conn, camera, result, called = await self.simulate(mode, "status")
            self.assertEqual(called, mode == "o5")
            self.assertEqual(conn.tools, ["clock", "status"] if mode == "o5" else [])
            self.assertEqual(camera, mode == "video")
            self.assertIsNone(result)
            self.assertEqual(conn.sent[0]["output"], "ok" if mode == "o5" else "不可用")

    async def test_unparseable_tool_does_not_close_an_established_call(self):
        broken = dict(type="response.tool_call.done", name="status", error="parse error")
        conn, _, _, accessed = await self.simulate(
            "o5", "unknown", [broken, dict(broken, tool_call_id="bad")]
        )
        self.assertFalse(accessed)
        self.assertEqual(conn.sent[-1], {"type": "session.close"})
        self.assertEqual([packet["id"] for packet in conn.sent[:-1]], ["bad", "one"])
        self.assertTrue(all(packet["output"] == "不可用" for packet in conn.sent[:-1]))

    async def test_cloud_dictation_does_not_open_live_media(self):
        for mode in ("heard", "transcribe"):
            conn, camera, result, called = await self.simulate(mode, "transcribe")
            self.assertEqual(conn.tools, ["transcribe"])
            self.assertFalse(called)
            self.assertIsNone(camera)
            self.assertEqual(result, "模拟音频")


if __name__ == "__main__":
    unittest.main()
