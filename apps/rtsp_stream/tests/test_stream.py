"""Pure synthetic camera, encoder, socket and port stubs. Never import real Maix."""

import importlib.util, json, sys, types, unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
app = Path(__file__).resolve().parents[1] / "app"
spec = importlib.util.spec_from_file_location("stream_adapter", app / "stream_adapter.py")
s = importlib.util.module_from_spec(spec)
spec.loader.exec_module(s)
ns = types.SimpleNamespace
sample = "rtmp://example.test:1936/live/dummy?mode=1"


class Session(unittest.TestCase):
    def setUp(self):
        self.events = []

        def record(k):
            def f(*args, **opts):
                self.events.append(k)
                return 0

            return f

        self.server = ns(
            bind_camera=record("picture"),
            bind_audio_recorder=record("sound"),
            start=record("start"),
            stop=record("stop"),
            get_urls=lambda: ["rtsp://10.0.0.2:8554/live", "http://10.0.0.2:8000/"],
        )
        self.ctor = Mock(return_value=self.server)
        camera = ns(
            get_sensor_size=lambda: (2560, 1440),
            add_channel=lambda *a: ns(close=record("preview")),
            close=record("source"),
        )
        self.maix = ns(
            image=ns(Format=ns(FMT_RGB888=1, FMT_YVU420SP=2)),
            camera=ns(Camera=Mock(return_value=camera)),
            audio=ns(Recorder=Mock(return_value=ns(close=record("mic")))),
            rtsp=ns(Rtsp=self.ctor),
            rtmp=ns(Rtmp=self.ctor),
            webrtc=ns(
                WebRTC=self.ctor,
                WebRTCStreamType=ns(WEBRTC_STREAM_H264=3, WEBRTC_STREAM_H265=4),
                WebRTCRCType=ns(WEBRTC_RC_CBR=5, WEBRTC_RC_VBR=6),
            ),
        )
        self.guard = patch.dict(sys.modules, {"maix": self.maix})
        self.guard.start()
        self.addCleanup(self.guard.stop)
        self.cfg = "1 2 1 1 0" if s.MODE == "webrtc_stream" else "0 1 0 0 1"

    def test_initial_is_inert(self):
        d = s.StreamAdapter()
        self.assertIsNone(d.read())
        self.assertEqual(d.request("stream", "9 0 0 0 1"), ("stream", "error"))
        self.assertIsNone(d.ctrl)
        self.maix.camera.Camera.assert_not_called()
        self.maix.audio.Recorder.assert_not_called()
        d.close()

    def test_protocol_lifetime(self):
        e = s.Engine()
        urls = e.start(self.cfg, sample)
        e.close()
        e.close()
        if s.MODE == "rtmp_live":
            self.assertEqual(urls, [])
            self.assertEqual(
                self.ctor.call_args.args, ("example.test", 1936, "live", "dummy?mode=1", 2000000)
            )
        if s.MODE == "rtsp_stream":
            self.ctor.assert_called_once_with(bitrate=2000000)
        if s.MODE == "webrtc_stream":
            self.assertEqual(
                self.ctor.call_args.kwargs,
                dict(stream_type=4, rc_type=6, bitrate=4000000, gop=15, stun_server=""),
            )
            self.assertEqual(self.events, ["picture", "start", "stop", "preview", "source"])
            self.maix.audio.Recorder.assert_not_called()
        else:
            self.assertEqual(
                self.events, ["picture", "sound", "start", "stop", "mic", "preview", "source"]
            )

    def test_startup_failure_cleanup(self):
        e = s.Engine()
        self.server.start = lambda: 2
        with self.assertRaises(OSError):
            e.start(self.cfg, sample)
        e.close()
        self.assertLess(self.events.index("stop"), self.events.index("preview"))
        self.assertEqual(self.events[-1], "source")

    def test_private_channel_and_cleanup(self):
        d = s.StreamAdapter()
        d.ctrl = Mock()
        d.buf = Mock()
        d.child = Mock()
        d.deadline = float("inf")
        d.scanning = True
        d.ctrl.recv.return_value = json.dumps(["target", sample]).encode()
        process = d.child
        self.assertEqual(d.read(), ("stream", "target\nexample.test:1936"))
        process.wait.assert_called_once()
        self.assertIsNone(d.buf)
        self.assertIsNone(d.child)
        self.assertTrue(d._target)
        d.close()
        self.assertEqual(d._target, "")

    def test_timeout(self):
        d = s.StreamAdapter()
        d.ctrl = Mock()
        d.child = Mock()
        self.assertEqual(d.read(), ("stream", "timeout"))
        self.assertIsNone(d.ctrl)

    def test_validate_config(self):
        for x in ("-1 2 0 0 1", "1 99 0 0 1", "2 2 9 8 0", "1 2 0 0 9"):
            with self.assertRaises(ValueError):
                s._config(x)
        for url in (
            "https://example.test/live/abc",
            "rtmp://me@example.test/foo/bar",
            "rtmp://example.test/live/",
            "rtmp://example.test:0/foo/bar",
            "rtmp://example.test/x/y\n",
        ):
            with self.assertRaises(ValueError):
                s._parse(url)


if __name__ == "__main__":
    unittest.main()
