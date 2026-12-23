"""Hardware-, credential- and network-free tests of the native media bridge."""

import importlib.util
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

_PATH = Path(__file__).resolve().parents[1] / "app/voice/voice_session.py"
_SPEC = importlib.util.spec_from_file_location("voice54", _PATH)
voice = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(voice)


class TestVoice54(unittest.TestCase):
    def setUp(self):
        self.port = Mock()
        self.port.wait.return_value = False
        self.bg = Mock(ENGINE="talk", GESTURE="gesture")
        self.bg.remaining.return_value = 0
        self.state = {"session": {"id": "42"}, "key": "yes"}

        def call(action, **kw):
            return self.state if action == "timeline" else {"id": "17"}

        self.h = Mock()
        self.h.call.side_effect = call
        self.h.execution_mode.return_value = "full"
        self.h._catalog.return_value = {"camera": "相机", "benchmark": "跑分"}
        self.live = Mock()
        self.live.call = self.h.call
        self.live.BUSY.exists.return_value = False
        replacements = patch.dict(sys.modules, harness=self.h, live=self.live, background=self.bg)
        replacements.start()
        self.addCleanup(replacements.stop)

    def test_agent_confirmation_rechecks_session(self):
        def change(*_):
            self.state["session"]["id"] = "5"
            return True

        self.port.wait.side_effect = change
        with self.assertRaises(ValueError):
            voice.handoff(
                self.port,
                "42",
                ("42", None, None, time.monotonic(), "agent", ("打开设置", "full", True, False)),
            )
        self.port.send.assert_called_once_with("R", "核对 O5 转述后执行", "打开设置")
        self.assertEqual(
            [args.args[0] for args in self.h.call.call_args_list], ["timeline", "timeline"]
        )

    def test_agent_approval(self):
        self.port.wait.return_value = True
        voice.handoff(
            self.port,
            "42",
            ("42", None, None, time.monotonic(), "agent", ("打开设置", "full", True, False)),
        )
        req = self.h.call.call_args.kwargs["request_id"]
        self.assertRegex(req, r"^[0-9a-f]{32}$")
        self.h.call.assert_called_with(
            "agent", op="local", text="agent-goal 打开设置", _sid="42", request_id=req
        )
        self.port.send.assert_called_with("D")

    def test_workspace_decline_revoke_and_approve(self):
        args = dict(utterance="定时提醒", op="add", kind="reminder", text="查看计划", delay=40)
        self.h.voice_workspace_review.return_value = ("新增任务", "查看计划 · 40 秒后")
        proposal = ("42", None, None, time.monotonic(), "workspace", ("go_tasks", args, "full"))
        voice.handoff(self.port, "42", proposal)
        self.h.Harness.assert_not_called()
        self.port.wait.return_value = True
        self.h.execution_mode.side_effect = ["full", "ask"]
        with self.assertRaisesRegex(ValueError, "执行权限已改变"):
            voice.handoff(self.port, "42", proposal)
        self.h.Harness.assert_not_called()
        self.h.execution_mode.side_effect = None
        self.h.Harness.return_value.invoke.return_value = {"state": "queued"}
        voice.handoff(self.port, "42", proposal)
        self.h.Harness.assert_called_once_with("42", foreground=True)
        self.h.Harness.return_value.invoke.assert_called_once_with("reviewed", "go_tasks", args)
        self.port.send.assert_called_with("D")

    def test_agent_dismiss_never_launches(self):
        self.h.execution_mode.return_value = "ask"
        voice.handoff(
            self.port,
            "42",
            ("42", None, None, time.monotonic(), "agent", ("打开设置", "ask", False, True)),
        )
        self.h.call.assert_called_once_with("timeline", op="probe")
        self.port.send.assert_called_with("D")

    def test_toctou_and_expired_handoffs(self):
        for item in [
            ("42", "camera", None, time.monotonic() - 9),
            ("42", "unknown", None, time.monotonic()),
            ("43", "camera", None, time.monotonic()),
            ("42", None, None, time.monotonic(), "agent", ("ok", "ask", False, True)),
        ]:
            with self.assertRaises(ValueError):
                voice.handoff(self.port, "42", item)
        self.port.send.assert_not_called()
        voice.handoff(self.port, "42", ("42", "camera", None, time.monotonic()))
        self.port.send.assert_called_once_with("O", "camera")

    def test_unaccepted_preset_is_cancelled(self):
        with patch.dict(
            sys.modules, gestures=SimpleNamespace(PRESETS={"mode": ("", "benchmark", [])})
        ):
            voice.handoff(self.port, "42", ("42", None, "mode", time.monotonic()))
        self.bg.stop_session.assert_called_once_with("gesture")

    def test_meter(self):
        engine = Mock()
        meter = voice.Meter(engine)
        self.assertEqual(meter.read(False), -1)
        data = b"\0\0" * 8 + b"\xff\x7f" * 8
        meter.packet(data)
        self.assertEqual(meter.read(False), 10)
        self.assertEqual(meter.read(True), 0)
        engine.heard.assert_called_once_with(data)

    def test_channel_escape_and_parent_loss(self):
        sock = Mock()
        ipc = voice.Port(sock, os.getppid() + 1)
        ipc.send("S", "draft\nO\tcamera")
        sock.send.assert_called_with(b"S\tdraft O camera")
        self.assertEqual(ipc.read(), "quit")

    def test_background_retains_bounded_lease(self):
        self.bg.remaining.return_value = 90
        self.port.read.return_value = "quit"
        voice.background_call(self.port, "background", "42")
        self.bg.stop_session.assert_not_called()
        self.bg.remaining.side_effect = [90, 0]
        self.port.read.return_value = "end-bg"
        voice.background_call(self.port, "background", "42")
        self.bg.stop_session.assert_called_once_with("talk")

    def test_no_implicit_camera_or_background(self):
        voice.foreground(self.port, "video", "42")
        self.live.Live.assert_not_called()
        voice.background_call(self.port, "start-bg", "42")
        self.bg.start_talk.assert_not_called()

    def test_muting_interrupting_and_teardown(self):
        self.port.read.side_effect = ["mute", "interrupt", "quit"]
        engine = self.live.Live.return_value
        engine.muted = False
        engine.status, engine.draft, engine.agent_status = "请说话", "回复", ""
        voice.foreground(self.port, "voice", "42")
        engine.start.assert_called_once_with("voice")
        self.assertTrue(engine.muted)
        engine.interrupt.assert_called_once()
        engine.stop.assert_called_once_with(wait=True)
        engine.take_handoff.assert_not_called()

    def test_audio_denies_unfinished_and_bad_id(self):
        for task in ["../wav", "23"]:
            with self.assertRaises(ValueError):
                voice.playback(self.port, task, "42")
        self.live.resources.assert_not_called()


if __name__ == "__main__":
    unittest.main()
