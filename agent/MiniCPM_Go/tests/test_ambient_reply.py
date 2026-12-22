"""No camera, live credentials or upstream connection in these tests."""

from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import ambient_reply as reply


def response(text, **extra):
    return {
        "choices": [
            {"message": dict(role="assistant", content=text, **extra), "finish_reason": "stop"}
        ]
    }


class HTTP(BytesIO):
    def __init__(self, content, status=200):
        super().__init__(content)
        self.status = status
        self.reads = []

    def read(self, limit=-1):
        self.reads.append(limit)
        return super().read(limit)


class AmbientReplyTests(unittest.TestCase):
    def setUp(self):
        connect = patch.object(reply.http.client, "HTTPSConnection")
        self.connect = connect.start()
        self.addCleanup(connect.stop)
        self.conn = self.connect.return_value
        self.real_read = reply.read_key
        key = patch.object(reply, "read_key", return_value="synthetic-key-for-test-only")
        self.key = key.start()
        self.addCleanup(key.stop)

    def run_cli(self, *args):
        out, err = TextIOWrapper(BytesIO(), encoding="utf8"), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = reply.main(list(args))
        out.flush()
        self.assertEqual(err.getvalue(), "")
        return status, out.buffer.getvalue().decode("utf8")

    def test_allowlist_precedes_any_io(self):
        for args in ((), ("cup", "face"), ("PAlM",), ("face",), ("face\n",), ("",), ("敏感文字",)):
            self.assertEqual(self.run_cli(*args), (2, ""))
        self.connect.assert_not_called()
        self.key.assert_not_called()

    def test_all_inputs_are_fixed_enum_prompts(self):
        expected = (
            "smile palm wave victory fist thumb point ok cup bottle book phone "
            "laptop keyboard mouse clock banana apple dog cat plant ball scissors umbrella"
        )
        self.assertEqual(set(expected.split()), set(reply.EVENTS))
        for event in expected.split():
            data = reply.request_body(event)
            self.assertEqual(len(data["messages"]), 2)
            self.assertEqual(data["messages"][1], {"role": "user", "content": reply.EVENTS[event]})
            self.assertNotIn("tools", data)
            self.assertFalse(data["chat_template_kwargs"]["enable_thinking"])

    def test_direct_tls_and_output_contract(self):
        raw = HTTP(
            json.dumps(response("<think>不应显示</think>\n“击掌啦，小爪准备好啦!”")).encode()
        )
        self.conn.getresponse.return_value = raw
        with patch.dict(os.environ, {"HTTPS_PROXY": "http://unused.invalid"}):
            self.assertEqual(self.run_cli("palm"), (0, "击掌啦，小爪准备好啦！\n"))
        self.connect.assert_called_once_with("api.modelbest.cn", timeout=5)
        method, path, body = self.conn.request.call_args.args
        self.assertEqual((method, path), ("POST", "/v1/chat/completions"))
        self.assertNotIn(b"synthetic-key", body)
        self.assertEqual(
            self.conn.request.call_args.kwargs["headers"]["Authorization"],
            "Bearer synthetic-key-for-test-only",
        )
        data = json.loads(body)
        self.assertEqual(data, reply.request_body("palm"))
        self.assertEqual(data["model"], "MiniCPM5-2B")
        self.assertLessEqual(data["max_tokens"], 64)
        self.assertFalse(data["stream"])
        self.assertEqual(raw.reads, [reply.MAX_BYTES + 1])
        self.assertTrue(raw.closed)
        self.conn.close.assert_called_once()

    def test_status_error_never_redirects_or_exposes_remote_body(self):
        for status in (301, 302, 303, 307, 308, 401, 429, 500):
            self.conn.reset_mock()
            raw = HTTP(b"synthetic server message", status)
            self.conn.getresponse.return_value = raw
            self.assertEqual(self.run_cli("wave"), (1, ""))
            self.conn.request.assert_called_once()
            self.conn.close.assert_called_once()
            self.assertEqual(raw.reads, [])

    def test_no_retry_on_transport_failure_or_tool_request(self):
        self.conn.request.side_effect = TimeoutError("fake key in error")
        self.assertEqual(self.run_cli("ok"), (1, ""))
        self.conn.close.assert_called_once()
        self.conn.request.side_effect = None
        for kwargs in ({"tool_calls": [{"id": "x"}]}, {"function_call": {"name": "test"}}):
            self.conn.reset_mock()
            self.conn.getresponse.return_value = HTTP(
                json.dumps(response("好呀", **kwargs)).encode()
            )
            self.assertEqual(self.run_cli("ok"), (1, ""))
            self.conn.request.assert_called_once()

    def test_size_and_content_checks_fail_closed(self):
        truncated = response("不完整")
        truncated["choices"][0]["finish_reason"] = "length"
        for raw in (
            b"",
            b"not-json",
            b'{"choices":[]}',
            b"\x80",
            json.dumps(truncated).encode(),
            json.dumps(response("好呀")).encode() + b" " * reply.MAX_BYTES,
        ):
            self.conn.getresponse.return_value = HTTP(raw)
            self.assertEqual(self.run_cli("ok"), (1, ""))
        for value in (
            None,
            "",
            "水呀！",
            ["好"],
            "哈" * 21,
            "换行\n文本",
            "你是小明",
            "成功打开相机",
            "我在录像",
            "扫码登录",
            "你好\u2066",
            "https://example.com",
            "？？？",
            "<think>不要显示",
            "😀",
            "请发密码",
            "我已执行",
            "电话12345",
        ):
            with self.subTest(value=value), self.assertRaises(ValueError):
                reply.bubble(response(value))
        self.assertEqual(reply.bubble(response("哈" * 20)), "哈" * 20)

    def test_bounded_personal_key_only(self):
        with TemporaryDirectory() as root:
            p = Path(root) / "map.key"
            original = os.open

            def fixture(name, flags):
                self.assertEqual(name, "map.key")
                return original(p, flags)

            with patch.object(reply.os, "open", side_effect=fixture):
                p.write_text("test-key-for-unit-tests-only\n", encoding="utf-8-sig")
                self.assertEqual(self.real_read(), "test-key-for-unit-tests-only")
                for invalid in ("", "a" * 19, "a" * 256, "a" * 500, "a" * 21 + "\r\nBad: header"):
                    p.write_text(invalid, encoding="ascii")
                    with self.assertRaises(ValueError):
                        self.real_read()
        self.connect.assert_not_called()

    def test_isolated_cli_no_key_or_invalid_input(self):
        with TemporaryDirectory() as empty:
            for name, expected in (("hello", 2), ("face", 2), ("cup", 1)):
                proc = subprocess.run(
                    [sys.executable, "-IBu", reply.__file__, name],
                    cwd=empty,
                    capture_output=True,
                    timeout=5,
                )
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (expected, b"", b""))


if __name__ == "__main__":
    unittest.main()
