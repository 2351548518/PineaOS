"""Explicit, bounded background sessions. No service on boot except the job engine."""

from contextlib import suppress
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
UI = Path("/var/lib/minicpm-go-ui")
TALK = UI / "talk.json"
PROC = Path("/proc")
ENGINE = "minicpm-go-talk"
GESTURE = "minicpm-go-gesture"


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), "utf8")
    tmp.chmod(0o600)
    tmp.replace(path)


def load(path):
    try:
        return json.loads(path.read_text("utf8"))
    except (OSError, ValueError):
        return {}


def remaining():
    try:
        with TALK.open("rb") as stream:
            raw = stream.read(513)
        if len(raw) > 512:
            return 0
        record = json.loads(raw)
        pid, until, start = record["pid"], record["until"], record["start"]
        if type(pid) is not int or not 1 < pid <= 4194304 or type(until) not in (float, int):
            return 0
        left = until - time.monotonic()
        if not 0 < left <= 180 or not start or start != proc_start(PROC / str(pid)):
            return 0
        return math.ceil(left)
    except (OSError, IndexError, TypeError, KeyError, ValueError, OverflowError, RecursionError):
        return 0


def proc_start(proc):
    # A recycled PID must not make the UI show a live microphone.
    fields = (proc / "stat").read_bytes().rsplit(b") ", 1)[1].split()
    return None if fields[0] in (b"Z", b"X", b"x") else fields[19].decode("ascii")


def launch(unit, args, *, visual=False, cloud=False):
    command = [
        "systemd-run",
        "--collect",
        "--quiet",
        "--unit=" + unit,
        "-p",
        "RuntimeMaxSec=" + ("187" if unit == ENGINE else "129" if cloud else "43"),
        "-p",
        "TimeoutStopSec=5",
        "-p",
        "NoNewPrivileges=yes",
        "-p",
        "PrivateTmp=yes",
        "-p",
        "ProtectSystem=strict",
        "-p",
        "ProtectHome=yes",
        "-p",
        "ReadWritePaths=" + str(UI),
    ]
    if unit == GESTURE:
        command += ["-p", "DevicePolicy=closed", "-p", "DeviceAllow=/dev/input/event1 rw"]
        if not cloud:
            command += ["-p", "PrivateNetwork=yes"]
        else:
            command += ["-p", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6"]
        if visual:
            for name in (
                "ax_sys",
                "ax_cmm",
                "ax_pool",
                "ax_os_mem",
                "vo_layer0",
                "vo_wbc0",
                "vo_dbg",
            ):
                command += ["-p", "DeviceAllow=/dev/" + name + " rw"]
    elif unit == ENGINE:
        # The supervisor holds the audio lock. The unprivileged worker only
        # reads credentials and sends workspace changes to the local service.
        from live import BUSY

        command += ["-p", "ReadWritePaths=" + str(BUSY.parent)]
    else:
        raise ValueError("未知的后台任务")
    result = subprocess.run(
        command + ["/usr/local/bin/python3", "-I", "-B"] + args,
        timeout=6,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if result.returncode:
        raise ValueError("后台任务已存在或无法启动")


def start_gesture(target, actions, goal="", scope=None):
    from gestures import validate

    if scope is not None:
        import operator_scope

        if actions != [] or not goal or scope.get("target") != target:
            raise ValueError("自主操作授权无效")
        payload = operator_scope.grant(scope, goal)
    else:
        validate(target, actions)
        payload = goal
    (UI / "gesture-control").unlink(missing_ok=True)
    local = target == "benchmark"
    request = dict(target=target, actions=actions)
    if not goal:
        launch(GESTURE, [str(ROOT / "gesture_runner.py"), json.dumps(request)], visual=local)
        return
    if not goal.strip() or len(goal) > 96 or len(actions) > 4:
        raise ValueError("目标或候选数量有误")
    import tempfile

    with tempfile.NamedTemporaryFile(prefix="inspect-", dir=UI, delete=False) as f:
        f.write(payload.encode())
        if scope is not None:
            request["operator"] = True
        request["grant"] = Path(f.name).name
    try:
        launch(
            GESTURE, [str(ROOT / "gesture_runner.py"), json.dumps(request)], visual=True, cloud=True
        )
    except BaseException:
        Path(f.name).unlink(missing_ok=True)
        raise


def stop_session(name):
    if name not in (GESTURE, ENGINE):
        return
    if name == GESTURE:
        # Permit the helper to finish the current up event before stopping.
        (UI / "gesture-control").write_text("cancel")
        return
    subprocess.run(["systemctl", "stop", name], timeout=8, stderr=subprocess.DEVNULL)


def valid_sid(sid):
    return isinstance(sid, str) and sid.isascii() and sid.isdecimal() and len(sid) <= 18


def start_talk(sid=None):
    if remaining():
        raise ValueError("后台通话已在运行")
    if sid is not None and not valid_sid(sid):
        raise ValueError("会话编号无效")
    launch(ENGINE, [str(ROOT / "background.py"), "supervise"] + ([sid] if sid else []))
    for _ in range(25):
        if remaining():
            return
        time.sleep(0.12)
    stop_session(ENGINE)
    raise ValueError("后台通话未就绪，请确认设备未被占用")


def supervise(sid=None):
    import pwd, grp
    from live import resources

    account = pwd.getpwnam("minicpm-go")
    audio = grp.getgrnam("audio").gr_gid
    child = None

    def stop(*_):
        raise SystemExit()

    signal.signal(signal.SIGTERM, stop)
    with resources():
        try:
            child = subprocess.Popen(
                [sys.executable, "-I", "-B", str(ROOT / "background.py"), "talk"]
                + ([sid] if sid else []),
                user=account.pw_uid,
                group=account.pw_gid,
                extra_groups=[audio],
                cwd="/var/lib/minicpm-go",
                env={"PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"},
                umask=0o077,
            )
            save(
                TALK,
                dict(
                    pid=os.getpid(),
                    start=proc_start(Path("/proc/self")),
                    until=time.monotonic() + 180,
                ),
            )
            with suppress(subprocess.TimeoutExpired):
                child.wait(180)
        finally:
            TALK.unlink(missing_ok=True)
            if child and child.poll() is None:
                child.terminate()
                try:
                    child.wait(3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


async def talk(sid=None):
    import asyncio
    from harness import call
    from live import Live, SessionError, voice_failure

    controller = Live()
    controller.background = True
    controller.active = True
    sid = sid or str(call("timeline", op="probe")["session"]["id"])
    controller.expected_sid = sid
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    final = "后台语音已结束"
    limit = asyncio.timeout(177)
    try:
        async with limit:
            await controller._run()
    except asyncio.CancelledError:
        pass
    except Exception as err:
        # The supervisor's own deadline is a normal end. A timeout inside
        # _run() belongs to a particular stage and must reach the timeline.
        phase = getattr(controller, "phase", "local")
        if not limit.expired():
            if phase in ("connect", "session") or isinstance(
                err, (TimeoutError, ConnectionError, SessionError)
            ):
                final = "后台语音 · " + voice_failure(err, phase)
            else:
                final = "后台语音已中断 · " + type(err).__name__
    finally:
        with suppress(Exception):
            call("record", role="voice", text=final, _sid=sid)


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):
        sys.exit(2)
    sid = sys.argv[2] if len(sys.argv) == 3 else None
    if sid is not None and not valid_sid(sid):
        sys.exit(2)
    if sys.argv[1] == "supervise":
        supervise(sid)
    elif sys.argv[1] == "talk":
        import asyncio

        asyncio.run(talk(sid))
