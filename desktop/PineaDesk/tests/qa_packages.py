"""No media, no MAP requests, no personal documents. Run only with the release installed."""

import json, sys, secrets, os, pwd, tempfile, subprocess
from pathlib import Path

if sys.argv[1:] != ["--installed"] or os.getuid() != 0 or not __debug__:
    raise SystemExit(2)
sys.path.insert(0, "/maixapp/apps/minicpm_go")
import agent_context as ctx, agent_store, agent_skills
from panel import Panel
from unittest.mock import Mock

dest = Path(__file__).resolve().parents[1] / "qa47"
sid = str(800000000000000000 + secrets.randbelow(10000000000000000))
real = ctx.DATA
for kind in ("skills", "memory"):
    for p in agent_store.paths(real, sid, kind):
        assert not os.path.lexists(p)
with tempfile.TemporaryDirectory() as lab:
    ctx.DATA = Path(lab)
    ctx.UI = ctx.DATA / "ui"
    backend = Mock(side_effect=AssertionError("No remote requests in local UI"))
    p = Panel(backend)
    p.sid = sid
    for cmd, page, name in (("/memory", "记忆", "memory"), ("/skills", "Agent 技能", "skills")):
        p.submit_chat(cmd)
        assert p.page == page
        image = p.render()
        assert len([1 for _, k in p.actions if isinstance(k, tuple) and k[0] == "guide"]) == (
            8 if cmd == "/memory" else 12
        )
        image.save(dest / (name + ".png"))
    p.tap(107, 148)
    assert p.page == "详情" and "board-status" in p.item["body"]
    p.render().save(dest / "catalog.png")
    for name in agent_skills.BUILTINS:
        path = ctx.local_command(sid, "查看参考 " + name).splitlines()[0]
        assert path.startswith("references/")
        assert ctx.local_command(sid, "查看参考 " + name + " " + path)
        assert (
            ctx.slash(sid, "/" + name)["text"]
            == ctx.model_tool(sid, "skill", {"op": "load", "name": name})["text"]
        )
    p.submit_chat("记住：这是合成测试")
    assert "仅本地" in p.item["body"] and not ctx.context(sid)
    p.submit_chat("允许模型使用第 1 条记忆")
    assert "合成测试" in ctx.context(sid)
    p.submit_chat("取消共享第 1 条记忆")
    assert not ctx.context(sid)
    pick = ctx.slash(sid, "/board-status")
    ctx.local_command(sid, "关闭技能")
    assert not ctx.model_tool(sid, "skill", dict(op="list"))["skills"]
    backend.assert_not_called()
    print(
        "PASS installed Panel, 8 memory and 12 skill actions, all packages + refs, revoke memory + disable skills"
    )
    request = agent_store.queue_guide(real, sid, pick, lambda route, **kw: kw)
    path = real / (".guide-" + sid + "-" + request["text"].split("#skill:")[1] + ".json")
    account = pwd.getpwnam("minicpm-go")
    try:
        prog = """
import json,sys
sys.path[:0]=['/opt/pineacam/minicpm-go','/opt/pineacam/minicpm-go/app']
import agent_store,agent_context as ctx
msg=json.load(sys.stdin)
sid=msg['_sid']
assert len(ctx.model_tool(sid,'skill',dict(op='list'))['skills'])==3
item=agent_store.take_guide(ctx.DATA,sid,msg['text'])
assert item['guide']==ctx.model_tool(sid,'skill',dict(op='load',name='board-status'))['text']
try:agent_store.take_guide(ctx.DATA,sid,msg['text'])
except FileNotFoundError:pass
else:raise RuntimeError('duplicate guide')
print('PASS actual unprivileged worker UID, installed bundle and single-use handoff')
"""
        subprocess.run(
            [sys.executable, "-IB", "-c", prog],
            input=json.dumps(request),
            text=True,
            cwd=real,
            user=account.pw_uid,
            group=account.pw_gid,
            extra_groups=[],
            check=True,
            timeout=7,
        )
    finally:
        path.unlink(missing_ok=True)
