"""Check the archived synthetic board receipts offline. Never execute generated code."""

from pathlib import Path
import argparse
import hashlib
import json
import re

root = Path(__file__).resolve().parents[1] / "docs" / "qa50"


def trace(tag, number, actions):
    raw = (root / f"agent50-{tag}.log").read_text("utf-8")
    assert "installed UI composer plain goal → single job" in raw and f"\njob {number}\n" in raw
    assert "\ndone elapsed " in raw
    header = re.search(r"^receipts (.*)$", raw, re.M)[1].split()
    before = raw.partition("\ndone elapsed ")[0]
    pages = re.findall(r"^[\d.]+ (\d+) (home|system \w+) (\d+)$", before, re.M)
    assert len({(pid, light) for pid, _, light in pages}) == 1
    assert [page for _, page, _ in pages] == ["home"] + [
        frame
        for app in actions
        if app in ("settings", "benchmark")
        for frame in ("system " + app, "home")
    ]
    assert [
        item[3:-5]
        for item in header
        if item.startswith(("go_settings=", "go_pet=", "go_benchmark=", "go_desktop="))
    ] == actions
    assert all("ui." + word + "=done" in header for word in actions)
    if "benchmark" in actions:
        assert "ui.mode=done" in header and "CV 1/5 → 显示 2/5" in raw
    if "settings" in actions:
        assert "ui.read=done" in header and "屏幕亮度 61%" in raw
    shells = [
        json.loads(line.removeprefix("bash → "))
        for line in raw.splitlines()
        if line.startswith("bash → ")
    ]
    assert all(not x["truncated"] and not x["timed_out"] for x in shells)
    assert shells and shells[-1]["exit_code"] == 0
    assert len(shells) == sum(entry.startswith("bash=") for entry in header)
    assert header.index("bash=done") < header.index("go_" + actions[0] + "=done")
    return raw, header, shells


def verify():
    raw, header, shells = trace("orderE", 47, ["settings", "benchmark"])
    name = "qa916c4c53.py"
    body = (root / name).read_bytes()
    assert hashlib.sha256(body).hexdigest() in (root / "replay50.log").read_text("utf-8")
    assert f"$ python3 {name}" in raw and f"工作区 {name}" in raw and "write_file=done" in header
    assert all(
        "类别 " + k + ": " + v in shells[-1]["stdout"]
        for k, v in {"A": "29", "B": "19", "C": "20"}.items()
    )
    for tag, job, actions, number in [
        ("redE", 48, ["benchmark", "settings"], 7),
        ("blueE", 49, ["pet"], 2),
    ]:
        raw, header, shells = trace(tag, job, actions)
        assert all(
            header.index(tool + "=done") < header.index("bash=done")
            for tool in ("go_vision", "go_duplex")
        )
        assert f"go_vision → {number}" in raw and f"核验数字 {number}" in raw
        assert int(shells[-1]["stdout"].strip()) == number**2
    raw, header, shells = trace("interactiveE2", 52, ["settings"])
    assert (
        header[0] == "go_ask=review"
        and "test answer 7" in raw
        and int(shells[-1]["stdout"].strip()) == 63
    )
    raw, header, shells = trace("fileE2", 53, ["settings", "benchmark"])
    assert "$ cat qab8e931c4.txt" in raw and "工作区 qab8e931c4.txt" in raw
    assert len(shells) == 2 and all("650" in x["stdout"] for x in shells)
    raw, header, shells = trace("repairE", 54, ["pet"])
    assert header[:4] == ["write_file=done", "bash=nonzero", "write_file=done", "bash=done"]
    assert [x["exit_code"] for x in shells] == [1, 0] and "TypeError" in shells[0]["stderr"]
    assert int(shells[-1]["stdout"].strip()) == 121
    print("PASS six archived board runs (47, 48, 49, 52, 53, 54)")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, default=root, help="Local synthetic QA archive")
    root = parser.parse_args().archive.resolve()
    if not root.is_dir():
        parser.error("Missing local QA archive. Pass its directory with --archive.")
    verify()
