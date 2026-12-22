"""Offline tests exercising exactly the action rows consumed by Rust."""

import json
import pytest

import addons54 as app
import agent_tools54
import agents
import background
import companion54 as pets
import extension_tools54 as code
import extensions
import node_plugins as node


@pytest.fixture()
def board(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    for module in (agents, extensions):
        monkeypatch.setattr(module, "STATE", tmp_path)
    monkeypatch.setattr(background, "UI", tmp_path)
    monkeypatch.setattr(background, "TALK", tmp_path / "talk.json")
    monkeypatch.setattr(app, "CACHE", tmp_path / "volatile")
    monkeypatch.setattr(app, "REGISTRY", tmp_path / "registry.json")
    monkeypatch.setattr(code, "post", lambda *_: pytest.fail("unexpected HTTP post"))
    monkeypatch.setattr(code, "fetch", lambda *_: pytest.fail("unexpected HTTP fetch"))
    return MockBoard()


class MockBoard:
    def __init__(self):
        self.files = {}
        self.jobs = {}
        self.events = [{"kind": "user", "text": "合成测试", "ts": 8, "id": 1}]
        self.calls = []

    def service(self, path, **data):
        assert data.pop("_sid") == "7"
        self.calls.append(path)
        op = data.pop("op", None)
        if path == "history":
            return {"events": self.events}
        if path == "timeline":
            return dict(session={"id": 7}, events=self.events, jobs=[])
        if path == "tasks":
            if op == "add":
                jid = len(self.jobs) + 1
                self.jobs[jid] = dict(
                    data, id=jid, sid=7, state="queued", verify=3, output="", due=123
                )
                return {"id": jid}
            if op == "get":
                return self.jobs[data["id"]]
            if op in ("pause", "resume", "cancel"):
                self.jobs[data["id"]]["state"] = {
                    "pause": "paused",
                    "resume": "queued",
                    "cancel": "cancelled",
                }[op]
                return {}
        if path == "files":
            if op == "list":
                return {
                    "files": [dict(name=k, size=len(v.encode())) for k, v in self.files.items()]
                }
            if op == "read":
                v = self.files[data["name"]]
                return {"text": v, "size": len(v.encode())}
            if op == "create":
                assert data["name"] not in self.files
                self.files[data["name"]] = data["text"]
                return {}
        raise AssertionError((path, op))

    def show(self, op, arg="", text="", confirmed=False, sid="7"):
        run = pets.handle if op.startswith("pet.") else app.handle
        result = run(sid, op, arg, text, confirmed, self.service)
        assert len(result.get("body", "").encode()) <= 24000
        assert (
            not result.get("refresh") or result["refresh"].removeprefix("addon.") not in app.CONFIRM
        )
        assert len(result["rows"]) <= 100
        for r in result["rows"]:
            assert type(r["op"]) == str and len(r.get("arg", "").encode()) <= 4096
            if r["op"].removeprefix("addon.") in app.CONFIRM:
                assert r["confirm"]
        return result

    def press(self, view, name, text="", index=0):
        r = [r for r in view["rows"] if name in (r["label"], r["op"])][index]
        return self.show(r["op"], r.get("arg", ""), text, bool(r.get("confirm")))


def test_entries_and_confirmation_barriers(board):
    root = board.show("addon.home")
    assert len(root["rows"]) == 8
    for row in root["rows"]:
        assert board.show(row["op"])["title"]
    assert board.calls == []
    for op in app.CONFIRM:
        for approval in (False, 1, "true"):
            with pytest.raises(ValueError, match="确认"):
                board.show("addon." + op, confirmed=approval)
    assert board.calls == []
    with pytest.raises(ValueError):
        board.show("addon.unknown")
    assert not any(hasattr(m, "Panel") for m in (app, code, pets, agent_tools54))


def test_agent_relay_review_state_and_messages(board):
    new = board.press(board.show("addon.agents"), "新建角色")
    planner = board.press(board.press(new, "规划师"), "启动角色")
    reviewer = board.press(board.press(new, "审阅员"), "启动角色")
    original = board.press(planner, "新建计划", "提出方案并复核")
    path = board.press(board.press(original, "安排执行"), "加入 审阅员")
    review = board.press(path, "核对并立即执行")
    board.press(board.press(reviewer, "编辑角色"), "固定记忆", "需要核价")
    with pytest.raises(ValueError, match="变更"):
        board.press(review, "批准后台执行")
    assert not board.jobs
    fresh = board.press(path, "核对并立即执行")
    assert "需要核价" in fresh["body"]
    queued = board.press(fresh, "批准后台执行")
    assert board.press(queued, "暂停计划")["title"] == "已暂停"
    done = board.show("addon.a.card", "1")
    assert board.press(done, "恢复计划")["title"] == "排队中"
    board.jobs[1].update(state="done", output=json.dumps(dict(reports=["方案", "核价已完成"])))
    done = board.show("addon.a.card", "1")
    assert "核价已完成" in done["body"]
    inbox = board.press(reviewer, "收信箱")
    letter = board.press(inbox, "addon.a.letter")
    assert letter["body"] == "方案"
    assert board.press(letter, "保存为计划", "根据材料撰写答复")["title"] == "计划中"
    out = board.press(board.press(planner, "给其他成员写信"), "审阅员", "你好")
    assert board.press(out, "addon.a.letter")["body"] == "你好"
    assert (
        board.show("addon.agents", sid="8")["rows"] == board.show("addon.agents", sid="9")["rows"]
    )
    with pytest.raises(ValueError):
        board.show("addon.a.role", "1", sid="8")


def test_auto_revalidates_selected_material(board):
    board.files["例.md"] = "正文"
    author = board.press(
        board.press(board.press(board.show("addon.agents"), "新建角色"), "文字编辑"), "启动角色"
    )
    route = board.press(board.press(author, "新建计划", "编写文稿"), "安排执行")
    auto = board.press(route, "自动交付")
    auto = board.press(board.press(auto, "工作区材料"), "例.md")
    auto = board.press(auto, "执行频率")
    review = board.press(auto, "延迟执行", "3")
    assert "正文" in review["body"] and "3 分钟" in review["body"]
    board.files["例.md"] = "已变更"
    with pytest.raises(ValueError, match="变更"):
        board.press(review, "批准后台执行")
    board.press(board.press(auto, "延迟执行", "2"), "批准后台执行")
    assert board.jobs[1]["delay"] == 120
    packet = agents.unpack(board.jobs[1]["text"])
    assert packet["auto"]["input"] == "已变更"
    assert packet["auto"]["config"]["schedule"] == 1


def test_team_submission_and_sharing(board):
    teams = board.show("addon.team")
    team = board.press(
        board.press(board.press(teams, "新建团队"), "依次接力", "测试组"), "填写指令并保存", "核对"
    )
    prompt = board.press(team, "分配任务", "评审")
    assert not board.jobs
    board.press(prompt, "后台执行")
    assert board.jobs[1]["extension"] == "yes"
    assert json.loads(board.jobs[1]["text"])["mode"] == "pipeline"
    board.press(team, "导出到工作区")
    assert len(board.files) == 1
    shared = board.press(board.show("addon.exchange"), "导出当前对话")
    board.events[0]["text"] = "不同内容"
    with pytest.raises(ValueError, match="更新"):
        board.press(shared, "保存分享包")
    board.files["demo.md"] = "短指令"
    preview = board.press(board.press(board.show("addon.p.files"), "demo.md"), "addon.p.inspect")
    board.files["demo.md"] = "内容变更"
    with pytest.raises(ValueError, match="变更"):
        board.press(preview, "安装并保持关闭")


def test_ssh_and_mcp_are_drafts_or_manual_terminals(board):
    view = board.show("addon.ssh")
    for host in ("user:pass@host", "user@host:99999", "user@host; echo bad"):
        with pytest.raises(ValueError):
            board.press(view, "添加主机", host)
    ssh = board.press(view, "添加主机", "user@host:2233")
    assert [r["op"] for r in ssh["rows"][:2]] == ["sys.ssh", "sys.sftp"]
    assert ssh["rows"][0]["arg"] == "user@host:2233"
    board.press(ssh, "移除地址")
    with pytest.raises(ValueError):
        board.show("addon.s.host", "user@host:2233")
    permission = board.press(board.show("addon.mcp"), "远程服务", "depot")
    assert permission["rows"][0]["arg"] == "授权远程 MCP depot 列出工具"
    assert all(r["op"] == "compose" for r in permission["rows"])
    assert not board.calls


def test_paired_community_account_no_credentials_in_rows(board, monkeypatch):
    sent = []

    def post(path, obj, token=""):
        sent.append(path)
        if path == "claim":
            return {"name": "测试", "token": "x" * 44}
        assert token == "x" * 44
        if path == "preview":
            return dict(obj, author="测试", nonce="123")
        if path == "publish":
            return dict(id=6)
        if path == "logout":
            return {}
        pytest.fail(path)

    monkeypatch.setattr(code, "post", post)
    account = board.show("addon.c.account")
    assert account["rows"][0]["secret"]
    connected = board.press(account, "输入配对码", "123456789012")
    assert "x" * 44 not in json.dumps(connected)
    extensions.Library(board.service, 7).create("范例", "范例内容")
    review = board.press(board.press(connected, "发布文字插件"), "范例")
    assert sent == ["claim"]
    board.press(review, "公开到社区")
    assert sent == ["claim", "preview", "publish"]
    board.press(connected, "解除配对")
    assert sent[-1] == "logout"
    with pytest.raises(ValueError, match="配对"):
        board.press(review, "公开到社区")


def test_lua_import_stale_package_and_output(board, monkeypatch):
    board.files["pkg.json"] = code.encode(code.package("范例", "本地", "return input"))
    select = board.press(board.show("addon.code"), "导入 Lua 插件")
    preview = board.press(select, "pkg.json")
    board.files["pkg.json"] = code.encode(code.package("范例", "本地", "return 'z'"))
    with pytest.raises(ValueError, match="变化"):
        board.press(preview, "安装并保持关闭")
    disabled = board.press(board.press(select, "pkg.json"), "安装并保持关闭")
    opened = board.press(disabled, "启用")
    monkeypatch.setattr(code, "run", lambda spec, text: "x" * 6000)
    result = board.press(board.press(opened, "输入文字", "正文"), "确认执行")
    assert result["body"] == "x" * 6000
    key = result["rows"][0]["arg"]
    assert key.startswith("@ref:")
    with pytest.raises(ValueError):
        board.show("addon.k.save", key, confirmed=True, sid="8")
    with pytest.raises(ValueError):
        board.show("addon.k.run", key, confirmed=True)
    board.press(result, "保存到工作区")
    assert "x" * 6000 in board.files.values()


def test_node_cordis_inert_actions_and_filenames(board, monkeypatch):
    def run(_spec, req):
        if req["kind"] == "list":
            return dict(menu=[dict(kind="tool", id="sys.ssh", description="插件项")])
        assert req["id"] == "sys.ssh"
        return dict(view={"title": "显示结果", "action": "exit"})

    monkeypatch.setattr(node, "run", run)
    entry = board.press(board.show("addon.code"), "工具箱")
    menu = board.press(entry, "加载并列出操作")
    reply = board.press(board.press(menu, "插件项", "示例"), "确认执行")
    assert reply["body"] == "显示结果"
    assert all(
        action["op"] in ("addon.k.save", "compose", "addon.k.review") for action in reply["rows"]
    )
    assert not board.calls


def test_overflow_utf8_and_action_paging(board):
    content = "展示" * 87000
    view = app._bounded(
        "7", app.page("详情", [app.row(str(i), "agents") for i in range(180)], content)
    )
    body, labels = "", []
    while True:
        body += view["body"]
        labels.extend(x["label"] for x in view["rows"] if x["op"] != "addon.more")
        if not any(x["op"] == "addon.more" for x in view["rows"]):
            break
        view = board.press(view, "继续查看")
    assert body == content and labels == [str(i) for i in range(180)]
    assert len(list(app.CACHE.iterdir())) == 1


def test_every_sprite_and_companion_profile(board):
    for skin in range(6):
        for night in (False, True):
            for pose in pets.POSES:
                assert len(pets.sprite(skin, pose, night)) == 160 * 160 * 3
    home = board.show("pet.home")
    moon = board.press(board.press(home, "换伙伴"), "月薪喵")
    assert moon["title"].startswith("月薪喵")
    assert board.press(moon, "喂小鱼")["_pixels"] != moon["_pixels"]
    board.press(moon, "摸摸头")
    board.press(moon, "摸摸头")
    board.show("pet.score", "hand:3")
    board.show("pet.score", "catch:4")
    state = background.load(background.UI / "pet.json")
    assert state["xp"] == 17 and state["medals"] == 1 and state["record"] == 4
    assert background.load(background.UI / "pet-skin.json")["skin"] == 4
    for invalid in ("catch:11", "hand:13", "unknown:1", "peek:-3"):
        with pytest.raises(ValueError):
            board.show("pet.score", invalid)
    board.press(board.press(moon, "表情与动作"), "吃鱼")
    assert len(board.show("pet.reactions")["rows"]) == 16
    with pytest.raises(ValueError):
        board.show("pet.exclusive")
    cfg = board.press(board.show("pet.settings"), "独占应用悬浮")
    board.press(cfg, "悬浮尺寸")
    assert background.load(background.UI / "pet.json")["size"] == 2
    assert background.load(background.UI / "pet.json")["exclusive"]


def test_focus_and_desktop_award_are_idempotent(board):
    background.save(background.UI / "buddy-points.json", {"total": 11})
    view = board.show("pet.home")
    board.press(board.press(view, "专注陪伴"), "5 分钟")
    count = len(board.calls)
    assert "会话 #7" in board.show("pet.focus", sid="8")["body"]
    assert len(board.calls) == count
    board.jobs[1]["state"] = "done"
    board.show("pet.focus")
    board.show("pet.focus")
    state = background.load(background.UI / "pet.json")
    assert state["focus_runs"] == 1 and state["xp"] == 21
    assert state["focus_id"] == 0
