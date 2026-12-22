"""QA68 differential acceptance. Stage tests/ next to a private batch folder.

python -IB tests/board_acceptance.py --self-test
python3 -IBu tests/board_acceptance.py novel68 --batch old --paid
python3 -IBu tests/board_acceptance.py business67 --batch new --cases 7,3,6 --paid

A fresh batch creates an isolated session. A repeated token resumes only unused
slots of the same selection. A separate --local-camera flag is required for
preview cases. No albums, USB controllers, file writes or media tools in scope.
"""

import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from suite_names import MODULES

SUITES = (
    "novel68",
    "transfer68",
    "holdout68",
    "fresh68",
    "repeat68",
    "business67",
    "selectors67",
    "depth67",
    "preview67",
    "follow67",
    "pairs67",
    "reverse67",
    "selected67",
)
# USB controls and gallery are excluded even with the camera switch.
EXCLUDED = {"usb_hand_ctrl", "usb_pose_mario", "photos"}


def select(module, spec, count):
    source = module.CASES
    if spec is None:
        indices = tuple(range(1, len(source) + 1))
    else:
        if not re.fullmatch(r"[1-9]\d*(?:,[1-9]\d*)*", spec, flags=re.ASCII):
            raise ValueError("case IDs")
        indices = tuple(map(int, spec.split(",")))
    if len(set(indices)) != len(indices) or max(indices) > len(source):
        raise ValueError("case IDs")
    if count is not None and not 1 <= count <= len(indices):
        raise ValueError("count")
    chosen = tuple(source[i - 1] for i in indices)
    apps = {app for case in chosen[:count] for app in case.apps}
    if not apps or apps & EXCLUDED:
        raise ValueError("out-of-scope")
    return indices, chosen, apps


