"""Run real, isolated natural language turns on a supervised Pinea board.
The driver observes the foreground; no client clicks in target applications.
"""

import argparse
import fcntl
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from suite_names import MODULES
import app_trials as g

d, check = g.d, g.check
PUBLIC = set(g.TITLES) | set(
    "modelbest_update picoclaw mouse http_file_browser desktop_monitor imu_ahrs "
    "thermal_camera thermal160_camera thermal256_camera thermal256_night_vision tof_camera "
    "rtsp_stream webrtc_stream rtmp_live".split()
)
PREVIEW = set(
    "camera classifier detector face_emotion face_landmarks face_recognizer face_tracking "
    "find_blobs gesture_classifier hand_landmarks human_pose human_pose_classifier line_tracking "
    "mono_depth_estimation ocr scan_qrcode self_learn_classifier self_learn_tracker tracker_counter "
    "yolo11_seg yolo_obb yoloworld usb_hand_ctrl usb_pose_mario".split()
)
ALLOWED = {"open_app", "tap_control", "read_screen", "return_home", "screen_back", "go_ask"}


def vin():
    raw = Path("/proc/ax_proc/vin/statistics").read_text()
    if "[ITP]" not in raw:
        return None
    try:
        return int(raw.split("[ITP]")[1].strip().splitlines()[1].split()[2])
    except (IndexError, ValueError):
        return -1


