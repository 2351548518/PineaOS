"""Go/desktop/SDK foreground protocol. No devices, cloud or user files."""

import json
from pathlib import Path
import sys
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import agent_bridge as ipc
import screen_operator as op
import session


class Handoff(unittest.TestCase):
    def setUp(self):
        t = time.monotonic()
        self.packet = dict(
            op="open",
            tag="a" * 16,
            owner="a" * 16,
            start=t - 0.3,
            origin="go",
            run="b" * 16,
            node="",
            rev=0,
            app="camera",
        )
        self.client = session.Session("minicpm_go")
        self.client.ready = True
        self.client.started = t - 2
        self.client.frames = 1
        self.client.sock = Mock()
        self.host = NS(
            index={"camera": {"managed": True}, "minicpm_go": {"managed": True}, "photos": {}},
            ending=False,
            error=False,
            current=None,
            queued=None,
            flow=None,
            ui=NS(settings=False),
            touch=NS(read=Mock(return_value=(0, 0, False))),
            choose=Mock(),
        )
        self.enterContext(patch.object(ipc, "_tags", []))
        self.enterContext(patch.object(ipc, "_watermark", t - 1))
        self.enterContext(patch.object(ipc, "_consumed", None))
        self.current = self.enterContext(patch.object(ipc, "_current", return_value=1))
        self.enterContext(
            patch.object(ipc, "_read", side_effect=lambda _: json.dumps(self.packet).encode())
        )
        self.enterContext(patch.object(session.select, "select", return_value=([1], [], [])))
        self.enterContext(patch.object(session, "verified", return_value=True))
        self.enterContext(patch.object(session, "sdk_ready", return_value=True))
        self.publish = self.enterContext(patch.object(ipc, "_publish"))
        ipc.release()
        self.addCleanup(ipc.release)

    def step(self, cmd):
        self.client.sock.recv.return_value = cmd
        return self.client.step(None, self.host.touch)

    def live(self):
        live = op.Live(self.packet, 1)
        live.page = Mock(press=None, result=None)
        live.rev = 1
        live.pending = None
        live.before = ({"app": "camera", "title": "相机", "buttons": ["暂停"], "preview": True}, {})
        live.snapshot = Mock(return_value=live.before)
        self.packet.update(
            op="shutter", tag="c" * 16, node="d" * 16, rev=1, start=time.monotonic() - 0.05
        )
        self.current.return_value = 2
        return live

    def test_request_park_then_run(self):
        self.assertTrue(self.step(b'T'))
        self.client.sock.sendall.assert_called_once_with(b'P')
        self.assertFalse(self.step(b'P'))
        self.assertTrue(self.client.parked)
        self.assertTrue(ipc.controls("b" * 16))
        self.assertTrue(op.dispatch(self.host, ipc._read(1), 1))
        self.assertEqual(self.host.queued, "@sequence")
        self.assertEqual(self.host.flow.current(), "camera")

    def test_declined_does_not_reappear_on_desktop(self):
        self.step(b'T')
        self.step(b'F')
        self.assertEqual(self.publish.call_args.args[1], "stop:busy")
        self.assertFalse(ipc.poll(self.host))
        self.assertFalse(self.client.parked)

    def test_no_stale_takeover_when_window_changes(self):
        self.step(b'T')
        self.current.return_value = 2
        self.assertTrue(self.step(b'P'))
        self.assertFalse(self.client.parked)
        self.assertFalse(op.dispatch(self.host, ipc._read(2), 2))
        self.assertEqual(self.publish.call_args.args[1], "stop:busy")

    def test_camera_to_album_keeps_only_this_run(self):
        live = op.Live(self.packet, 1)
        ipc.hold(live.run)

        def camera(_):
            self.assertFalse(ipc.controls(live.run))
            live.ticket()
            self.packet.update(op="home", tag="f" * 16, start=time.monotonic() - 0.1, rev=2)
            self.current.return_value = 2

        self.host.choose.side_effect = camera
        live.advance(self.host)
        self.assertTrue(ipc.controls(live.run))
        self.publish.assert_called_once_with("f" * 16, "done", [], ["home"], 0)
        self.packet.update(
            op="open_photo",
            app="photos",
            tag="e" * 16,
            owner="e" * 16,
            node="c" * 16,
            rev=0,
            start=time.monotonic() - 0.04,
        )
        self.current.return_value = 3
        sdk = Mock()
        receipt = dict(path="private", stamp=[0] * 5)
        sdk.verify_photo.return_value = (receipt, dict(photo="c" * 16, saved=True, indexed=True))
        with (
            patch.object(session, "verified_port", return_value=True),
            patch.object(op, "photos", return_value=sdk),
        ):
            self.assertTrue(op.dispatch(self.host, ipc._read(3), 3))
            self.assertFalse(ipc.controls(live.run))
            self.publish.reset_mock()
            page = Mock()

            def album(name):
                self.assertEqual(name, "photos")
                self.host.flow.enter(page)
                sdk.open_photo.assert_called_once_with(page, receipt)
                self.publish.assert_not_called()
                self.host.flow.shown(name)
                self.assertFalse(self.host.flow.alive())

            self.host.choose.side_effect = album
            self.host.flow.advance(self.host)
            self.publish.assert_called_once()
            proof = json.loads(self.publish.call_args.args[3][0])
            self.assertTrue(proof["displayed"])
            self.assertEqual(proof["photo"], "c" * 16)
            self.assertNotIn("path", proof)

    def test_changed_photo_before_render_never_acknowledges_display(self):
        sdk = Mock()
        sdk.verify_photo.return_value = ({}, dict(photo="c" * 16, saved=True, indexed=True))
        sdk.open_photo.side_effect = RuntimeError("photo replaced")
        with (
            patch.object(session, "verified_port", return_value=True),
            patch.object(op, "photos", return_value=sdk),
        ):
            view = op.PhotoView("c" * 16, self.packet, 1)
            self.host.choose.side_effect = lambda _: view.enter(Mock())
            with self.assertRaises(RuntimeError):
                view.advance(self.host)
            self.publish.assert_called_once_with("a" * 16, "stop:closed", [], [], 0)

    def test_camera_chat_ack_only_when_resumed(self):
        live = op.Live(self.packet, 1)

        def camera(_):
            live.ticket()
            self.packet.update(op="chat", tag="e" * 16, start=time.monotonic() - 0.1, rev=2)
            self.current.return_value = 2

        self.host.choose.side_effect = camera
        live.advance(self.host)
        self.assertEqual(self.host.queued, "@chat63")
        self.publish.assert_not_called()
        self.host.choose.side_effect = lambda _: ipc.chat_shown()
        ipc.resume_chat(self.host)
        self.publish.assert_called_once_with("e" * 16, "done", [], ["chat"], 0)

    def test_user_touch_before_return_suppresses_chat_resume(self):
        live = op.Live(self.packet, 1)

        def camera(_):
            live.ticket()
            live.cancel("touch")
            self.packet.update(op="chat", tag="e" * 16, start=time.monotonic() - 0.1, rev=2)
            self.current.return_value = 2

        self.host.choose.side_effect = camera
        live.advance(self.host)
        self.assertIsNone(self.host.queued)
        self.publish.assert_called_once_with("e" * 16, "stop:closed", [], [], 0)

    def test_no_second_brightness_request_for_an_already_satisfied_goal(self):
        live = self.live()
        live.name = "settings"
        live.page.dirty = False
        live.before = ({"app": "settings", "title": "显示", "local": "70%"}, {})
        live.snapshot.return_value = live.before
        self.packet.update(app="settings", op="brightness", node="70")
        controls = Mock()
        controls.verify_brightness.return_value = 70
        with patch.dict(sys.modules, {"sdk_controls": controls}):
            live.tick(live.page, False)
        controls.verify_brightness.assert_called_once_with(live.page, 70)
        controls.set_brightness.assert_not_called()
        self.assertEqual(json.loads(self.publish.call_args.args[3][0])["rev"], 2)

    def test_photo_card_uses_private_token_not_path(self):
        with patch.object(op, "PhotoView", return_value="surface") as make:
            self.step(b'U' + bytes.fromhex("c" * 16))
            self.client.sock.sendall.assert_called_with(b'K')
            make.assert_called_once_with("c" * 16)
            self.assertEqual(self.client.card63, "surface")
            self.assertFalse(self.step(b'P'))

    def test_home_chat_requires_same_run_and_a_real_frame(self):
        ipc.hold(self.packet["run"])
        self.packet.update(app="minicpm_go", op="chat")
        self.assertTrue(op.dispatch(self.host, ipc._read(1), 1))
        self.publish.assert_not_called()
        self.assertEqual(self.host.queued, "@chat63")
        self.host.choose.side_effect = lambda _: ipc.chat_shown()
        ipc.resume_chat(self.host)
        self.publish.assert_called_once_with("a" * 16, "done", [], ["chat"], 0)
        self.assertFalse(ipc.controls("b" * 16))

    def test_photo_response_tracks_frame_without_path(self):
        live = self.live()
        with patch.object(op, "photos") as module:
            module.return_value.shutter.return_value = dict(
                photo="d" * 16, saved=True, indexed=True
            )
            live.tick(live.page, False)
            live.tick(live.page, False)
            module.return_value.shutter.assert_called_once_with(live.page, "d" * 16)
        proof = json.loads(self.publish.call_args.args[3][0])
        self.assertEqual(proof["rev"], 2)
        self.assertEqual(proof["photo"], "d" * 16)
        self.assertTrue(proof["indexed"] and proof["saved"])
        self.assertNotIn("path", proof)

    def test_user_takes_control_without_being_forced_home(self):
        live = self.live()
        with patch.object(op, "photos") as module:
            live.tick(live.page, True)
            live.tick(live.page, False)
            module.assert_not_called()
        self.assertFalse(live.active)
        self.assertIsNone(live.page.result)

    def test_release_stops_all_agent_input_without_closing_the_app(self):
        live = self.live()
        self.packet.update(op="release", node="")
        live.tick(live.page, False)
        self.assertFalse(live.active)
        self.assertIsNone(live.page.result)
        self.assertTrue(json.loads(self.publish.call_args.args[3][0])["released"])

    def test_no_shutter_on_foreign_run_or_legacy_packet(self):
        live = self.live()
        self.packet["run"] = "f" * 16
        with patch.object(op, "photos") as module:
            live.tick(live.page, False)
            module.assert_not_called()
        self.packet.pop("origin")
        self.packet.pop("run")
        with self.assertRaises(ValueError):
            op.parse51(ipc._read(1))

    def test_check_photo_does_not_change_the_foreground(self):
        live = self.live()
        self.packet.update(app="photos", op="check_photo", owner=self.packet["tag"], rev=0)
        self.packet.pop("origin")
        self.packet.pop("run")
        with patch.object(op, "photos") as module:
            module.return_value.verify_photo.return_value = (
                {},
                dict(saved=True, photo="d" * 16, indexed=True),
            )
            live.tick(live.page, False)
            module.return_value.shutter.assert_not_called()
        self.assertEqual(json.loads(self.publish.call_args.args[3][0])["app"], "photos")
        self.assertTrue(live.active)
        self.assertIsNone(live.page.result)

    def test_level_waits_for_readback_and_the_presented_settings_page(self):
        live = self.live()
        live.name = "settings"
        live.page.dirty = True
        live.before = ({"app": "settings", "title": "显示", "local": "61%"}, {})
        live.snapshot.return_value = live.before
        self.packet.update(app="settings", op="brightness", node="70")
        controls = Mock()
        controls.set_brightness.return_value = 70
        with patch.dict(sys.modules, {"sdk_controls": controls}):
            live.tick(live.page, False)
            self.publish.assert_not_called()
            controls.set_brightness.assert_called_once_with(live.page, 70)
            live.snapshot.return_value = ({"app": "settings", "title": "显示", "local": "70%"}, {})
            live.rendered()
        proof = json.loads(self.publish.call_args.args[3][0])
        self.assertEqual((proof["rev"], proof["local"], proof["verifiedLevel"]), (2, "70%", True))

    def test_level_must_be_explicit_and_in_range(self):
        self.packet.update(app="settings", op="brightness", rev=2)
        for bad in ("0", "9", "101", "70%", "-20", "50.0", ""):
            self.packet["node"] = bad
            with self.assertRaises(ValueError):
                op.parse51(ipc._read(1))


if __name__ == "__main__":
    unittest.main()
