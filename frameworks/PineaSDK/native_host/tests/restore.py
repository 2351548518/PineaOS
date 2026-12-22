"""Exercise v59 rollback on throwaway program copies. No live paths or service restarts."""

from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

assert __debug__
sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_host as rel
import verify_buddy

with tempfile.TemporaryDirectory(prefix="test59-") as tmp:
    root = Path(tmp).resolve(strict=True)
    board = root / "desk-state"
    board.write_text("1 home\n")
    front = root / "test-front"
    front.write_bytes(b"fixture")
    sdk = root / "pages"
    for folder in (root / "desk", sdk / "sdk", sdk / "settings"):
        folder.mkdir(parents=True, mode=0o700)
    # All destinations and the front-end probe point into this private directory.
    with (
        patch.object(rel, "live", sdk),
        patch.multiple(rel.r, D=root / "desk", FRONT=front, restart=lambda t: None),
        patch.multiple(rel.v, BOARD=board, system=lambda *a: "active"),
        patch.object(verify_buddy, "maintenance", nullcontext),
        patch.multiple(rel.release, ready=lambda *a: (1,), quiet=lambda *a: None),
        patch.object(rel, "verify", lambda root: None),
    ):
        assert all(rel.path(sdk, name).resolve().is_relative_to(root) for name in rel.files)
        before = rel.saved()
        for i, blob in enumerate(before):
            rel.replace(i, blob)
        assert rel.sha(rel.read(sdk)) == rel.old
        rel.change(False)
        assert rel.sha(rel.read(sdk)) == rel.new
        rel.change(True)
        assert rel.read(sdk) == before

        def fail_on_third(p, data, mode, guard=None):
            assert p.is_relative_to(root)
            if p.name == "settings_adapter.py" and guard:
                raise OSError("Synthetic write failure")
            return write(p, data, mode, guard)

        write = rel.v.atomic
        with patch.object(rel.v, "atomic", fail_on_third):
            try:
                rel.change(False)
            except OSError as exc:
                assert str(exc) == "Synthetic write failure"
            else:
                raise AssertionError("Fault was not injected")
        assert rel.read(sdk) == before
        assert not rel.path(sdk, rel.files[0]).exists()
        # An interruption after two successful writes leaves a mixed state.
        for i, blob in enumerate(rel.read(rel.here / "new")[:2]):
            rel.replace(i, blob)
        assert rel.sha(rel.read(sdk)) == rel.new[:2] + rel.old[2:]
        rel.change(True)
        assert rel.read(sdk) == before
        print(
            "PASS temporary files only: normal restore, write failure rollback, mixed version recovery"
        )