def run(args, suite, indices, chosen, apps):
    # Import only on the supervised board. Reuse the paired device idleness,
    # event bindings, duplicate ACK, foreground and VIN checks without patching
    # the original drivers. No client-side taps in a target application.
    import fcntl
    import board_business as core

    d, check = core.d, core.check
    check(apps <= core.PUBLIC | (core.PREVIEW if args.local_camera else set()), "scope")
    if "face_recognizer" in apps:
        check(not os.path.lexists("/root/.pineadesk/face_recognizer/known.bin"), "template")
    if "self_learn_classifier" in apps:
        check(
            not any(
                map(
                    os.path.lexists,
                    ["/root/.pineadesk/self_learn_classifier/classes.bin", "/root/my_classes.bin"],
                )
            ),
            "template",
        )
    core.suite = suite
    d.CASES = chosen
    d.APPS = apps
    d.SCREENS = {**core.g.SCREENS, **{"active " + a: a for a in apps}}
    args.count = len(chosen) if args.count is None else args.count
    args.max_posts = sum(c.limit for c in chosen)
    args.batch = args.suite + "-Q68-" + args.batch

    def run_trial(board, db, sid, batch, idx, cap, fd, token, record):
        item = chosen[idx - 1]
        record.update(
            original_case=indices[idx - 1],
            suite=args.suite,
            prompt_sha256=hashlib.sha256(item.prompt.encode()).hexdigest(),
        )
        result = core.run_case(board, db, sid, batch, idx, cap, fd, token, record)
        # Bind this exact test turn even on failure. Expose no screen, answer,
        # device reading, name of original chat or user trace in the audit.
        jid = record["job"]
        receipt = db.execute(
            "SELECT t.request_id,j.text,j.state,t.trace,t.photo,s.name FROM jobs j "
            "JOIN agent_turns t ON t.job=j.id AND t.sid=j.sid JOIN sessions s ON s.id=j.sid "
            "WHERE j.sid=? AND j.id=?",
            (sid, jid),
        ).fetchone()
        check(
            receipt
            and receipt[0] == d.request_key(batch, idx)
            and receipt[1] == "agent-goal " + item.prompt
            and receipt[2] == record["state"]
            and receipt[5] == "独立验收 64 " + batch
            and not receipt[4],
            "turn-mismatch",
        )
        trace = receipt[3] or ""
        check(hashlib.sha256(trace.encode()).hexdigest() == record["digest"], "trace-changed")
        actions = d.steps(db, sid, jid)
        check(all(tool in core.ALLOWED for tool, _ in actions), "unexpected-tool")
        record["http429"] = len(re.findall(r"(?m)^MAP .*?\bhttp=429\b", trace))
        record["rejected_steps"] = sum(state == "failed" for _, state in actions)
        if receipt[2] == "paused":
            # An unsolicited question has already failed the case. Never leave
            # a pending job or send a fabricated reply for it.
            check(
                not board.pressed(fd)
                and board.screen(token[0]) == board.GO
                and d.current(board) == sid
                and d.quiet(db),
                "session-changed",
            )
            board.call("tasks", op="cancel", id=str(jid), _sid=sid)
            check(
                db.execute("SELECT state FROM jobs WHERE sid=? AND id=?", (sid, jid)).fetchone()
                == ("cancelled",),
                "cleanup",
            )
            record["cancelled_after_observation"] = True
        return result

    d.run_case = run_trial
    folder = HERE.parent / args.suite
    folder.mkdir(mode=0o700, exist_ok=True)
    check(
        not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
        "batch-directory",
    )
    import device_acceptance
    import session

    with os.fdopen(
        os.open(HERE.parent / "qa68.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+b"
    ) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(
            apps <= {a["id"] for a in device_acceptance.list_apps()}
            and all(
                session.verified_port(a) if a == "settings" else device_acceptance.verified(a)
                for a in apps
            ),
            "packages",
        )
        print(
            json.dumps(
                dict(
                    batch=args.batch,
                    indices=indices[: args.count],
                    suite_hash=hashlib.sha256(Path(suite.__file__).read_bytes()).hexdigest(),
                    selection_hash=hashlib.sha256(repr(chosen).encode()).hexdigest(),
                )
            ),
            flush=True,
        )
        return d.batch_run(core.Board(device_acceptance), args, folder)


def self_test():
    import novel_public_ui

    for spec, count in [
        ("1,1", None),
        ("0", None),
        ("1,,3", None),
        ("999", None),
        ("2,3", 3),
        (None, -1),
        ("2", 0),
    ]:
        try:
            select(novel_public_ui, spec, count)
        except ValueError:
            continue
        raise AssertionError("unsafe selection")
    ids, items, apps = select(novel_public_ui, "3,1,2", 2)
    assert ids == (3, 1, 2) and items[0] == novel_public_ui.CASES[2] and len(items) == 3
    assert apps == set(items[0].apps) | set(items[1].apps)
    print("PASS selection validation, original case ordering and prefix scope")
    novel_public_ui.self_test()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("suite", nargs="?", choices=SUITES)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--paid", action="store_true")
    mode.add_argument("--self-test", action="store_true")
    parser.add_argument("--batch")
    parser.add_argument("--local-camera", action="store_true")
    parser.add_argument("--cases", help="Comma-separated original case numbers")
    parser.add_argument("--count", type=int, help="Prefix length, including previous attempts")
    args = parser.parse_args()
    if not __debug__ or not sys.flags.isolated:
        parser.error("requires -IB and assertions")
    if args.self_test:
        self_test()
        return 0
    if not args.suite or not re.fullmatch(r"[A-Za-z0-9]{1,16}", args.batch or ""):
        parser.error("specify a suite and a batch of 1-16 letters or digits")
    if sys.platform != "linux" or os.getuid() != 0:
        parser.error("supervised board only")
    os.umask(0o077)
    module = importlib.import_module(MODULES[args.suite])
    return run(args, module, *select(module, args.cases, args.count))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # Never print exception contents from hardware or service calls.
        reason = (
            str(exc)
            if type(exc).__name__ == "Invalid" and re.fullmatch("[a-zA-Z0-9_.-]{1,70}", str(exc))
            else type(exc).__name__
        )
        print("STOP", reason, flush=True)
        sys.exit(2)
