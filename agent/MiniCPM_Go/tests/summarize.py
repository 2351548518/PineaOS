"""Local read-only QA68 report. Does not open the board, API or live database.

python -IB tests/summarize.py
python -IB tests/summarize.py --old old --new new --json
python -IB tests/summarize.py --root build/chat68 --suite novel68
python -IB tests/summarize.py --new shipped --files-batch F --json

Only compare the same predeclared suite, selection, original case and prompt
in independent sessions. Keep repeat batches separate. Never print prompts,
answers, application content or private chat identifiers.
"""

import argparse
from collections import Counter
import hashlib
import importlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from suite_names import MODULES

sys.dont_write_bytecode = True
from board_acceptance import SUITES

# These failures come after full action checks in the public-page oracles.
ANSWER = {"answer", "answer-mismatch", "negative-answer"}
# Preserve malformed or ambiguous receipt cases as unknown rather than
# concluding that a physical action did or did not occur.
ACTION = set(
    """missing-first-window wrong-controls-or-return wrong-route-or-repeat
app-order sample-order missed-tap wrong-clarification missing-clarification
unexpected-clarification unrequested-app outside-scope not-back-in-chat
incomplete-preview-cycle settings-restore not-restored-or-wrong-order
sample-toggle live-toggle tab-not-restored preview-toggle scan-not-restored
pause-cycle imu-cycle cycle mode-not-restored changed-mode page-not-restored
not-resumed preview-not-live sound-return store-return no-change""".split()
)
STATUS = ("ok", "answer", "action", "unknown_done", "incomplete", "unrated")
BADGES = dict(zip(STATUS, ["通过", "答复未过", "操作未过", "完成存疑", "未完成", "未知"]))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def lines(path):
    err = "replace" if path.suffix == ".log" else "strict"
    for n, line in enumerate(path.read_text(encoding="utf-8-sig", errors=err).splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            if path.suffix == ".log":
                continue
            raise ValueError(f"{path.name} invalid JSON line {n}") from None
        if isinstance(obj, dict):
            yield obj
        elif path.suffix != ".log":
            raise ValueError(f"{path.name} invalid row {n}")


def status(row):
    state, outcome = row.get("state"), row.get("outcome")
    if state in {"cancelled", "failed", "paused"}:
        return "incomplete"
    if state != "done":
        return "unrated"
    if outcome == "ok":
        return "ok"
    if outcome in ANSWER:
        return "answer"
    if outcome in ACTION:
        return "action"
    return "unknown_done"


def identity(suite, header, marker, rows):
    """Check local source hashes and case dataclasses including clarification text."""
    module = importlib.import_module(MODULES[suite])
    source = Path(module.__file__).read_bytes()
    stamps = {sha(source): "full"}
    if suite == "fresh68":
        # Reconstruct the exact historical source for old traces. Changes to
        # any test, prompt or grader invalidate this match.
        prior = source.replace(
            b'projects = HERE.parents[2]/"apps"\n', b'projects = HERE.parents[1]\n', 1
        )
        if sha(prior) == "cb50fa1d0a665dcc55fce06e40530f4d454d6ee8a59e57bcfaaea88b92a1f8ea":
            stamps[sha(prior)] = "pre-migration"
    if suite == "novel68":
        # The first baseline preceded the addition of the trailing offline
        # self-test. Require exact bytes of everything preceding that function.
        body, sep, _ = source.partition(b"\ndef self_test():")
        if sep:
            stamps[sha(body.rstrip() + b"\n\n")] = "pre-self-test"
    source_stamp = header.get("suite_hash")
    grading = stamps.get(source_stamp, "unknown")
    selection = header.get("selection_hash")
    expected_indices = header.get("indices", [])
    if not isinstance(expected_indices, list):
        expected_indices = []
    check = False
    if (
        expected_indices
        and all(type(i) is int and 1 <= i <= len(module.CASES) for i in expected_indices)
        and len(set(expected_indices)) == len(expected_indices)
    ):
        selected = tuple(module.CASES[i - 1] for i in expected_indices)
        # --count logs only a prefix. The marker still covers the entire
        # selection. Prove a full natural-order prefix when possible.
        candidates = [selected]
        if expected_indices == list(range(1, len(selected) + 1)):
            candidates.append(module.CASES)
        check = selection == marker.get("suite") and any(
            sha(repr(items).encode()) == selection for items in candidates
        )
    for row in rows:
        slot, number = row.get("case"), row.get("original_case")
        if type(number) is not int or not 1 <= number <= len(module.CASES):
            raise ValueError(f"{suite} invalid original case")
        row["prompt_verified"] = sha(module.CASES[number - 1].prompt.encode()) == row.get(
            "prompt_sha256"
        )
        row["index_verified"] = (
            type(slot) is int
            and 1 <= slot <= len(expected_indices)
            and expected_indices[slot - 1] == number
        )
    return dict(
        grader=grading,
        suite_hash=source_stamp,
        selection_hash=selection,
        selection_verified=check,
        planned_indices=expected_indices,
    )


def aggregate(rows):
    counts = Counter(r["status"] for r in rows)
    known_done = counts["ok"] + counts["answer"] + counts["action"] + counts["unknown_done"]

    def total(field):
        if not all(type(r.get(field)) is int and r[field] >= 0 for r in rows):
            return None
        return sum(r[field] for r in rows)

    def apps(accepted):
        return sorted(
            {
                a
                for r in rows
                if not accepted or r["status"] == "ok"
                for a in r.get("foreground", ())
                if re.fullmatch("[a-z0-9_]+", a)
            }
        )

    return dict(
        rows=len(rows),
        unverified=len(rows) - counts["ok"],
        reported_done=known_done,
        done_but_unaccepted=known_done - counts["ok"],
        **{name: counts[name] for name in STATUS},
        posts=total("posts"),
        http429=total("http429"),
        tools=total("tools"),
        taps=total("taps"),
        observed_apps=apps(False),
        apps_in_pass=apps(True),
        missing_foreground=sum("foreground" not in r for r in rows),
    )


def batch(path, suite, headers):
    records = list(lines(path))
    rows = [r for r in records if "case" in r]
    summaries = [r for r in records if "attempted" in r]
    if (
        len(rows) + len(summaries) != len(records)
        or any(r.get("batch") != path.stem for r in records)
        or any(r.get("suite") != suite for r in rows)
    ):
        raise ValueError(f"{path.name} invalid batch binding")
    if len({r.get("original_case") for r in rows}) != len(rows):
        raise ValueError(f"{path.name} duplicate case")
    marker_path = path.with_suffix(".json")
    marker = json.loads(marker_path.read_text("utf-8-sig")) if marker_path.exists() else {}
    matching = headers.get(path.stem, [])
    # Resumes may use longer prefixes but cannot change their selection.
    if len({(h.get("suite_hash"), h.get("selection_hash")) for h in matching}) > 1:
        raise ValueError(f"{path.name} inconsistent source or selection across resumes")
    header = max(matching, key=lambda h: len(h.get("indices", [])), default={})
    proofs = identity(suite, header, marker, rows)
    for r in rows:
        r["status"] = status(r)
    stats = aggregate(rows)
    summary = summaries[-1] if summaries else {}
    posted = summary.get("posts")
    total = 0
    ledger_ok = True
    for r in rows:
        if type(r.get("posts")) is not int:
            ledger_ok = False
            break
        total += r["posts"]
        ledger_ok &= r.get("total") == total
    summary_ok = (
        ledger_ok
        and bool(summary)
        and summary.get("attempted") == len(rows)
        and summary.get("passed") == stats["ok"]
        and summary.get("unverified") == len(rows) - stats["ok"]
        and posted is not None
        and posted == stats["posts"]
        and summary == records[-1]
    )
    details = [
        {
            k: r.get(k)
            for k in (
                "case",
                "original_case",
                "job",
                "prompt_sha256",
                "prompt_verified",
                "index_verified",
                "status",
                "state",
                "outcome",
                "posts",
                "http429",
                "tools",
                "taps",
                "asked",
                "foreground",
                "rejected_steps",
            )
        }
        for r in rows
    ]
    return dict(
        suite=suite,
        batch=path.stem,
        **proofs,
        **stats,
        summary_verified=summary_ok,
        unobserved_slots=sorted(
            set(proofs["planned_indices"]) - {r["original_case"] for r in rows}
        ),
        marker_present=bool(marker.get("sid")),
        held=summary.get("held"),
        cases=details,
    ), marker.get("sid")


def compare(old, new, sessions):
    why = []
    if not old or not new:
        why.append("missing-batch")
    else:
        if old["grader"] == "unknown" or new["grader"] == "unknown":
            why.append("unknown-grader")
        if (
            not old["selection_verified"]
            or not new["selection_verified"]
            or old["selection_hash"] != new["selection_hash"]
            or old["planned_indices"] != new["planned_indices"]
        ):
            why.append("selection-unverified")
        if not old["summary_verified"] or not new["summary_verified"]:
            why.append("incomplete-ledger")
        if any(not k for k in sessions) or len(set(sessions)) != 2:
            why.append("session-binding")
        jobs = [r["job"] for g in (old, new) for r in g["cases"]]
        if any(type(k) is not int for k in jobs) or len(set(jobs)) != len(jobs):
            why.append("job-binding")

    def index(b):
        return {r["original_case"]: r for r in b["cases"]} if b else {}

    a, b = index(old), index(new)
    change = Counter()
    details = []
    for i in sorted(set(a) | set(b)):
        left, right = a.get(i, {}), b.get(i, {})
        prompt = bool(
            left.get("prompt_verified")
            and right.get("prompt_verified")
            and left["prompt_sha256"] == right["prompt_sha256"]
        )
        slot = bool(
            left.get("index_verified")
            and right.get("index_verified")
            and left["case"] == right["case"]
        )
        result = "unmatched"
        if not why and prompt and slot and "unrated" not in (left["status"], right["status"]):
            was, now = left["status"] == "ok", right["status"] == "ok"
            result = {
                (False, True): "fixed",
                (True, False): "regressed",
                (True, True): "both_pass",
                (False, False): "both_unaccepted",
            }[was, now]
        change[result] += 1
        details.append(
            dict(
                original_case=i,
                prompt_match=prompt,
                slot_match=slot,
                old=left.get("status"),
                new=right.get("status"),
                result=result,
            )
        )
    return dict(
        blockers=why,
        matched=len(details) - change["unmatched"],
        old_matched_ok=change["both_pass"] + change["regressed"],
        new_matched_ok=change["both_pass"] + change["fixed"],
        transitions=dict(change),
        pairs=details,
    )


def file_batches(root):
    """Keep scratch trials separate: their observer only records window counts."""
    out = {}
    for path in sorted((root / "files67").glob("files67-*.jsonl")):
        import file_operations as files

        key = path.stem
        meta = json.loads(path.with_suffix(".json").read_text("utf-8-sig"))
        log = root / (key + ".log")
        headers = [h for h in lines(log) if "grader" in h] if log.exists() else []
        rows = list(lines(path))
        cases = [r for r in rows if "case" in r]
        last = rows[-1] if rows else {}
        posts = 0
        ok = 0
        ledger = bool(meta.get("sid") and meta.get("suite") == files.SUITE and headers)
        ledger &= all(
            h.get("batch") == key
            and h.get("suite") == files.SUITE
            and h.get("grader") == files.GRADER
            and h.get("driver") == files.g.DRIVER
            and h.get("cases") == len(files.CASES)
            for h in headers
        )
        for i, r in enumerate(cases, 1):
            n = r.get("posts")
            if type(n) is not int or n < 0 or i > len(files.CASES) or n > files.CASES[i - 1].limit:
                raise ValueError("invalid scratch ledger")
            posts += n
            ledger &= (
                r["case"] == i
                and r.get("batch") == key
                and r.get("total") == posts
                and type(r.get("job")) is int
            )
            ok += status(r) == "ok"
        ledger &= (
            last.get("batch") == key
            and last.get("attempted") == len(cases)
            and last.get("posts") == posts
            and last.get("passed") == ok
            and last.get("unverified") == len(cases) - ok
            and not last.get("held")
            and len({r.get("job") for r in cases}) == len(cases) == len(files.CASES)
        )
        out[key] = dict(
            verified=ledger,
            rows=len(cases),
            ok=ok,
            posts=posts,
            cases=[
                {
                    k: r.get(k)
                    for k in ("case", "job", "outcome", "state", "posts", "tools", "windows")
                }
                for r in cases
            ],
        )
    return out


def combined(report, files_batch):
    """Count only complete, disjoint, independently scored batches.

    The scratch observer has no per-application foreground identities. Keep
    these tasks in the denominator without inferring extra application IDs.
    """
    rows = []
    groups = {}
    for key, b in report["batches"].items():
        if key != b["suite"] + "-Q68-" + report["new"]:
            continue
        if not (
            b["grader"] != "unknown"
            and b["summary_verified"]
            and b["selection_verified"]
            and not b["unobserved_slots"]
            and b["held"] == 0
            and b["marker_present"]
            and all(r["prompt_verified"] and r["index_verified"] for r in b["cases"])
        ):
            raise ValueError("incomplete or unmatched batch " + key)
        groups[b["suite"]] = b["cases"]
    scratch = report["scratch"].get("files67-" + files_batch)
    if not groups or not scratch or not scratch["verified"]:
        raise ValueError("missing window results or unverified file batch")
    groups["files67"] = scratch["cases"]

    def passed(r):
        return r["state"] == "done" and r["outcome"] == "ok"

    def counts(items):
        ok = sum(passed(r) for r in items)
        done = sum(r["state"] == "done" for r in items)
        return dict(
            trials=len(items),
            ok=ok,
            done=done,
            done_but_unaccepted=done - ok,
            posts=sum(r["posts"] for r in items),
            tools=sum(r["tools"] for r in items),
        )

    for cases in groups.values():
        rows.extend(cases)
    if any(type(r["job"]) is not int for r in rows) or len({r["job"] for r in rows}) != len(rows):
        raise ValueError("invalid or reused job")
    return dict(
        **counts(rows),
        files_batch=files_batch,
        suites={name: counts(items) for name, items in groups.items()},
        observed=sorted({a for r in rows for a in r.get("foreground", [])}),
        passed_apps=sorted({a for r in rows if passed(r) for a in r.get("foreground", [])}),
    )


def summarize(root, old="old", new="new", suite=None):
    headers = {}
    for p in root.glob("*.log"):
        for row in lines(p):
            if "batch" in row and "suite_hash" in row:
                headers.setdefault(row["batch"], []).append(row)
    batches, sessions = {}, {}
    for path in sorted(root.glob("*/*.jsonl")):
        key = path.parent.name
        if key not in SUITES or (suite and key != suite):
            continue
        prefix = key + "-Q68-"
        if not path.stem.startswith(prefix):
            continue
        data, sid = batch(path, key, headers)
        batches[path.stem], sessions[path.stem] = data, sid
    comparisons = {}
    for key in sorted({v["suite"] for v in batches.values()}):
        a, b = key + "-Q68-" + old, key + "-Q68-" + new
        comparisons[key] = compare(
            batches.get(a), batches.get(b), [sessions.get(a), sessions.get(b)]
        )
    return dict(
        batches=batches,
        comparisons=comparisons,
        old=old,
        new=new,
        scratch={} if suite else file_batches(root),
        shared_grader_hashes="unknown",
        billed_requests="unknown",
        per_app_taps="unknown",
    )


def print_text(report):
    for name, group in report["scratch"].items():
        print(
            name,
            f"文件验收通过 {group['ok']}/{group['rows']}，聊天计数 {group['posts']}，总账 {group['verified']}。",
        )
    for group in report["batches"].values():
        q = lambda k: group[k] if group[k] is not None else "未知"
        print(
            group["batch"],
            f"通过 {q('ok')}/{q('rows')}，未通过验收 {q('unverified')}，系统报完成 {q('reported_done')}，"
            f"报完成未通过 {q('done_but_unaccepted')}，其中答复 {q('answer')}、操作 {q('action')}、"
            f"原因未知 {q('unknown_done')}。未完成 {q('incomplete')}，未评级 {q('unrated')}。",
        )
        print(
            f"  聊天计数 {q('posts')}，轨迹 429 次数 {q('http429')}，工具步骤 {q('tools')}，"
            f"点击 {q('taps')}，前台应用 {len(group['observed_apps'])}，通过任务涉及 {len(group['apps_in_pass'])}。"
        )
        if group["missing_foreground"] or group["unobserved_slots"]:
            print(f"  缺少前台记录 {q('missing_foreground')}，缺少样本 {q('unobserved_slots')}。")
        print(
            f"  评分脚本 {q('grader')}，选择摘要 {q('selection_verified')}，总账 {q('summary_verified')}，"
            "指令与题号核对通过",
            sum(r["index_verified"] and r["prompt_verified"] for r in group["cases"]),
        )
    for key, c in report["comparisons"].items():
        print(
            key,
            report["old"],
            "→",
            report["new"],
            "可比",
            c["matched"],
            c["transitions"],
            *c["blockers"],
        )
        for p in c["pairs"]:
            print(
                f"  {p['original_case']:02d}",
                BADGES.get(p["old"], "缺失"),
                "→",
                BADGES.get(p["new"], "缺失"),
                p["result"],
            )
    print(
        "共享评分依赖的历史摘要、按应用拆分的点击次数、实际计费请求数均未知。"
        "聊天计数取自任务台账。未通过答复可能包括格式差异。"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE.parent / "build" / "chat68")
    parser.add_argument("--suite", choices=SUITES)
    parser.add_argument("--old", default="old")
    parser.add_argument("--new", default="new")
    parser.add_argument(
        "--files-batch", metavar="TAG", help="include matched window and scratch totals"
    )
    parser.add_argument("--json", action="store_true")
    opts = parser.parse_args()
    report = summarize(opts.root, opts.old, opts.new, opts.suite)
    if opts.files_batch:
        if opts.suite:
            parser.error("--files-batch requires all suites")
        report["installed"] = combined(report, opts.files_batch)
    if not report["batches"]:
        parser.error("no QA68 batches found")
    if opts.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_text(report)
        if "installed" in report:
            a = report["installed"]
            print(
                f"合计 {a['ok']}/{a['trials']}，报完成 {a['done']}，其中未验收 {a['done_but_unaccepted']}，观察到 {len(a['observed'])} 个前台应用。"
            )
