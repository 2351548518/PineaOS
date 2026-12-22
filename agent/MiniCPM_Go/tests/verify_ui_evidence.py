"""Re-score v53 MAP JSONL evidence offline. No board, SDK, keys or network.

python -IB tests/verify_ui_evidence.py [pilot primary rate fix ...]
Explicit names, filenames or paths replace the default sequence, in order.
--partial checks a contiguous subset without requiring coverage or success.
Exit codes: 0 passed, 1 incomplete or unresolved, 2 invalid evidence.
"""

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "docs" / "ui_acceptance"
sys.path.insert(0, str(HERE))
from qa_goals import BY_ID, CASES, Reject, _validate_view, score


class Invalid(ValueError):
    pass


def require(ok, why):
    if not ok:
        raise Invalid(why)


def unique(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs), "duplicate JSON key")
    return fields


def resolve(name):
    path = Path(name)
    if path.is_file() or path.parent != Path("."):
        return path
    stem = path.stem if path.suffix == ".log" else path.name
    prefix = "" if stem.startswith("nl53-") else "nl53-"
    return OUT / f"{prefix}{stem}.log"


def records(path):
    # A broken or truncated line must never be silently dropped.
    found = False
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            found = True
            try:
                row = json.loads(line, object_pairs_hook=unique)
            except (ValueError, RecursionError) as e:
                raise Invalid(f"{path.name}:{number} invalid JSON") from e
            yield number, row
    require(found, f"{path.name} empty evidence")


def defaults():
    fixed = [OUT / f"nl53-{s}.log" for s in ("pilot", "primary", "rate", "fix")]
    files = set(OUT.glob("nl53-*.log"))

    # Counters, unlike filenames or modification times, survive copying logs.
    def offset(path):
        _, row = next(records(path))
        require(isinstance(row, dict) and type(row.get("total")) is int, f"{path.name} bad counter")
        return row["total"]

    return [p for p in fixed if p in files] + sorted(files.difference(fixed), key=offset)


FIELDS = set(
    "case state events steps errors ok reason actions visited seconds requests total desktop_idle".split()
)
OP = dict(
    open="open_app",
    inspect="read_screen",
    tap="tap_control",
    back="screen_back",
    home="return_home",
)
VIEW = set("app title buttons controls rev".split())
EXTRA = set("resolution sort position mode selected image axes speed paused reading".split())
APPS = {case["id"] for case in CASES if len(case["apps"]) == 1}
BRANCHES = set(BY_ID) - APPS


def check_event(event):
    require(type(event) is dict, "malformed event")
    op, status, node = (event.get(k) for k in ("op", "status", "node"))
    require(type(op) is str and op in OP and type(status) is str, "bad window operation")
    require(type(node) is str and len(node) <= 64 and bool(node) == (op == "tap"), "bad node")
    if status != "done":
        require(
            set(event) == {"op", "node", "status"}
            and re.fullmatch(r"stale|stop:[a-z0-9_-]{1,35}", status),
            "invalid failed receipt",
        )
        return
    require(set(event) == {"op", "node", "status", "obs"}, "missing or extra receipt fields")
    obs = event["obs"]
    if obs == "home":
        require(op in ("home", "back"), "invalid return home")
        return
    require(
        type(obs) is dict and VIEW <= set(obs) <= VIEW | EXTRA, "invalid or private observation"
    )
    name = obs["app"]
    require(type(name) is str and name in APPS and op != "home", "invalid window")
    require(
        all(
            type(obs[k]) is str and len(obs[k]) <= 80
            for k in ("title", "mode", "resolution", "position", "speed", "axes", "sort")
            if k in obs
        ),
        "bad window metadata",
    )
    require(
        "image" not in obs
        or obs["image"] == "masked"
        or (name == "benchmark" and obs["title"] == "性能测试" and obs["image"] == "full"),
        "invalid image policy",
    )
    require(
        "reading" not in obs
        or (
            name == "settings"
            and obs["title"] == "显示"
            and obs["reading"] == "已读取亮度，数值仅在板上显示"
        ),
        "private display value",
    )
    # score() short-circuits on failed jobs. Check even their partial evidence.
    try:
        _validate_view(obs, name)
    except Reject as exc:
        raise Invalid("bad observed controls") from exc
    require(all(type(c[3]) is int for c in obs["controls"]), "invalid control flag")


