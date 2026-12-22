"""Local, single-use desktop requests from the unprivileged Go worker."""

import json
import math
import os
import re
import stat
import sys
import time
from collections import deque

REQUEST = "/var/lib/minicpm-go/desktop.request"
RUNTIME = "/run/minicpm-go-screen49"
_ALLOWED = frozenset(("settings", "read", "benchmark", "mode", "home", "pet"))
_watermark = time.monotonic()
_next_poll = 0.0
_tags = deque(maxlen=256)
_uid = None
# A parked Go window authorises only the run it explicitly yielded to.
# Never infer permission from an idle launcher or a previous parked chat.
_owner63 = None
_until63 = 0.0
_chat63 = None


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size)


def _current():
    try:
        info = os.lstat(REQUEST)
        return _stamp(info) if stat.S_ISREG(info.st_mode) else None
    except OSError:
        return None


# In particular, ignore a surviving file from another boot even if its
# monotonic timestamp happens to be in this boot's future.
_consumed = _current()


def _read(stamp):
    global _uid
    if _uid is None:
        import pwd

        _uid = pwd.getpwnam("minicpm-go").pw_uid
    fd = os.open(REQUEST, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        info = os.fstat(fd)
        if (
            not _uid
            or info.st_uid != _uid
            or not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) != 0o600
            or not 0 < info.st_size <= 1024
            or _stamp(info) != stamp
        ):
            raise ValueError("request metadata")
        data = os.read(fd, 1025)
        if len(data) != info.st_size or _current() != stamp:
            raise ValueError("request replaced")
        return data
    finally:
        os.close(fd)


def _fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate field")
    return fields


def scoped(obj):
    if "run" in obj or "origin" in obj:
        if (
            obj.get("origin") != "go"
            or type(obj.get("run")) is not str
            or not re.fullmatch("[0-9a-f]{16}", obj["run"])
        ):
            raise ValueError("invalid handoff")
        return obj["run"]
    return None


def _parse(raw, now):
    obj = json.loads(raw.decode("utf8"), object_pairs_hook=_fields)
    if type(obj) is dict and scoped(obj):
        del obj["origin"], obj["run"]
    if type(obj) is not dict or obj.keys() != {"tag", "start", "steps"}:
        raise ValueError("request fields")
    tag, start, steps = obj["tag"], obj["start"], obj["steps"]
    if (
        type(tag) is not str
        or not re.fullmatch("[0-9a-f]{16}", tag)
        or tag in _tags
        or type(start) not in (int, float)
        or not math.isfinite(start)
        or not _watermark < start <= now
        or now - start > 6
    ):
        raise ValueError("stale or repeated request")
    if (
        type(steps) is not list
        or not 2 <= len(steps) <= 8
        or not all(type(s) is str and s in _ALLOWED for s in steps)
        or any(a == "benchmark" and b != "mode" for a, b in zip(steps, steps[1:]))
        or not (steps[-1] == "home" or steps[-2:] in (["home", "pet"], ["home", "read"]))
    ):
        raise ValueError("invalid desktop plan")
    return tag, start, steps


