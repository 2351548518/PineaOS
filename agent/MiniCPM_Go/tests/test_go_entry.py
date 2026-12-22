"""The optional compatibility hop must not turn text into a command or inherit arbitrary fds."""

import ast, os, unittest
from pathlib import Path
from unittest.mock import patch


def load_entry():
    tree = ast.parse(
        (Path(__file__).resolve().parents[1] / "tests/fixtures/legacy_ui/main.py").read_text(
            encoding="utf8"
        )
    )
    tree.body = [
        n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "take_compat53"
    ]
    ns = {"os": os}
    exec(compile(tree, "take_compat53", "exec"), ns)
    return ns["take_compat53"]


class CompatEntry(unittest.TestCase):
    @patch.dict(os.environ, {}, clear=False)
    def test_allowlist(self):
        take = load_entry()
        for key, hosted, accepted in [
            ("voice", False, ""),
            ("tasks", True, "tasks"),
            ("ai", True, "ai"),
            ("send", True, ""),
            ("background", True, "background"),
            ("voice", True, "voice"),
        ]:
            os.environ.update(GO_ENTER53=key, GO_DRAFT53="2")
            self.assertEqual(take(hosted), (accepted, ""))
            self.assertEqual(take(True), ("", ""))

    @unittest.skipUnless(hasattr(os, "memfd_create"), "Linux memfd")
    @patch.dict(os.environ, {}, clear=False)
    def test_draft_is_one_shot(self):
        import fcntl

        take = load_entry()
        message = "这是一段尚未发送的文字\n".encode()
        for value, seal, expected in [
            (message, True, message.decode()),
            (message, False, ""),
            (b"x" * 12001, True, ""),
            (b"\xff", True, ""),
        ]:
            fd = os.memfd_create("go53-input", os.MFD_ALLOW_SEALING)
            os.write(fd, value)
            if seal:
                fcntl.fcntl(fd, fcntl.F_ADD_SEALS, 15)
            os.environ.update(GO_ENTER53="compose", GO_DRAFT53=str(fd))
            self.assertEqual(take(True), ("compose", expected))
            with self.assertRaises(OSError):
                os.fstat(fd)
            self.assertEqual(take(True), ("", ""))


if __name__ == "__main__":
    unittest.main()