def verify(row):
    require(type(row) is dict and set(row) == FIELDS, "wrong episode fields")
    key = row["case"]
    require(type(key) is str and key in BY_ID, "unknown test case")
    require(
        row["state"] in ("done", "queued", "running", "failed", "paused", "cancelled"),
        "invalid state",
    )
    require(type(row["desktop_idle"]) is bool and type(row["ok"]) is bool, "invalid verdict flag")
    require(
        all(type(row[k]) is int and row[k] >= 0 for k in ("requests", "total", "actions")),
        "invalid count",
    )
    seconds = row["seconds"]
    require(
        type(seconds) in (float, int) and 0 <= seconds <= 318 and math.isfinite(seconds),
        "invalid time",
    )
    # 437 already consumed plus at most 100 authorized additional requests.
    # The test transport enforces 537 attempts in its single append-only
    # fixture, counting even network failures and rate-limited responses.
    require(0 < row["requests"] <= row["total"] <= 537, "invalid MAP counter")
    events, steps, errors = row["events"], row["steps"], row["errors"]
    require(
        type(events) is list
        and type(steps) is list
        and len(events) <= len(steps) <= min(256, row["requests"]),
        "invalid event or step count",
    )
    require(
        type(errors) is list
        and all(type(e) is str and 0 < len(e) <= 64 for e in errors)
        and len(set(errors)) == len(errors),
        "invalid error list",
    )
    for event in events:
        check_event(event)
    # A rejected tool can fail before any IPC. A committed desktop action
    # always needs exactly one ordered receipt, including for failed jobs.
    index = 0
    for step in steps:
        require(type(step) is list and len(step) == 2, "bad journal entry")
        tool, state = step
        require(
            tool in (*OP.values(), "go_ask")
            and state in ("done", "failed", "unknown", "running", "reused", "skipped"),
            "invalid tool journal",
        )
        event = events[index] if index < len(events) else None
        if state == "done":
            require(
                event and event["status"] == "done" and OP[event["op"]] == tool,
                "committed tool missing matching receipt",
            )
            index += 1
        elif event and event["status"] != "done" and OP[event["op"]] == tool:
            index += 1
    require(index == len(events), "unmatched window receipt")
    final = dict(state=row["state"], home=bool(events) and events[-1].get("obs") == "home")
    checked = score(BY_ID[key], events, final)
    for field, expected in checked.items():
        require(row[field] == expected, f"{key} mismatched {field}")
    if checked["ok"]:
        require(
            steps and steps[-1][1] == "done",
            "successful task must end with a confirmed tool receipt",
        )
        require(
            row["requests"] > len(steps)
            and all(s not in ("running", "unknown", "skipped") for _, s in steps),
            "unsettled or incomplete successful round",
        )
    # Re-check the observable actions even when the final job failed. The
    # scorer short-circuits on that state. A good partial trace can help
    # diagnose a late failure, but never turns that attempt into a pass.
    window = score(BY_ID[key], events, dict(state="done"))
    # The board runner computes score before its independent idle probe.
    reason = checked["reason"] if row["desktop_idle"] else "desktop-not-idle"
    return dict(
        case=key,
        ok=reason == "ok",
        reason=reason,
        requests=row["requests"],
        actions=checked["actions"],
        state=row["state"],
        seconds=seconds,
        window_reason=window["reason"],
        window_actions=window["actions"],
        desktop_idle=row["desktop_idle"],
        rate_limited="MAP HTTP 429" in errors,
    )


