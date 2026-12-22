"""Explicit MAP test of the installed app and service, with an isolated synthetic workspace."""

import os, pwd, time, subprocess, secrets, sys, tempfile
from pathlib import Path

sys.path.insert(0, "/maixapp/apps/minicpm_go")
import extensions, harness
from panel import Panel


def run():
    account = pwd.getpwnam("minicpm-go")
    os.umask(0o077)
    with tempfile.TemporaryDirectory() as lab, tempfile.TemporaryDirectory() as state:
        extensions.STATE = Path(state)
        harness.PORT = 18782
        harness.DATA = Path(lab)
        for role in ("admin", "voice"):
            f = harness.DATA / (role + ".token")
            f.write_text(secrets.token_hex(32))
            os.chown(f, account.pw_uid, account.pw_gid)
        (harness.DATA / "map.key").symlink_to("/var/lib/minicpm-go/map.key")
        os.chown(lab, account.pw_uid, account.pw_gid)
        proc = subprocess.Popen(
            ["/opt/pineacam/minicpm-go/minicpm-go", str(harness.PORT)],
            user=account.pw_uid,
            group=account.pw_gid,
            extra_groups=[],
            cwd=lab,
        )
        try:
            time.sleep(0.35)
            assert proc.poll() is None
            p = Panel(harness.call)
            p.render()
            assert p.sid == "1"
            auth = harness.Harness(p.sid)
            j = auth.invoke(
                "case-051",
                "go_team",
                dict(
                    op="add",
                    team="write",
                    text="为读书会写一句简短的邀请，要包含周五和图书馆。",
                    utterance="用团队写邀请",
                ),
            )
            assert j["state"] == "review"
            job = harness.call("tasks", op="get", id=j["id"])
            assert str(job["verify"]) == "2"
            p.handle(("job", job))
            p.render()
            assert "5 次" in p.item["body"] and p.item["action"][0] == "approve"
            p.tap(246, 356)
            steps = []
            end = time.monotonic() + 98
            while time.monotonic() < end:
                job = harness.call("tasks", op="get", id=j["id"])
                progress = job["output"].split("\n")[0]
                if job["state"] not in ("queued", "running"):
                    break
                if progress and progress not in steps:
                    steps.append(progress)
                time.sleep(0.2)
            print("stages", steps, "state", job["state"], flush=True)
            assert job["state"] == "done", job["output"][:120]
            ans = job["output"].split("——")[0]
            print("answer", ans[:110])
            assert "周五" in ans and "图书馆" in ans
            assert all(
                "【" + s + "】" in job["output"] for s in ("规划", "撰稿人", "文字编辑", "复核")
            )
            lib = extensions.Library(harness.call, p.sid)
            text = lib.chat_preview()
            filename = lib.share_chat(text)
            new = lib.preview(filename)
            assert new[0]["kind"] == "conversation"
            print(
                "PASS isolated installed voice tool, approval, queue, two-agent pipeline, review, merge, chat share round-trip"
            )
        finally:
            proc.terminate()
            proc.wait(timeout=4)


if __name__ == "__main__":
    if sys.argv[1:] != ["--map"]:
        raise SystemExit("Use --map for a synthetic test that consumes MAP credits")
    run()
