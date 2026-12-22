"""Summarize only the telemetry from the authorized hardware checks. No screenshots."""

import ast, json, re, sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "tools"), str(BASE / "app")]
from audit_apps import audit
import settings_surface as surface
import camera_surface as sensor
from install import HOME, APP


def result(name):
    text = (BASE / "tests" / ("report-" + name + ".txt")).read_text()
    assert "PASS continuous VO and backlight " + name + " " in text
    values = ast.literal_eval(re.search(r"result=(\{.*\})", text)[1])
    row = re.search(r"transition (\{.*\}) samples (\d+) pwm (\d+) (\d+) added (\d+)", text)
    trans = ast.literal_eval(row[1])
    assert not {"gap", "dark"} & set(trans)
    return dict(
        visible_ms=trans["visible"],
        **values,
        samples=int(row[2]),
        pwm_range=[int(row[3]), int(row[4])],
        vo_added=int(row[5]),
        back="isolated" if name in ("photos", "find_blobs") else "signal",
    )


def collect():
    rows = audit(HOME, APP)
    native = {}
    for row in rows:
        name = row["id"]
        if row["entry"] != "native":
            continue
        module, _ = surface.adapter(name)
        if not module or name not in module.ENABLED or not module.compatible(name):
            continue
        sha = module.PROFILES[name]
        if module is surface:
            sha = sha[1]
        row.update(sha256=sha, route="trial", fit="surface")
        native[name] = result(name)
    assert len(native) == 10
    data = {
        "release": "0.8.0",
        "native": native,
        "samples": sum(r["samples"] for r in native.values()),
    }
    seq = BASE / "tests/sequence.txt"
    if seq.is_file():
        lines = seq.read_text()
        if re.search(r"^PASS \d+\s*$", lines, re.M):
            steps = re.findall(r"^OK (\w+) (\d+) (\d+)$", lines, re.M)
            r = re.search(r"samples (\d+) pwm (\d+) frames (\d+)", lines)
            data["sequence"] = dict(
                samples=int(r[1]),
                pwm=int(r[2]),
                vo_added=int(r[3]),
                initial_kib=int(re.search(r"initial (\d+)", lines)[1]),
                steps=[dict(app=a, cmm_kib=int(b), total_ms=int(c)) for a, b, c in steps],
            )
    for filename, obj in [("inventory.json", rows), ("surface-0.8.0.json", data)]:
        (BASE / filename).write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "utf8")
    print(data["samples"], "native samples", len(native), "native apps", len(rows), "total")


if __name__ == "__main__":
    collect()