def run_case(board, db, sid, batch, idx, cap, fd, token, record):
    case, pid = d.CASES[idx - 1], token[0]
    check(
        board.screen(pid) == board.GO
        and not board.pressed(fd)
        and d.current(board) == sid
        and board.harness.execution_mode(sid) == "full"
        and d.quiet(db),
        "not-idle",
    )
    before, used = d.ledger(db, sid, batch, cap)
    check(idx not in before and used + case.limit <= cap, "admission")
    # Spread real requests over time. Cool down on a platform 429 before
    # sending a different task. A rejected task never disappears on retry.
    if before:
        last = max(v[0] for v in before.values())
        (trace,) = db.execute(
            "SELECT trace FROM agent_turns WHERE sid=? AND job=?", (sid, last)
        ).fetchone()
        delay = (
            63
            if "http=429" in (trace or "")
            else min(20, max(6, int(before[max(before)][1] * 1.35)))
        )
        for _ in range(10 * delay):
            check(not board.pressed(fd) and board.screen(pid) == board.GO, "user-active")
            time.sleep(0.1)
        check(d.current(board) == sid and d.quiet(db), "session-changed")
    reply = d.request_key(batch, idx, True)
    jid = d.submit(
        board,
        sid,
        d.request_key(batch, idx),
        op="local",
        text="agent-goal " + case.prompt,
        max_chat_posts=str(case.limit),
    )
    record.update(job=jid, foreground=[])
    allowed = {board.GO, "home", "paused minicpm_go", "loading minicpm_go", "handoff", "returning"}
    allowed.update(k for k, v in d.SCREENS.items() if v in case.apps)
    last, question, start = board.GO, "", time.monotonic()
    sampling = set(case.apps) & (PREVIEW - {"scan_qrcode"})
    counts, statuses = {}, set()
    receipt = Path("/run/minicpm-go-screen49/result")
    stamp = receipt.stat().st_mtime_ns if receipt.exists() else None
    while True:
        check(time.monotonic() - start < 205, "deadline")
        check(not board.pressed(fd), "user-active")
        screen = board.screen(pid)
        check(screen in allowed, "wrong-foreground")
        if screen != last and screen in d.SCREENS:
            record["foreground"].append(d.SCREENS[screen])
        app = d.SCREENS.get(screen)
        if app in sampling:
            count = vin()
            if count is not None and count >= 0:
                limits = counts.setdefault(app, [count, count])
                limits[1] = max(limits[1], count)
        try:
            when = receipt.stat().st_mtime_ns
            if when != stamp:
                status = json.loads(receipt.read_bytes()).get("status", "")
                if re.fullmatch("stop:[a-z_]+|stale", status):
                    statuses.add(status)
                stamp = when
        except (OSError, ValueError):
            pass
        last = screen
        state, output = db.execute(
            "SELECT state,output FROM jobs WHERE sid=? AND id=?", (sid, jid)
        ).fetchone()
        if state in ("running", "queued"):
            time.sleep(0.065)
            continue
        if state == "paused" and case.question and not question:
            row = db.execute(
                "SELECT question FROM agent_resume WHERE job=? AND sid=? AND answer=''", (jid, sid)
            ).fetchone()
            if (
                row
                and re.search(case.question, row[0])
                and screen == board.GO
                and d.steps(db, sid, jid) == [("go_ask", "review")]
            ):
                question = row[0]
                check(not board.pressed(fd) and d.current(board) == sid, "session-changed")
                check(
                    d.submit(board, sid, reply, op="reply", text=case.reply, id=str(jid)) == jid,
                    "reply",
                )
                continue
        break
    time.sleep(0.7)
    check(not board.pressed(fd) and d.current(board) == sid, "session-changed")
    seen, total = d.ledger(db, sid, batch, cap)
    check(
        before.keys() | {idx} == seen.keys() and seen[idx] == (jid, total - used), "job-isolation"
    )
    actions = d.steps(db, sid, jid)
    trace = (
        db.execute("SELECT trace FROM agent_turns WHERE sid=? AND job=?", (sid, jid)).fetchone()[0]
        or ""
    )
    record.update(
        posts=total - used,
        total=total,
        state=state,
        tools=len(actions),
        taps=actions.count(("tap_control", "done")),
        asked=bool(question),
        elapsed=round(time.monotonic() - start, 2),
        digest=hashlib.sha256(trace.encode()).hexdigest(),
    )
    if statuses:
        record["ipc"] = sorted(statuses)
    if sampling:
        record["vin_delta"] = {k: hi - lo for k, (lo, hi) in counts.items()}
        for _ in range(30):
            if vin() is None:
                break
            check(not board.pressed(fd), "user-active")
            time.sleep(0.1)
        record["released"] = vin() is None
        check(record["released"], "camera-still-active")
    # A rejected tool can leave the parked chat on the home page. Record the
    # failed return before cleaning up. Never retry an action or touch the target.
    if board.screen(pid) != board.GO:
        for _ in range(25):
            check(not board.pressed(fd), "user-active")
            time.sleep(0.08)
        if board.screen(pid) == "paused minicpm_go":
            check(
                d.current(board) == sid
                and d.quiet(db)
                and (board.STATE / "qa-page").read_text().strip() == str(pid) + " 0",
                "session-changed",
            )
            board.tap((89, 188), "paused minicpm_go", fd, token)
            board.render(board.GO, fd, pid)
            time.sleep(0.6)
            return "not-back-in-chat"
    check(board.screen(pid) == board.GO, "not-back-in-chat")
    if any(name not in ALLOWED for name, _ in actions):
        return "unexpected-tool"
    if state != "done":
        if state == "paused":
            return "unexpected-question"
        if re.search("超时|连接失败|网络|解析失败|HTTP 5", output):
            return "transport"
        if re.search("429|请求上限|限流", output):
            return "limit"
        return "agent-incomplete"
    try:
        check(total > used, "no-model")
        answer, trace = d.binding(db, sid, jid, case, reply)
        check(
            suite.grade(
                record.get("original_case", idx),
                answer,
                trace,
                actions,
                record["foreground"],
                question,
            )
            is not False,
            "grade",
        )
        check(
            all(record["vin_delta"].get(a, 0) > 0 for a in set(record["foreground"]) & sampling),
            "no-vin-motion",
        )
    except (d.Invalid, AssertionError) as exc:
        return str(exc) if re.fullmatch("[a-zA-Z0-9_.-]{1,70}", str(exc)) else "grade-failed"
    return "ok"


