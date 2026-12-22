"""Exercise the native policy through its C ABI without touching any real frame.

Run inside the private, trusted staging directory:
    python3 -IBu tests/window_manager_flow.py native/libdisplay24.so

The library is loaded into this test process only. No hardware entry points,
driver settings, session files, application data or external services are used.
"""

import ctypes as C
from pathlib import Path
import random
import sys


def exercise(lib):
    def function(name, result, *args):
        f = getattr(lib, "pinea_wm_" + name)
        f.argtypes, f.restype = list(args), result
        return f

    integer, token = C.c_int, C.c_uint64
    bind = function("bind", token, integer)
    frame = function("frame", integer, token)
    panel = function("panel", integer, token, integer, integer)
    count = function("count", token, integer)

    sent = held = replay = rejected = 0
    rng = random.Random(26)
    previous = 0
    owners = (0, 1, 2, 2, 0, 1, 1, 0) * 10
    for episode, kind in enumerate(owners, 1):
        current = bind(kind)
        assert current != 0 and current != previous
        assert count(0) == episode and count(5) == 0 and count(6) == kind

        # A synthetic serial identifies the current and displayed application
        # contents. None means the primary plane has a software overlay baked in.
        last = primary = (episode, 0)
        assert frame(current) == 1
        sent += 1
        for step in range(1, 97):
            # Include both failed hardware attempts and reveals which receive
            # no further application frames. Static content must also refresh.
            rows = rng.choice((0, 1, 110, 479, 480, 480, rng.randrange(481)))
            hardware = rng.randrange(2)
            exposed = not rows or (hardware and rows < 480)
            repaint = panel(current, rows, hardware)
            assert repaint == int(exposed and last != primary)
            if repaint:
                assert frame(current) == 1
                primary = last
                replay += 1
                sent += 1
            if rows and not hardware:
                primary = None
            if exposed:
                assert primary == last
            assert count(5) == rows

            # Neither late media nor a delayed dismiss from a prior owner
            # is allowed to alter the new foreground, even on a same-app retry.
            assert frame(previous) == -1 and panel(previous, 0, 0) == -1
            assert count(5) == rows and count(6) == kind
            rejected += 2
            for n in range(rng.randrange(5)):
                last = (episode, step * 10 + n)
                action = frame(current)
                assert action == int(exposed)
                if action:
                    sent += 1
                    primary = last
                else:
                    held += 1
        previous = current

    assert [count(i) for i in range(1, 5)] == [sent, held, replay, rejected]
    print(
        "PASS WM bindings",
        len(owners),
        "panel events",
        len(owners) * 96,
        "direct decisions",
        sent,
        "coalesced",
        held,
        "replays",
        replay,
        "stale rejects",
        rejected,
    )


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("Pass the trusted staged renderer library (assertions required)")
    exercise(C.CDLL(str(Path(sys.argv[1]).resolve(strict=True))))
