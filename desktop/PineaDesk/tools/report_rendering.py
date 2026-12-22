"""Verify the deployment evidence and summarize board-only samples locally."""

import hashlib, json, re, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MED = statistics.median


def parse(base):
    def read(name):
        return (base / (name + ".log")).read_text("utf8")

    memory = [json.loads(s) for s in (base / "memory.jsonl").read_text("utf8").splitlines()]
    assert len({(r["pid"], r["birth"]) for r in memory}) == 1
    mem = {r["stage"]: round(r["pss"] / 1024, 3) for r in memory}
    assert len(memory) == len(mem)
    assert list(mem)[:7] == ["start", "page", "back1", "back2", "back3", "panel", "camera"]
    backs = 0
    for i in range(1, 4):
        backs += int(re.search(r"PASS 4 apps (\d+) display checks, home", read("back" + str(i)))[1])
    panel = read("panel")
    assert "PASS 1 cases" in panel
    rows = re.findall(r"static panel desktop_pct vo_pct schedules_per_sec flips (.*)", panel)
    assert len(rows) == 3
    steady = list(map(MED, zip(*(list(map(float, row.split())) for row in rows))))
    pages = read("page")
    fps = json.loads(re.search(r"^repeat (.*)$", pages, re.M)[1])
    first = json.loads(re.search(r"^first_pair (.*)$", pages, re.M)[1])
    camera = read("camera")
    assert "PASS preview counter rounds 3" in camera
    opens = re.findall(r"observed_ms app vin_moving next_vo (\d+) (\d+) (\d+)", camera)
    assert len(opens) == 4
    reopen = list(map(MED, zip(*(list(map(int, row)) for row in opens[1:]))))
    vision = read("vision")
    assert "PASS sessions 3" in vision
    returns = {
        app: int(ms) for app, ms in re.findall(r"^(\w+) home_ms_after_lift (\d+)", vision, re.M)
    }
    assert set(returns) == {"classifier", "detector", "hand_landmarks"}
    return dict(
        pss_mib=mem,
        pss_mib_back_med=MED(mem["back" + str(i)] for i in range(1, 4)),
        ranges={
            k: [min(r[k] for r in memory), max(r[k] for r in memory)]
            for k in ("fds", "threads", "major")
        },
        display_checks=backs,
        static_panel_medians=steady,
        first_pair=first,
        repeat_page=fps,
        first_open=list(map(int, opens[0])),
        instant_reopen_med=reopen,
        vision_return_ms=returns,
    )


def audit():
    dest = ROOT / "build/system29"
    sums = json.loads((dest / "deployment-sha256.json").read_bytes())
    assert len(sums) == 139
    for name, h in sums.items():
        p = (dest / name).resolve(strict=True)
        assert p.is_relative_to(dest) and hashlib.sha256(p.read_bytes()).hexdigest() == h, name
    chain = [
        json.loads((dest / "before" / tag / "release.json").read_bytes())
        for tag in ("desktop29-6s124w27", "desktop29-i18yjo5_")
    ]
    first, last = chain
    assert first["new"] == last["old"] and first["dest"] == last["previous"]
    assert len(first["old"]) == len(last["new"]) == 30
    pins = json.loads((ROOT / "tools/pins_raster.json").read_bytes())
    assert pins["old"] == last["old"] and pins["new"] == last["new"]
    graph = json.loads((dest / "before/tiles29-3cqo_mka/tiles.json").read_bytes())
    assert len(graph["old"]) == len(graph["new"]) == 61
    for k, sha in graph["old"].items():
        assert sums["before/tiles29-3cqo_mka/tiles/" + k] == sha, k
    for k, sha in first["old"].items():
        assert sums["before/desktop29-6s124w27/" + k] == sha, k
        assert sums["before/desktop29-i18yjo5_/" + k] == last["old"][k], k
        sha = last["new"][k]
        src = dest / "current-b" / k if k in ("frontend21", "main.py") else dest / "current" / k
        if sha != first["old"][k]:
            assert hashlib.sha256(src.read_bytes()).hexdigest() == sha, k
    assert (
        hashlib.sha256((ROOT / "native/frontend21").read_bytes()).hexdigest()
        == last["new"]["frontend21"]
    )
    print("Verified", len(sums), "files")
    logs = ROOT / "docs/system29"
    for name in ("original", "cached"):
        print(name, json.dumps(parse(logs / name), ensure_ascii=False, indent=2))
    trial = logs / "burst"
    print(
        "latest vision return",
        re.findall(r"^(\w+) home_ms_after_lift (\d+)", (trial / "vision.log").read_text(), re.M),
    )
    for name in ("camera", "timing"):
        text = (trial / (name + ".log")).read_text()
        times = re.findall(r"observed_ms app vin_moving next_vo (\d+) (\d+) (\d+)", text)
        assert len(times) == 4 and "PASS preview counter rounds 3" in text
        print("repeated", name, times)
    for name, marker in (
        ("full", "Ran 435 tests"),
        ("camera-unit", "Ran 10 tests"),
        ("expiry", "PASS preview counter rounds 1"),
        ("cancel", "cancel same_camera True"),
        ("vision", "PASS sessions 3"),
        ("resume", "PASS 5 cases"),
        ("verified", "Verified rollback 2 snapshots 30 files"),
    ):
        assert marker in (trial / (name + ".log")).read_text(), name
    for name in ("full", "camera-unit"):
        assert (trial / (name + ".log")).read_text().strip().endswith("OK")
    print("Verified foreground and rollback receipts")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit(2)
    audit()