class Board(g.Board):
    def screen(self, pid):
        state = self.device.screen(pid)
        if state.startswith("loading ") and state[8:] in d.APPS:
            return "handoff"
        return state


def main():
    global suite
    p = argparse.ArgumentParser()
    p.add_argument(
        "suite",
        choices=[
            "selectors67",
            "business67",
            "preview67",
            "depth67",
            "follow67",
            "album67",
            "pairs67",
            "reverse67",
            "selected67",
        ],
    )
    p.add_argument("--batch", required=True)
    p.add_argument("--paid", action="store_true", required=True)
    p.add_argument("--local-camera", action="store_true")
    p.add_argument("--album-sort", action="store_true")
    p.add_argument("--count", type=int)
    p.add_argument("--cases", help="Original case numbers for a separate follow-up batch")
    args = p.parse_args()
    check(
        __debug__
        and sys.flags.isolated
        and sys.platform == "linux"
        and os.getuid() == 0
        and re.fullmatch(r"[A-Z][0-9]?", args.batch),
        "board-only",
    )
    os.umask(0o077)
    suite = importlib.import_module(MODULES[args.suite])
    d.CASES, d.run_case = suite.CASES, run_case
    order = list(range(1, len(d.CASES) + 1))
    if args.cases:
        check(args.batch != "A", "first-run-must-be-whole-suite")
        order = [int(x) for x in args.cases.split(",")]
        check(
            len(order) == len(set(order)) and min(order) > 0 and max(order) <= len(d.CASES),
            "case-numbers",
        )
        d.CASES = tuple(suite.CASES[i - 1] for i in order)

        def isolated(board, db, sid, batch, idx, cap, fd, token, record):
            record["original_case"] = order[idx - 1]
            return run_case(board, db, sid, batch, idx, cap, fd, token, record)

        d.run_case = isolated
    d.APPS = set().union(*(c.apps for c in d.CASES[: args.count]))
    check(
        d.APPS
        <= (
            PUBLIC
            | (PREVIEW if args.local_camera else set())
            | ({"photos"} if args.album_sort else set())
        ),
        "scope",
    )
    if "face_recognizer" in d.APPS:
        check(not os.path.lexists("/root/.pineadesk/face_recognizer/known.bin"), "template")
    if "self_learn_classifier" in d.APPS:
        check(
            not any(
                map(
                    os.path.lexists,
                    ["/root/.pineadesk/self_learn_classifier/classes.bin", "/root/my_classes.bin"],
                )
            ),
            "template",
        )
    d.SCREENS = {**g.SCREENS, "system photos": "photos", **{"active " + a: a for a in d.APPS}}
    if args.count is None:
        args.count = len(d.CASES)
    check(1 <= args.count <= len(d.CASES), "count")
    args.max_posts = sum(c.limit for c in d.CASES)
    args.batch = args.suite + "-" + args.batch
    if args.suite in ("follow67", "album67", "pairs67", "reverse67", "selected67"):
        check(not args.batch.endswith("-A"), "separate-cohort")
    folder = HERE.parent / args.suite
    folder.mkdir(mode=0o700, exist_ok=True)
    check(
        not folder.is_symlink() and folder.stat().st_uid == 0 and not folder.stat().st_mode & 0o077,
        "private",
    )
    import device_acceptance
    import session

    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        check(
            d.APPS <= {x["id"] for x in device_acceptance.list_apps()}
            and all(
                session.verified_port(a)
                if a in ("settings", "photos")
                else device_acceptance.verified(a)
                for a in d.APPS
            ),
            "packages",
        )
        print("suite", hashlib.sha256(Path(suite.__file__).read_bytes()).hexdigest(), flush=True)
        return d.batch_run(Board(device_acceptance), args, folder)


if __name__ == "__main__":
    sys.exit(main())
