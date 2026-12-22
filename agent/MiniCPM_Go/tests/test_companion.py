"""Offline broker contract for the native pet settings page and legacy rows."""
import pytest

import background
import bridge54


@pytest.fixture
def visit(tmp_path, monkeypatch):
    monkeypatch.setattr(background, "UI", tmp_path)

    def service(path, **data):
        assert path == "timeline" and not data
        return {"session": {"id": 7}}

    def request(op="pet.settings", arg="", text="", confirmed=False):
        return bridge54.handle(dict(sid="7", op=op, arg=arg, text=text,
                                    confirmed=confirmed, photo=""), service)

    return request


def test_settings_snapshot_and_legacy_rows(visit, tmp_path):
    profile = tmp_path / "pet.json"
    background.save(profile, dict(skin=4, xp=100, treats=7, tasks=16, rounds=3, record=9))
    page = visit()
    assert page["refresh"] == "pet.settings"
    assert page["refresh_arg"] == "v2:4:3:7:16:3:9"
    assert page["body"] == "喂食 7 次 · 完成 16 项\n游戏 3 局 · 最佳 9 颗"
    assert "_pixels" not in page  # settings uses the local atlas
    assert [(r["label"], r["hint"], r["op"], r["arg"]) for r in page["rows"]] == [
        ("安静模式", "关", "pet.quiet", ""),
        ("伙伴光线", "随时间", "pet.theme", ""),
        ("跨应用悬浮", "关", "pet.overlay", ""),
        ("暂时隐藏悬浮", "一小时", "pet.snooze", ""),
        ("悬浮尺寸", "标准", "pet.size", ""),
        ("独占应用悬浮", "关", "pet.exclusive", ""),
        ("悬浮读屏问题", "仅保存问题，不读取屏幕", "pet.question", ""),
    ]
    # A refresh does not restore a stale snapshot or dispatch its contents.
    background.save(profile, dict(skin=5, xp=49))
    before = profile.read_bytes()
    for arg in (page["refresh_arg"], "pet.exclusive", ""):
        assert visit(page["refresh"], arg)["refresh_arg"] == "v2:5:1:0:0:0:0"
    assert profile.read_bytes() == before


@pytest.mark.parametrize("index,options", [(1, ("随时间", "日间", "夜间")), (4, ("小", "标准", "大"))])
def test_picker_selects_or_cycles(visit, tmp_path, index, options):
    row = visit()["rows"][index]
    op = row["op"]
    for value in (2, 2, 1, 0, 2):
        page = visit(op, str(value))
        assert page["refresh"] == "pet.settings"
        assert page["rows"][index]["hint"] == options[value]
        assert visit()["rows"][index]["hint"] == options[value]
    for label in options:
        assert visit(op, row["arg"])["rows"][index]["hint"] == label
    profile = tmp_path / "pet.json"
    before = profile.read_bytes()
    for invalid in ("-1", "3", "00", " 1", "２", "1\n", page["refresh_arg"], 0, None):
        with pytest.raises(ValueError):
            visit(op, invalid)
        assert profile.read_bytes() == before


def test_toggle_snooze_and_exclusive_confirmation(visit):
    assert visit("pet.quiet")["rows"][0]["hint"] == "开"
    assert visit("pet.snooze")["rows"][3]["op"] == "pet.visible"
    assert visit("pet.visible")["rows"][3]["op"] == "pet.snooze"
    visit("pet.snooze")
    rows = visit("pet.overlay")["rows"]
    assert rows[2]["hint"] == "开" and rows[3]["op"] == "pet.snooze"
    assert "触摸会传给下方应用" in rows[5]["confirm"]
    with pytest.raises(ValueError, match="独占"):
        visit("pet.exclusive", "1")
    assert visit()["rows"][5]["hint"] == "关"
    assert visit("pet.exclusive", confirmed=True)["rows"][5]["hint"] == "开"


def test_question_stays_single_line_and_out_of_snapshot(visit, tmp_path):
    text = "图" * 96
    page = visit("pet.question", text=text)
    row = page["rows"][6]
    assert row["input"] == "输入读屏问题"
    assert row["prefill"] == row["hint"] == text
    assert page["refresh_arg"] == "v2:0:1:0:0:0:0"
    for invalid in ("   ", "上\n下", "上\t下", text + "？"):
        with pytest.raises(ValueError):
            visit("pet.question", text=invalid)
    assert visit()["rows"][6]["prefill"] == text
    background.save(tmp_path / "screen-goal.json", {"goal": "上\n下"})
    assert visit()["rows"][6]["prefill"] == ""
