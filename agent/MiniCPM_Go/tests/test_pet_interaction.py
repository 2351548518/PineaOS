"""Offline profile contract for the Rust picker. No camera, API, or device ID."""

import json

import pytest

import background
import companion54 as pets


@pytest.fixture()
def companion(monkeypatch, tmp_path):
    monkeypatch.setattr(background, "UI", tmp_path)

    def serve(path, **kwargs):
        assert path == "timeline" and kwargs == {"_sid": "7"}
        return {"session": {"id": 7}, "jobs": [], "events": []}

    def visit(op="home", arg="", text="", confirmed=False):
        return pets.handle("7", "pet." + op, arg, text, confirmed, serve)

    return visit


def assert_home(screen, skin):
    assert screen["refresh"] == "pet.home"
    version, selected, night, food, energy, xp = screen["refresh_arg"].split(":")
    assert version == "v1" and selected == str(skin) and night in ("0", "1")
    assert int(food) <= 100 and int(energy) <= 100 and int(xp) < 50
    rows = screen["rows"]
    assert [r["label"] for r in rows if r["op"] == "pet.skin"] == list(pets.NAMES)
    assert [r["arg"] for r in rows if r["hint"] == "当前伙伴"] == [str(skin)]
    assert len([r for r in rows if r["op"] == "pet.show"]) == 16
    assert len(screen["_pixels"]) == 76800
    assert {"pet.touch", "pet.rest", "pet.feed", "pet.focus", "pet.lab", "pet.settings"} <= {
        r["op"] for r in rows
    }


def test_direct_picker_reaction_matrix(companion, tmp_path):
    assert_home(companion(), 0)
    for skin in range(6):
        page = companion("skin", str(skin))
        assert_home(page, skin)
        assert json.loads((tmp_path / "pet-skin.json").read_bytes()) == {"skin": skin}
        previous = (tmp_path / "pet.json").read_bytes()
        for item in page["rows"]:
            if item["op"] != "pet.show":
                continue
            frame = companion("show", item["arg"])
            assert_home(frame, skin)
            night = frame["refresh_arg"].split(":")[2] == "1"
            assert frame["_pixels"] == pets.sprite(skin, item["arg"], night)
            assert [r["label"] for r in frame["rows"] if r["hint"] == "当前表情"] == [item["label"]]
        # Looking at the "eat" and "nap" sprites does not change progress.
        assert (tmp_path / "pet.json").read_bytes() == previous


def test_care_and_reloads_use_saved_state(companion, tmp_path):
    companion("skin", "5")
    assert_home(companion("touch"), 5)
    meal = companion("feed")
    assert_home(meal, 5)
    assert meal["refresh_arg"].split(":")[3] == "100"
    assert_home(companion("rest"), 5)
    assert_home(companion("rest"), 5)
    reloaded = companion("home", "v1:0:0:1:1:1")
    assert_home(reloaded, 5)
    assert reloaded["refresh_arg"].split(":")[3] == "100"
    assert json.loads((tmp_path / "pet.json").read_bytes())["xp"] == 6
    for op, arg in [("show", "__invalid"), ("skin", "6"), ("skin", "-1")]:
        with pytest.raises(ValueError):
            companion(op, arg)


@pytest.fixture()
def catch_profile(monkeypatch, tmp_path):
    from types import SimpleNamespace

    # Offset sleep from wall-clock minutes. Only whole minutes asleep count.
    start = 1_728_000_011
    clock = SimpleNamespace(now=start, localtime=pets.time.localtime)
    clock.time = lambda: clock.now
    monkeypatch.setattr(pets, "time", clock)
    path = tmp_path / "pet.json"

    def seed(food=94, energy=7):
        path.write_text(
            json.dumps(dict(at=start, seen=0, skin=3, food=food, energy=energy, xp=33, rounds=2)),
            encoding="utf8",
        )
        return clock, path

    return seed


def assert_catch(page, *, ready=False, wake_in=None):
    rows = page["rows"]
    [game] = [r for r in rows if r["label"].startswith("接松果")]
    assert game["label"] == "接松果"
    assert game["op"] == ("pet.catch" if ready else "pet.catch_hint")
    assert game["arg"] == (str(wake_in) if wake_in else "")
    assert game["hint"].strip()
    assert [r["label"] for r in rows if r["op"] == "pet.rest"] == ["叫醒" if wake_in else "休息"]
    assert sum(r["op"] == "pet.feed" for r in rows) == 1
    return game["hint"]


@pytest.mark.parametrize(
    "food,energy,reason",
    [
        (94, 7, "累"),
        (5, 9, "累"),
        (4, 10, "饿"),
        (4, 9, "饿"),
        (5, 10, ""),
    ],
)
def test_catch_thresholds_and_score(companion, catch_profile, food, energy, reason):
    _, path = catch_profile(food, energy)
    before = path.read_bytes()
    hint = assert_catch(companion(), ready=not reason)
    assert path.read_bytes() == before
    if reason:
        assert reason in hint
        with pytest.raises(ValueError):
            companion("score", "catch:3")
        assert path.read_bytes() == before
    else:
        assert_catch(companion("score", "catch:3"))
        saved = json.loads(path.read_bytes())
        assert (saved["food"], saved["energy"], saved["xp"], saved["rounds"]) == (0, 0, 39, 3)


@pytest.mark.parametrize("elapsed,energy,ready", [(59, 7, False), (60, 12, True)])
def test_touch_wakes_without_rounding_up(companion, catch_profile, elapsed, energy, ready):
    clock, _ = catch_profile()
    assert_catch(companion("rest"), wake_in=60)
    clock.now += elapsed
    awake = companion("touch")
    assert int(awake["refresh_arg"].split(":")[4]) == energy
    assert_catch(awake, ready=ready)


def test_catch_unlocks_at_natural_wake(companion, catch_profile):
    clock, path = catch_profile()
    assert_catch(companion("rest"), wake_in=60)
    before = path.read_bytes()
    start = clock.now
    for elapsed in (1, 59, 60, 599, 600):
        clock.now = start + elapsed
        page = companion()
        assert int(page["refresh_arg"].split(":")[4]) == 7 + 5 * (elapsed // 60)
        if elapsed < 600:
            assert "休息" in assert_catch(page, wake_in=60 - elapsed % 60)
            with pytest.raises(ValueError):
                companion("score", "catch:3")
            assert path.read_bytes() == before
        else:
            assert_catch(page, ready=True)
