"""Exercise the installed semantic Back over a real Unix socket and shared frame.

Devices are stubbed. No app driver or user data, media or real input is used.
"""

from collections import deque
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
import sys, socket, threading, mmap, time

if __name__ != "__main__" or sys.argv[1:] != ["--offline"] or not __debug__:
    raise SystemExit(2)
ROOT = Path(__file__).resolve().parents[2]
APP = Path("/maixapp/apps/pinea_desk")
sys.path[:0] = [str(APP), str(ROOT / "projects/PineaSDK/tests"), "/opt/pineacam/apps16/sdk"]
import navigation_checks as sample
import session, client, main, navigation, shell_core, native_blit, pinea_runtime as sdk

assert len(sdk.CLIENTS) == 49 and sdk.BACK_INPUT == 1
shell_core.connect(native_blit)
assert navigation.native_edge is not None


def nothing(*a):
    pass


neutral = (0, 0, False)
image = bytes(640 * 480 * 3)


def exercise(name, swipe):
    assert session.verified(name) and session.sdk_ready(name), name
    events = deque()
    trace = []
    errors = []

    class Offline(sdk.Application):
        def __init__(self, name, screen):
            super().__init__(name, screen, adapter=sample.Adapter())
            if name in sample.SERVICES:
                self.event(5, data=b"sheet\nroot\tDemo\tOffline")
            depth = sample.nested(self)
            trace.clear()
            events.extend([neutral] * 18)
            events.extend(sample.CANCEL)
            for _ in range(depth + 1):
                events.extend(swipe)

        def event(self, op=0, *args, **kw):
            if op in (1, 2, 3, 4):
                trace.append(op)
            return super().event(op, *args, **kw)

        def frame(self, borrowed=False):
            self.dirty = False
            return image

        def poll(self):
            pass

    maix = NS(
        app=NS(need_exit=lambda: False, set_exit_flag=nothing),
        display=NS(),
        touchscreen=NS(),
        image=NS(),
        err=NS(Err=NS(ERR_NONE=0)),
        comm=NS(rm_default_comm_listener=nothing),
        key=NS(rm_default_listener=nothing),
    )
    chan = session.Session(name)
    chan.proc = NS(poll=lambda: None)
    gate = main.Gate(NS(read=events.popleft, available=lambda ms: True))

    def send(action):
        assert action == "back" and chan.request_back()

    def start(op, data):
        assert op == b"R" and len(data) == len(image)
        gate.enabled = True

    gate.intercept = navigation.EdgeFilter(send)
    a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
    with a, b, mmap.mmap(-1, session.CAPACITY) as frame:
        a.settimeout(2)
        b.settimeout(2)
        chan.sock = a
        chan.buffer = frame

        def run():
            try:
                client.serve(name, b, frame)
                b.sendall(b"E")
            except BaseException as exc:
                errors.append(exc)
                b.close()

        with (
            patch.dict(sys.modules, {"maix": maix}),
            patch.object(sdk, "Application", Offline),
            patch.object(sdk, "time", NS(monotonic=time.monotonic, sleep=nothing)),
            patch.object(Path, "cwd", return_value=session.APPS / name),
            patch.object(sys, "argv", []),
            patch.object(sys, "path", sys.path.copy()),
        ):
            worker = threading.Thread(target=run, daemon=True)
            worker.start()
            while chan.step(start, gate):
                pass
            worker.join(2)
            if errors:
                raise errors[0]
            assert not worker.is_alive() and chan.finished and not chan.stopping and not events, (
                name
            )
            assert chan.frames == len(trace) and trace and set(trace) == {4}, (
                name,
                trace,
                chan.frames,
            )
            return len(trace) - 1


total = 0
for name in sorted(sdk.CLIENTS):
    for swipe in (sample.LEFT, sample.RIGHT):
        total += exercise(name, swipe)
print(
    "PASS",
    len(sdk.CLIENTS),
    "hosted SDK apps x 2 edges over Unix socket,",
    total,
    "child transitions and 98 root exits",
)
