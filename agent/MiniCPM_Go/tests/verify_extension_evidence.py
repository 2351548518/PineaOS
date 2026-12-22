"""Read-only verification of the device proof bundle. No board or credentials."""

import collections, json, re, statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs/qa52"


def raw(name):
    return (OUT / (name + ".log")).read_text(encoding="utf-8")


def records(name):
    return [json.loads(line) for line in raw(name).splitlines() if line.strip()]


def run():
    if not __debug__:
        raise RuntimeError("assertions are required")
    text = (ROOT / "native/agent/tools/screen.hpp").read_text(encoding="utf-8")
    items = re.findall(r'\{"([a-z0-9_]+)","([^"]+)"\}', text.split("entries[]={")[1].split("};")[0])
    catalog = dict(items)
    assert len(catalog) == len(items) == 51
    isolated = records("isolated52")
    assert isolated[-1]["passed"] == 51 and isolated[-1]["isolated"]
    assert set(catalog) == {v["app"] for v in isolated if v.get("stage") == "ok"}
    baseline = {}
    active = set()
    count = requests = 0
    for n in ["a", "2", "3", "4", "details", "boot", "final"]:
        rows = records("apps52-" + n)
        ok = [v for v in rows if v.get("stage") == "ok"]
        assert [v["app"] for v in rows if v.get("stage") == "start"] == [v["app"] for v in ok]
        assert rows[-1]["home"] and rows[-1]["passed"] == len(ok) and not rows[-1]["isolated"]
        assert sum(bool(v["actions"]) for v in ok) == rows[-1]["roundtrips"]
        for v in ok:
            name = v["app"]
            if n in {"a", "2", "3", "4"}:
                assert name not in baseline
                baseline[name] = v
            assert v["policy"] == ("full" if name == "benchmark" else "masked")
            if v["actions"]:
                active.add(name)
        count += len(ok)
        requests += rows[-1]["requests"]
    assert set(baseline) == set(catalog) == active
    assert records("apps52-boot")[-1]["roundtrips"] == 3
    reg = records("regress52")[0]
    assert not reg["failed"] and reg["passed"] == 24
    sdk = re.findall(r"test result: ok\. (\d+) passed; 0 failed", raw("sdk52"))
    assert sum(map(int, sdk)) == 219 and len(sdk) == 52
    first, second = records("boot52")
    assert first["job"] == second["job"] and second["boot_changed"] and second["done"]
    assert second["preserved"] == 2 and second["continued"] == 3 and second["answer"] == 330
    assert second["unchanged_first_receipts"]
    sim = records("simulation52")[-1]
    assert sim["changed_boot"] and sim["unchanged_receipts"] == 21 and sim["synthetic_jobs"] == 20
    for name in ("mcp52", "voice52", "voice52ext", "voice-boot52"):
        assert raw(name).strip().endswith("OK")
    assert "verified 63 changed 63" in raw("verify52") and "verified 5 live" in raw("verify52")
    print(
        "SDK pages",
        len(baseline),
        "live sessions",
        count,
        "requests",
        requests,
        "interactive",
        len(active),
    )
    print("Read only in this test", ", ".join(sorted(set(baseline) - active)))
    print("Opening policies", dict(collections.Counter(x["policy"] for x in baseline.values())))
    for key in ("open_ms", "home_ms"):
        seq = sorted(x[key] for x in baseline.values())
        print(key, "median", statistics.median(seq), "p95", seq[(95 * len(seq) + 99) // 100 - 1])
    print("PASS SDK, task continuation, voice and local MCP evidence")


if __name__ == "__main__":
    run()
