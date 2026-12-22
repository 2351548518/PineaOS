"""Paired-board isolated native queue check. No GUI, device I/O, MAP or real workspace."""

import os
from pathlib import Path
import pwd
import secrets
import socket
import subprocess
import sys
import tempfile
import time

if not __debug__ or sys.argv[1:] not in (["--installed"], ["--stage"]):
    raise SystemExit("Use --installed for the live UI code, --stage for the sibling app directory")
source = (
    Path("/maixapp/apps/minicpm_go")
    if sys.argv[1] == "--installed"
    else Path(__file__).resolve().parents[1] / "app"
)
sys.path.insert(0, str(source))
import harness as h


def exercise():
    assert h.call("timeline")["key"] == "no"
    assert h.execution_mode(1) == "full"
    # Only consume queue tickets. The display/UI consumer is intentionally absent.
    for text in ("怎么打开相机", "不要打开相机", "如果我说打开相机", "打开相机吗？"):
        assert h.direct_app(1, text) is None
    assert not h.call("tasks")["jobs"]
    out = h.direct_app(1, "请帮我打开相机")
    assert out.get("launch") == "camera"
    assert h.call("tasks", op="get", id=out["id"])["state"] == "done"
    voice = h.Harness(1, foreground=True)
    out = voice.invoke("v1", "go_heard", dict(utterance="打开相机"))
    assert out.get("launch") == "camera" and out.get("state") == "done"
    voice.invoke("v2", "go_apps", dict(op="open", app="camera", utterance="打开相机"))
    assert len(h.call("tasks")["jobs"]) == 2
    print("PASS exact text plus foreground voice, fallback, duplicate suppression, no app launched")
    h.set_execution_mode(1, "ask")
    need = h.direct_app(1, "打开相机")
    assert "launch" not in need
    h.set_execution_mode(1, "full")
    assert h.call("tasks", op="get", id=need["id"])["state"] == "review"
    bg = h.Harness(1)
    wait = bg.invoke("b1", "go_apps", dict(op="open", app="camera", utterance="打开相机"))
    assert h.call("tasks", op="get", id=wait["id"])["state"] == "review"
    print("PASS manual mode, existing approvals and background isolation")
    voice.end_turn("")
    out = voice.invoke(
        "f1",
        "go_files",
        dict(op="create", name="proof.md", text="synthetic", utterance="新建 proof.md"),
    )
    assert out.get("state") == "done"
    assert h.call("files", op="read", name="proof.md")["text"] == "synthetic"
    h.call("sessions", op="new", name="isolated")
    assert "error" in voice.invoke(
        "f2", "go_files", dict(op="create", name="x.md", text="x", utterance="新建 x.md")
    )
    assert not h.call("files")["files"]
    print("PASS real per-session file action and stale conversation refusal")


def run():
    account = pwd.getpwnam("minicpm-go")
    os.umask(0o077)
    with tempfile.TemporaryDirectory(prefix="go-queue-test-") as lab:
        h.DATA = Path(lab)
        for role in ("admin", "voice"):
            f = h.DATA / (role + ".token")
            f.write_text(secrets.token_hex(32))
            os.chown(f, account.pw_uid, account.pw_gid)
        os.chown(lab, account.pw_uid, account.pw_gid)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            h.PORT = probe.getsockname()[1]
        proc = subprocess.Popen(
            ["/opt/pineacam/minicpm-go/minicpm-go", str(h.PORT)],
            cwd=lab,
            user=account.pw_uid,
            group=account.pw_gid,
            extra_groups=[],
            env={"PATH": "/usr/bin:/bin"},
        )
        try:
            for _ in range(35):
                assert proc.poll() is None
                if (h.DATA / "go.db").is_file():
                    try:
                        h.call("info")
                        break
                    except ConnectionRefusedError:
                        pass
                time.sleep(0.08)
            assert proc.poll() is None and (h.DATA / "go.db").is_file()
            exercise()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    run()
