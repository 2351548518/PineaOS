"""Read-only replay of the assertions on archived receipts. Never runs model output."""

from pathlib import Path
import json
import re
import sys

ROOT = Path(__file__).resolve().parents[1] / "docs" / "qa51"


def load(name):
    s = (ROOT / (name + ".log")).read_text("utf8")
    assert "Bearer " not in s and "api_key" not in s
    return s


def job(tag):
    raw = load("qa51-" + tag)
    assert "installed UI composer plain goal → single job" in raw and "\ndone elapsed " in raw
    history, _, answer = raw.partition("\ndone elapsed ")
    pages = re.findall(r"^[0-9.]+ (\d+) (.*?) (\d+)$", history, re.M)
    assert len({(pid, light) for pid, _, light in pages}) == 1
    assert pages[0][1] == pages[-1][1] == "home"
    receipt = re.search(r"^receipts (.*)$", answer, re.M)[1].split()
    assert not any(x.endswith(("unknown", "skipped", "running")) for x in receipt)
    return receipt, answer.split("调度模型 ", 1)[-1], [name for _, name, _ in pages]


def main():
    assert __debug__
    receipts, t, pages = job("final")
    assert len(receipts) == 14 and all(x.endswith("=done") for x in receipts)
    assert receipts[:3] == ["mcp_measure=done", "write_file=done", "bash=done"]
    assert receipts.count("return_home=done") == 3 and receipts.count("open_app=done") == 3
    assert "go_pet=done" not in receipts and "go_pet →" not in t
    assert [p for p in pages if p.startswith(("active ", "system "))] == [
        "system benchmark",
        "system settings",
        "active imu_ahrs",
    ]
    assert '平均值 16.00' in t and '1496' in t and '"exit_code":0' in t
    assert '屏幕亮度 61%' in t and '"selected":["CPU"]' in t
    assert t.index('暂停显示 {"app"') < t.index('继续显示 {"app"')
    assert receipts.count("tap_control=done") == 4
    earlier, previous, _ = job("long2")
    assert "tap_control=failed" in earlier
    assert (
        previous.index("控件未出现在当前画面中")
        < previous.index("read_screen →")
        < previous.index("暂停显示 {")
    )
    actions, screen, _ = job("picture")
    assert len(actions) == 8 and all(x.endswith("=done") for x in actions)
    assert "see_screen=done" in actions and 'see_screen →' in screen
    assert '"selected":["NPU"]' in screen and '"selected":["CPU"]' in screen
    assert "PASS O5" in load("voice51full") and "verified terminal exit 0 and 385" in load(
        "voice51full"
    )
    recovered = json.loads(load("recovery51"))
    assert recovered["ok"] and recovered["unchanged_receipts"] == 21 and recovered["boots"] == 5
    assert recovered["sigkill"] and recovered["sigterm"] and len(recovered["queued_once"]) == 3
    assert not recovered["external_requests"] and not recovered["workers_allowed"]
    assert "PASS" in load("context51") and "PASS" in load("mcp51") and "unknown" in load("loop51")
    assert "PASS 429" in load("safety51")
    assert json.loads(load("regress51"))["passed"] == 24
    results = re.findall(r"test result: ok\. (\d+) passed; (\d+) failed", load("sdk51"))
    assert (
        len(results) == 52
        and sum(int(n) for n, _ in results) == 218
        and not any(int(n) for _, n in results)
    )
    print(
        "PASS real board receipts: program, MCP, cross-app observations, visual input, O5, recovery and SDK"
    )
    for tag in sys.argv[1:]:
        tools, body, pages = job(tag)
        assert "go_ask=review" in tools and "bash=done" in tools
        if "reply 7" in load("qa51-" + tag):
            assert "63" in body and "system settings" in pages and "go_pet=done" not in tools
        else:
            assert "reply 4" in load("qa51-" + tag)
            assert "36" in body and "go_pet=done" in tools and "open_app=done" not in tools
        print("PASS exclusive branch", tag)


if __name__ == "__main__":
    main()