def _publish(tag, status, trace, facts, total):
    import tempfile

    try:
        os.mkdir(RUNTIME, 0o755)
    except FileExistsError:
        pass
    info = os.lstat(RUNTIME)
    if not stat.S_ISDIR(info.st_mode) or info.st_uid or info.st_gid or info.st_mode & 0o022:
        raise OSError("unsafe result directory")
    if stat.S_IMODE(info.st_mode) != 0o755:
        os.chmod(RUNTIME, 0o755)
    raw = json.dumps(
        dict(tag=tag, status=status, done=trace, facts=facts, total=total),
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf8")
    fd, tmp = tempfile.mkstemp(dir=RUNTIME, prefix=".result-")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(raw)
            out.flush()
            if facts and any('"photo":' in item for item in facts):
                import pwd

                os.fchown(out.fileno(), 0, pwd.getpwnam("minicpm-go").pw_gid)
                os.fchmod(out.fileno(), 0o640)
            else:
                os.fchmod(out.fileno(), 0o644)
        os.replace(tmp, os.path.join(RUNTIME, "result"))
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _create(tag, steps, stamp, raw):
    from session import SDK_ROOT

    sdk = str(SDK_ROOT / "sdk")
    if sdk not in sys.path:
        sys.path.insert(0, sdk)
    from sdk_flow import Flow, validate

    validate(steps)

    class WorkerFlow(Flow):
        page = None

        def report(self):
            try:
                _publish(self.tag, self.status, self.trace, self.facts, len(self.steps))
            except OSError:
                if self.status == "active":
                    self.core.cancel()
                    self.status = "stop:result"
                    if self.page is not None:
                        self.page.result = "home"

        def enter(self, page):
            self.page = page
            return super().enter(page)

        def cancel(self, reason):
            if self.page is not None:
                self.page.result = "home"
            super().cancel(reason)

        def alive(self):
            if not super().alive():
                return False
            # A replacement, even with the same tag, is a different lease.
            try:
                if _read(stamp) == raw:
                    return True
            except (OSError, ValueError):
                pass
            self.cancel("withdrawn")
            return False

        def begin(self):
            if not self.alive():
                raise RuntimeError("request withdrawn")
            super().begin()

    return WorkerFlow(steps, tag)


def _busy(host):
    return (
        host.ui.settings
        or any(
            getattr(host, k, None)
            for k in (
                "ending",
                "current",
                "queued",
                "flow",
                "confirm",
                "error",
                "pressed",
                "drag",
                "pull",
                "rising",
                "wait_lift",
                "switch_card",
                "activity_page",
            )
        )
        or any(
            getattr(getattr(host, attr, None), name, False)
            for attr, names in (
                ("controls", ("busy", "moving", "visible")),
                ("buddy", ("opened", "sheet", "contact", "lens_request")),
                ("overlay", ("busy", "active")),
            )
            for name in names
        )
    )


def release():
    global _owner63, _until63, _chat63
    _owner63 = None
    _until63 = 0.0
    _chat63 = None


def hold(run):
    global _owner63, _until63
    _owner63 = run
    # One MAP decision can use up to 35 s. Physical input revokes this
    # grant immediately, even while the model is still responding.
    _until63 = time.monotonic() + 38.0


def controls(run):
    return run is not None and run == _owner63 and time.monotonic() < _until63


def go_offer(client, blocked):
    """One offer at an input boundary. The Rust UI can decline without leaving."""
    global _consumed
    if client.offer63 or client.card63:
        return False
    now = time.monotonic()
    if now < client.poll63:
        return False
    client.poll63 = now + 0.105
    stamp = _current()
    if not stamp or stamp == _consumed:
        return False
    try:
        raw = _read(stamp)
        packet = json.loads(raw.decode("utf8"), object_pairs_hook=_fields)
        if "owner" in packet:
            import screen_operator

            r = screen_operator.parse51(raw)
            if r["op"] == "check_photo":
                _consumed = stamp
                screen_operator.check_photo(r)
                return False
            if r["op"] not in ("open", "open_photo") or r["owner"] != r["tag"] or r["rev"]:
                return False
            total = 0
        else:
            total = len(_parse(raw, now)[2])
        run = scoped(packet)
        if not run:
            return False
        if packet["start"] <= _watermark or packet["tag"] in _tags:
            return False
        client.offer63 = (stamp, packet["tag"], run, total)
        if blocked or packet["start"] < client.started:
            decline(client)
            return False
        return True
    except (OSError, ImportError, TypeError, KeyError, ValueError, RuntimeError, AttributeError):
        return False


def decline(client):
    global _consumed
    if client.offer63:
        stamp, tag, _, total = client.offer63
        client.offer63 = None
        _consumed = stamp
        try:
            _publish(tag, "stop:busy", [], [], total)
        except OSError:
            pass


def accept(client):
    if client.offer63 is None:
        return True
    stamp, _, run, _ = client.offer63
    if _current() != stamp:
        decline(client)
        return False
    client.offer63 = None
    hold(run)
    client.handoff63 = True
    return True


def return_chat(host, r):
    """Queue on a fresh stack, acknowledging only after the first Go frame."""
    global _chat63
    import session

    if (
        host.ending
        or host.error
        or host.current
        or host.queued
        or host.ui.settings
        or host.touch.read()[2]
        or "minicpm_go" not in host.index
        or not session.verified("minicpm_go")
    ):
        release()
        _publish(r["tag"], "stop:busy", [], [], 0)
        return False
    release()
    _chat63 = (r["tag"], _current())
    host.queued = "@chat63"
    return True


def resume_chat(host):
    global _chat63
    if not _chat63:
        return
    tag, stamp = _chat63
    try:
        if (
            stamp
            and _current() == stamp
            and not host.touch.read()[2]
            and not host.ending
            and not host.ui.settings
        ):
            host.choose("minicpm_go")
    finally:
        if _chat63:
            _chat63 = None
            _publish(tag, "stop:busy", [], [], 0)


def chat_shown():
    global _chat63
    if _chat63:
        tag, stamp = _chat63
        _chat63 = None
        if stamp == _current():
            _publish(tag, "done", [], ["chat"], 0)


def poll(host):
    """Called by sample27 on a desktop frame before normal input handling."""
    global _next_poll, _consumed, _watermark
    now = time.monotonic()
    if now < _next_poll:
        return False
    _next_poll = now + 0.18
    stamp = _current()
    if not stamp or stamp == _consumed:
        return False
    # On return from Go the desktop performs one release check. Let it
    # consume that sample before inspecting a newly submitted request.
    if getattr(host, "wait_lift", False) and not host.touch.read()[2]:
        return False
    _consumed = stamp
    try:
        raw = _read(stamp)
        if b'"owner"' in raw:
            from screen_operator import dispatch

            return dispatch(host, raw, stamp)
        tag, start, steps = _parse(raw, time.monotonic())
        run = scoped(json.loads(raw.decode("utf8")))
        _watermark = start
        _tags.append(tag)
        busy = _busy(host) or (run and not controls(run))
        if busy or host.touch.read()[2]:
            _publish(tag, "stop:busy" if busy else "stop:touch", [], [], len(steps))
            return False
        try:
            flow = _create(tag, steps, stamp, raw)
        except (OSError, ImportError, SyntaxError, AttributeError, RuntimeError, ValueError):
            _publish(tag, "stop:unavailable", [], [], len(steps))
            return False
        if not flow.alive():
            return False
        flow.report()
        if not flow.alive():
            return False
        if run:
            hold(run)
        host.flow, host.queued = flow, "@sequence"
        return True
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        OverflowError,
        ImportError,
        SyntaxError,
    ):
        # Optional SDK or IPC failures must never take down the launcher.
        return False