def summarize(keys, history):
    seen = sorted(keys.intersection(history))
    first = [history[k][0] for k in seen]
    retries = [r for k in seen for r in history[k][1:]]
    latest = [history[k][-1] for k in seen]
    return dict(
        expected=len(keys),
        tested=len(seen),
        missing=sorted(keys.difference(history)),
        first_pass=sum(r["ok"] for r in first),
        first_fail=[r["case"] for r in first if not r["ok"]],
        retries=len(retries),
        retry_pass=sum(r["ok"] for r in retries),
        recovered=[k for k in seen if not history[k][0]["ok"] and history[k][-1]["ok"]],
        ever_pass=sum(any(r["ok"] for r in history[k]) for k in seen),
        latest_pass=sum(r["ok"] for r in latest),
        unresolved=[r["case"] for r in latest if not r["ok"]],
        requests=sum(r["requests"] for r in first + retries),
        first_requests=sum(r["requests"] for r in first),
        retry_requests=sum(r["requests"] for r in retries),
    )


def audit(paths, partial=False):
    require(
        len(APPS) == 51 and len(BRANCHES) == 3 and len(BY_ID) == len(CASES), "incomplete catalog"
    )
    require(paths and len({p.resolve() for p in paths}) == len(paths), "no logs or duplicate paths")
    history = defaultdict(list)
    rounds, files = [], []
    counter = None
    for path in paths:
        start = len(rounds)
        for line, row in records(path):
            try:
                require(
                    len(rounds) == start or rounds[-1]["desktop_idle"],
                    "continued batch after busy desktop",
                )
                trial = verify(row)
                if counter is None:
                    counter = row["total"] - trial["requests"] if partial else 0
                counter += trial["requests"]
                require(counter == row["total"], "counter gap, duplicate or wrong log order")
            except Invalid as e:
                raise Invalid(f"{path.name}:{line} {e}") from e
            prior = history[trial["case"]]
            trial.update(log=path.name, line=line, attempt=len(prior) + 1)
            prior.append(trial)
            rounds.append(trial)
        files.append(
            dict(
                log=path.name,
                rounds=len(rounds) - start,
                requests=sum(r["requests"] for r in rounds[start:]),
            )
        )
    apps, branches = summarize(APPS, history), summarize(BRANCHES, history)
    complete = all(group["latest_pass"] == group["expected"] for group in (apps, branches))
    return dict(
        complete=complete,
        files=files,
        apps=apps,
        branches=branches,
        rounds=len(rounds),
        passed=sum(r["ok"] for r in rounds),
        requests=sum(r["requests"] for r in rounds),
        final_counter=counter,
        rate_limited_rounds=sum(r["rate_limited"] for r in rounds),
        failures=dict(Counter(r["reason"] for r in rounds if not r["ok"])),
        attempts=rounds,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="*", help="batch short names or ordered JSONL paths")
    parser.add_argument(
        "--partial", action="store_true", help="allow an incomplete contiguous sample"
    )
    parser.add_argument("--json", action="store_true", help="include per-attempt scores in JSON")
    args = parser.parse_args()
    try:
        result = audit([resolve(p) for p in args.logs] or defaults(), args.partial)
    except (OSError, UnicodeError, Invalid) as exc:
        print("Invalid evidence:", exc, file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        for key in ("apps", "branches"):
            g = result[key]
            print(
                key,
                "tested",
                f"{g['tested']}/{g['expected']}",
                "first",
                g["first_pass"],
                "retry passes",
                f"{g['retry_pass']}/{g['retries']}",
                "recovered",
                len(g["recovered"]),
                "ever passed",
                g["ever_pass"],
                "latest",
                g["latest_pass"],
                "requests",
                g["requests"],
            )
            for label in ("first_fail", "recovered", "missing", "unresolved"):
                if g[label]:
                    print(" ", label, ", ".join(g[label]))
        print(
            "rounds",
            result["rounds"],
            "passed",
            result["passed"],
            "MAP requests",
            result["requests"],
            "final counter",
            result["final_counter"],
            "failures",
            result["failures"],
        )
        print("Complete" if result["complete"] else "Incomplete")
    return 0 if result["complete"] or args.partial else 1


if __name__ == "__main__":
    raise SystemExit(main())
