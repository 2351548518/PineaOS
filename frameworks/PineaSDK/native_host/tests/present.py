"""Run on ARM with an inert Settings home page and a private fake compositor.

python3 -IB present.py /opt/pineacam/apps16 [path/to/candidate/pinea_runtime.py]

Compares only page drawing and SDK dispatch, not real scanout or animation.
No device requests, network page, hardware input, frame files or real overlays.
"""

import importlib.util
from pathlib import Path
from statistics import median
import sys
import time
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image  # Load once outside the temporary sys.modules fixtures.


def run(rt, force):
    count = pulses = 0
    reference = None
    samples = []
    start = 0

    class Fixture:
        def request(self, *args):
            raise AssertionError("unexpected device request")

    class App(rt.Application):
        def __init__(self, name, screen, adapter):
            super().__init__(name, screen, Fixture())
            assert self.window

        def frame(self):
            nonlocal count
            count += 1
            data = super().frame()
            assert not self.errors
            return data

        def poll(self):
            # Only vary whether the otherwise unchanged page must repaint.
            if force:
                self.dirty = True

    def bar():
        nonlocal start
        start = time.perf_counter_ns()
        return True

    def output(op, data):
        nonlocal pulses, reference
        samples.append((time.perf_counter_ns() - start) / 1e6)
        assert op == b"R" and len(data) == 640 * 480 * 3
        pulses += 1
        if reference is None:
            reference = data
        assert reference == data
        h.buffer = data

    def nothing(*args, **kwargs):
        pass

    h = NS(
        screen=None,
        ending=False,
        controls=None,
        bar=NS(poll=bar),
        buffer=None,
        app=NS(need_exit=lambda: pulses == 20, set_exit_flag=nothing),
        touch=NS(read=lambda: (0, 0, False)),
        output=output,
        activity_tick=nothing,
        standby=NS(maintain=nothing),
        ui=NS(),
        wait_desktop=nothing,
        tile_center=nothing,
        reveal_page=nothing,
        return_page=nothing,
    )
    stubs = {"native_return": NS(NEXT=NS(exists=lambda: False)), "navigation": NS(edge=None)}
    with patch.dict(sys.modules, stubs), patch.object(rt, "Application", App):
        rt.visit(h, nothing, {"id": "settings"})
    assert pulses == 20 and count == (21 if force else 2), (pulses, count)
    return reference, sum(samples), median(samples[1:])


if __name__ == "__main__":
    assert __debug__
    base = Path(sys.argv[1]).resolve(strict=True)
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else base / "sdk/pinea_runtime.py"
    spec = importlib.util.spec_from_file_location("subject", path)
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    rt.ROOT = base
    assert rt.native_host()
    times = {False: [], True: []}
    for i in range(4):
        seq = (True, False) if i % 2 == 0 else (False, True)
        rows = [run(rt, force) for force in seq]
        assert rows[0][0] == rows[1][0]
        for force, (_, total, pulse) in zip(seq, rows):
            times[force].append((total, pulse))
    for k in (True, False):
        total, pulse = zip(*times[k])
        print(
            "full" if k else "reuse",
            "20 pulses, draws incl. opening",
            21 if k else 2,
            "median total ms",
            round(median(total), 4),
            "median subsequent pulse ms",
            round(median(pulse), 5),
        )
    print("Equivalent RGB, no adapter requests")
