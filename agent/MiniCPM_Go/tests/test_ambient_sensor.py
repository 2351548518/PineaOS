"""Software-only desktop camera policy and lifecycle tests."""

from pathlib import Path
import socket
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch
import weakref

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1] / "app")]
import ambient_sensor as sensor
from test_pet_vision import Board, Image, face, hand, rocking_hand
import pet_vision


def thing(i=41, confidence=0.75, side=100):
    return NS(class_id=i, score=confidence, w=side, h=side)


class Scene(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.board.happy = [(1, 0.93)]
        yolo = self.board.make("YOLO26")
        self.board.maix.nn.YOLO26 = lambda path, **kw: yolo(model=path, **kw)
        sdk = patch.dict(sys.modules, {"maix": self.board.maix})
        sdk.start()
        self.addCleanup(sdk.stop)
        self.hands, self.faces, self.objects = [], [], []
        self.e = sensor.Engine(clock=lambda: self.board.time)
        self.addCleanup(self.e.close)
        self.e.hand._detector.detect = lambda *a, **kw: self.hands
        self.e.face._detector.detect = lambda *a, **kw: self.faces
        self.e.objects.detect = lambda *a, **kw: self.objects

    def frames(self, n):
        out = []
        for _ in range(n):
            event = self.e.step(Image())
            self.board.time += self.e.interval
            if event:
                self.assertIn(event, sensor.EVENTS)
                out.append(event)
        return out

    def test_default_auto_exposure_no_manual_rate(self):
        # Calling Camera.set_fps on this board silently sets fixed exposure.
        import inspect

        self.assertNotIn(".set_fps(", inspect.getsource(sensor.run))

    def test_short_hand_after_idle_and_wave_unlock(self):
        self.frames(160)
        self.hands = [hand("palm")]
        start = self.board.time
        self.assertEqual(self.frames(7), ["palm"])
        self.assertLess(self.board.time - start, 0.5)
        self.hands = []
        self.frames(20)
        events = []
        for x in (0, 80, 130, 60, 0):
            self.hands = [hand("palm", x)]
            events.extend(self.frames(1))
        self.assertEqual(events, ["wave"])
        self.assertEqual(self.frames(33), ["palm"])
        for x in (80, 130, 60, 0):
            self.hands = [hand("palm", x)]
            events.extend(self.frames(1))
        self.assertEqual(events, ["wave", "wave"])

    def test_fixed_50ms_search_tracking_and_release(self):
        for scene in ([], [hand("thumb")], []):
            self.hands = scene
            start = self.board.time
            for _ in range(80):
                self.frames(1)
                self.assertEqual(self.e.interval, 0.05)
            self.assertAlmostEqual(self.board.time - start, 4.0)

    def test_cooldown_between_reversals(self):
        result = []
        for _ in range(3):
            for x in (0, 90, 135, 80, 0, 0, 0, 0, 0, 0):
                self.hands = [hand("palm", x)]
                result.extend(self.frames(1))
        self.assertEqual(result, ["wave"] * 3)

    def test_unattended_deep_idle_keeps_hand_latency(self):
        self.frames(160)
        with (
            patch.object(self.e, "_faces", wraps=self.e._faces) as faces,
            patch.object(self.e, "_objects", wraps=self.e._objects) as objects,
            patch.object(self.e, "_hands", wraps=self.e._hands) as hands,
        ):
            for _ in range(240):
                before = faces.call_count + objects.call_count
                self.frames(1)
                self.assertLessEqual(faces.call_count + objects.call_count - before, 1)
            self.assertEqual(hands.call_count, 240)
            self.assertIn(faces.call_count, (10, 11))
            self.assertIn(objects.call_count, (5, 6))
        self.hands = [hand("victory")]
        self.faces = [face()]
        self.objects = [thing()]
        self.assertCountEqual(self.frames(62), ["victory", "face", "cup"])

    def test_quiet_visible_face_can_still_smile(self):
        self.faces = [face()]
        self.assertEqual(self.frames(120), ["face"])
        self.assertEqual(self.e.interval, 0.05)
        self.board.happy = [(0, 0.90)]
        self.assertEqual(self.frames(28), ["smile"])
        self.assertEqual(self.e.interval, 0.05)

    def test_each_pose_once(self):
        for action in ("victory", "fist", "thumb", "point", "ok", "palm"):
            self.hands = [hand(action)]
            self.assertEqual(self.frames(30), [action])

    def test_wave_priority_over_static_palm(self):
        events = []
        for x in (0, 80, 130, 60, 0):
            self.hands = [hand("palm", x)]
            events.extend(self.frames(1))
        self.assertEqual(events + self.frames(10), ["wave"])
        self.hands.clear()
        self.frames(25)
        self.hands = [hand("palm")]
        self.assertEqual(self.frames(8), ["palm"])

    def test_neutral_face_and_smile_edges(self):
        self.faces = [face()]
        self.assertFalse(self.frames(1))
        self.assertEqual(self.frames(35), ["face"])
        self.board.happy = [(0, 0.93)]
        self.assertEqual(self.frames(24), ["smile"])
        self.board.happy = [(1, 0.93)]
        self.assertFalse(self.frames(65))
        self.board.happy = [(0, 0.93)]
        self.assertEqual(self.frames(32), ["smile"])

    def test_smiling_arrival_is_one_event(self):
        self.board.happy = [(0, 0.93)]
        self.faces = [face()]
        self.assertEqual(self.frames(40), ["smile"])
        self.faces.clear()
        self.frames(90)
        self.faces = [face()]
        self.assertEqual(self.frames(36), ["smile"])

    def test_no_single_detection_or_non_allowlisted_output(self):
        self.faces = [face()]
        self.objects = [thing()]
        self.hands = [hand("thumb")]
        self.assertFalse(self.frames(1))
        self.faces.clear()
        self.hands.clear()
        self.objects = [thing(0), thing(-1), thing(101), thing(41, 0.55), thing(15, side=8)]
        self.assertFalse(self.frames(20))

    def test_static_and_new_objects(self):
        self.objects = [thing(41), thing(63, side=160)]
        self.assertEqual(self.frames(35), ["laptop"])
        self.objects.append(thing(73))
        self.assertEqual(self.frames(48), ["book"])
        self.objects.clear()
        self.assertFalse(self.frames(30))
        self.objects.append(thing(73))
        self.assertFalse(self.frames(36))
        self.objects.clear()
        self.frames(200)
        self.objects.append(thing(73))
        self.assertEqual(self.frames(60), ["book"])

    def test_competing_observations(self):
        self.hands = [hand("thumb")]
        self.faces = [face()]
        self.objects = [thing()]
        self.assertCountEqual(self.frames(45), ["face", "thumb", "cup"])

    def test_no_frame_retained_and_no_gallery(self):
        img = Image()
        ref = weakref.ref(img)
        self.e.step(img)
        self.e.close()
        del img
        self.assertIsNone(ref())
        self.assertTrue(all(ref() is None for ref in self.board.live))
        self.assertEqual(
            [k for k, _ in self.board.loads],
            ["HandLandmarks", "YOLOv8", "FaceLandmarks", "Classifier", "YOLO26"],
        )
        with self.assertRaises(RuntimeError):
            self.e.step(Image())

    def test_signals_match_full_game_detector(self):
        # Use two independent trackers and compare summaries for every frame.
        game = pet_vision.Engine("hand", clock=lambda: self.board.time, responsive=True)
        self.addCleanup(game.close)
        game._detector.detect = lambda *a, **kw: self.hands
        partial = hand("palm")
        partial.points[-3:-1] = [-1, -1]
        frames = [[]] * 40 + [[partial], [partial, hand("palm")]] + [[]] * 20
        for action in ("fist", "point", "thumb", "victory", "palm", "ok"):
            frames.extend([[hand(action)]] * 12 + [[]] * 10)
        frames.extend([[hand("palm", x)] for x in [0, 20, 90, 40, 10]])
        frames.extend([[]] * 10 + [[rocking_hand(i)] for i in [0, 20, 35, 16, 0, -24]])
        for row in frames:
            self.board.time += 0.05
            self.hands = row
            full = game.step(Image())
            if "bbox" in full:
                expected = "hand" if full["event"] == "idle" else full["event"]
            else:
                expected = "partial" if full.get("partial") else ""
            signal = self.e.hand.ambient(Image(), self.board.time)
            self.assertEqual(signal, expected)
            if signal == "palm":
                self.assertEqual(self.e.hand.waving(self.board.time), full["waving"])

    def test_short_face_signals_match_full_game_detector(self):
        game = pet_vision.Engine("smile", clock=lambda: self.board.time)
        self.addCleanup(game.close)
        game._detector.detect = lambda *a, **kw: self.faces
        for x in range(20):
            self.board.time += 0.33
            self.board.happy = [(int(x % 7 < 4), 0.90)]
            self.faces = [face(dx=170 if x == 10 else 0)] if x % 4 else []
            full = game.step(Image())
            expected = "" if "bbox" not in full else "smile" if full["event"] == "smile" else "face"
            self.assertEqual(self.e.face.ambient(Image(), self.board.time), expected)


class Worker(unittest.TestCase):
    def test_preview_uses_one_packet_with_borrowed_bytes_and_releases(self):
        owners = []

        class Thumb:
            def to_bytes(obj, copy):
                self.assertIs(copy, False)
                return memoryview(b"rgb")

        def thumbnail(*args):
            self.assertEqual(args, (192, 144))
            small = Thumb()
            owners.append(weakref.ref(small))
            return small

        def receive(iov):
            self.assertIsNotNone(owners[-1]())
            self.assertEqual(len(iov), 2)
            self.assertEqual(b"".join(iov), b"P5rgb")

        for full in [False, True]:

            def send(iov):
                receive(iov)
                if full:
                    raise BlockingIOError

            try:
                sensor._preview(NS(sendmsg=send), b"P5", NS(resize=thumbnail))
            except BlockingIOError:
                self.assertTrue(full)
            self.assertIsNone(owners[-1]())

    def test_preview_legacy_bindings(self):
        thumb = NS(to_bytes=lambda: b"abc")
        target = []
        frame = NS(resize=lambda *args: thumb)
        sensor._preview(NS(sendmsg=lambda parts: target.append(b"".join(parts))), b"P2", frame)
        sensor._preview(NS(send=target.append), b"P3", frame)
        self.assertEqual(target, [b"P2abc", b"P3abc"])

    def test_control_eof_stops_before_read(self):
        a, b = socket.socketpair()
        with a, b:
            b.close()
            camera = Mock()
            sensor.serve(a, Mock(), camera)
            camera.read.assert_not_called()

    def test_ready_heartbeat_and_only_enum_data(self):
        now, packets = [0.0], []

        def send(data):
            packets.append((now[0], data))
            return len(data)

        link = NS(send=send, setblocking=lambda value: None)

        def stop(link, timeout=0):
            now[0] += timeout
            return now[0] >= 6.1

        # Include an untrusted event. No output may contain its text.
        names = iter(["a private string", "cup"] + [None] * 20)
        e = NS(interval=0.6, step=lambda _: next(names))
        with patch.object(sensor, "_stop", stop):
            sensor.serve(link, e, NS(read=lambda **kw: Image()), lambda: now[0])
        self.assertEqual(packets, [(0, b"ready"), (0.6, b"cup"), (3, b"alive"), (6, b"alive")])

    def test_stalled_camera_fails_bounded(self):
        now = [0.0]

        def stop(link, timeout=0):
            now[0] += timeout
            return False

        camera = Mock()
        camera.read.return_value = None
        with patch.object(sensor, "_stop", stop), self.assertRaises(RuntimeError):
            sensor.serve(Mock(), Mock(), camera, lambda: now[0])
        self.assertEqual(camera.read.call_count, 5)
        camera.read.assert_called_with(block_ms=250)

    def test_error_cleanup_no_exception_details(self):
        camera, engine = Mock(), Mock()
        driver = NS(Camera=lambda *a, **kw: camera)
        link = Mock(family=91, type=23)
        link.send.side_effect = len
        maix = NS(camera=driver, key=Mock(), comm=Mock(), image=Mock())
        with (
            patch.dict(sys.modules, {"resource": Mock(), "maix": maix}),
            patch.object(sensor.socket, "AF_UNIX", 91, create=True),
            patch.object(sensor.socket, "SOCK_SEQPACKET", 23, create=True),
            patch.object(sensor, "_stop", return_value=False),
            patch.object(sensor, "Engine", return_value=engine),
            patch.object(sensor, "serve", side_effect=RuntimeError("sensitive")),
        ):
            sensor.run(link)
        camera.close.assert_called_once_with()
        engine.close.assert_called_once_with()
        link.send.assert_called_once_with(b"error")


if __name__ == "__main__":
    unittest.main()
