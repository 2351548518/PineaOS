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
    import workspace_run as w

    cmd = "新建 记录.txt 内容为 hello 然后追加 world 然后读取 记录.txt 然后执行 wc -c 记录.txt"
    text = w.run("1", cmd)
    assert "hello\\nworld".replace("\\n", "\n") in text and text.strip().endswith("11"), text[-90:]
    assert h.call("files", op="read", name="记录.txt")["text"] == "hello\nworld"
    try:
        w.run("1", cmd)
    except ValueError:
        pass
    else:
        raise AssertionError("duplicate create")
    assert h.call("files", op="read", name="记录.txt")["text"] == "hello\nworld"
    print(
        "PASS create, append, read, isolated wc returns 11, duplicate create does not change content"
    )
    monitored = w.run("1", "在终端执行 free -m 然后执行 df -h")
    assert "Mem:" in monitored and "/" in monitored
    print("PASS isolated free and df, both commands returned to foreground")
    import agent_context as ctx
    import agent_memory

    ctx.DATA = h.DATA
    ctx.UI = h.DATA / "ui"
    assert "仅本地" in ctx.local_command(1, "记住：测试偏好")
    assert not ctx.context(1)
    assert "第 1" in ctx.local_command(1, "允许模型使用第 1 条记忆")
    assert "测试偏好" in ctx.context(1) and not ctx.context(2)
    assert (
        voice.invoke("m1", "go_memory", dict(op="get", id=1, utterance="读取我的记忆"))["text"]
        == "测试偏好"
    )
    assert (
        voice.invoke("s1", "go_skill", dict(op="load", name="screen", utterance="读取操作技能"))[
            "name"
        ]
        == "screen"
    )
    assert ctx.slash(1, "/screen 中文测试")["arguments"] == "中文测试"
    ctx.local_command(1, "关闭记忆")
    assert not ctx.context(1) and ctx.model_tool(1, "skill", dict(op="list"))["skills"]
    ctx.local_command(1, "开启记忆")
    assert "新增 1" in agent_memory.import_document(
        ctx.DATA, 1, "导入 CLAUDE.md", lambda *a, **k: dict(text="文档测试")
    )
    assert "文档测试" not in ctx.context(1)
    import agent_store
    import zipfile

    ctx.UI.mkdir()
    (ctx.UI / "inbox").mkdir()
    with zipfile.ZipFile(ctx.UI / "inbox" / "demo.zip", "w") as zf:
        zf.writestr("demo/SKILL.md", "---\nname: demo\ndescription: 测试\n---\n本地示例 $ARGUMENTS")
        zf.writestr("demo/references/guide.md", "无须上传的测试参考")
    assert "导入" in ctx.local_command(1, "导入技能 demo.zip")
    assert "启用" in ctx.local_command(1, "启用技能 demo")
    assert "无须上传" in ctx.local_command(1, "查看参考 demo references/guide.md")
    request = agent_store.queue_guide(
        ctx.DATA, 1, ctx.slash(1, "/demo 样例"), lambda route, **kw: kw
    )
    assert "本地示例" not in request["text"]
    assert "本地示例 样例" in agent_store.take_guide(ctx.DATA, 1, request["text"])["guide"]
    assert "无须上传" not in (ctx.DATA / "skills-shared-1.json").read_text()
    print("PASS staged ZIP package, frozen skill, private reference, one-time guide")
    assert "error" in voice.invoke("neg", "go_info", dict(utterance="不要打开相机也不要拍照"))
    print(
        "PASS private memory, model opt-in, session boundary, skill tool, slash, import, negative"
    )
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
