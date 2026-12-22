"""ARM64 same-frame comparison with no hardware or external calls.
Usage: python3 -IB compare_host.py old new
Only SDK modules and inert Rust UI libraries are used. No values or frames saved.
"""

import ctypes as c
import importlib.util
import sys, time, statistics, gc
from pathlib import Path

assert __debug__


def runtime(root, tag):
    loc = importlib.util.spec_from_file_location(tag, Path(root) / "sdk/pinea_runtime.py")
    mod = importlib.util.module_from_spec(loc)
    loc.loader.exec_module(mod)
    return mod


class Fixture:
    def request(self, *args):
        raise AssertionError("Unplanned adapter request")

    def media(self, *args):
        return None


old, new = runtime(sys.argv[1], "before"), runtime(sys.argv[2], "after")
if "--both-native" in sys.argv[3:]:
    assert old.native_host()
else:
    assert not old.native_host() if hasattr(old, "native_host") else True
assert new.native_host()
names = sorted(p.parent.name for p in new.ROOT.glob('*/libapp.so'))
assert len(names) == 51
times = [[], []]
totals = [0] * 4
errors = []


def run(page):
    assert page.handle
    if page.name == "photos":
        page.event(5, data=b"single_capture\n1")
    if page.name in ("app_store", "modelbest_update", "maixhub", "picoclaw"):
        page.event(5, data=b"sheet\nroot\tDemo\tOffline\nTest\tOffline")
    if page.name in (
        "local_chat",
        "local_vlm",
        "map_ocr_cam2",
        "map_omni_cam2",
        "map_vision_cam2",
        "map_voxcpm_cam2",
        "image_generation",
        "speech",
    ):
        page.event(5, data=b"ready\nlocal\n")
    lib = page.lib
    lib.pd_watch51.argtypes = [c.c_void_p, c.c_int]
    lib.pd_watch51.restype = None
    lib.pd_tree51.argtypes = [c.c_void_p, c.POINTER(c.c_void_p)]
    lib.pd_tree51.restype = c.c_size_t
    lib.pd_watch51(page.handle, 1)
    start = time.perf_counter_ns()
    raw = page.frame()
    ms = (time.perf_counter_ns() - start) / 1e6
    ptr = c.c_void_p()
    n = lib.pd_tree51(page.handle, c.byref(ptr))
    tree = c.string_at(ptr, n) if n else b""
    assert len(raw) == 640 * 480 * 3 and page.labels and not page.errors
    return raw, tree, ms


for i, name in enumerate(names):
    pair = [None, None]
    for j in (i % 2, 1 - i % 2):
        with (old, new)[j].Application(name, adapter=Fixture()) as p:
            if j:
                assert p.window
            raw, tree, ms = run(p)
            times[j].append(ms)
            pair[j] = (raw, tree)
            if j:
                totals = [a + b for a, b in zip(totals, p.native_stats)]
            del raw
    if pair[0] != pair[1]:
        errors.append((name, "rgb" if pair[0][0] != pair[1][0] else "tree"))
    del pair
    gc.collect()
print("Shared host comparison", len(names), "differences", errors)
print("Label cache hits, baked, FreeType, fallback", totals)
print("First paint median ms old,new", *(round(statistics.median(t), 3) for t in times))
assert not errors
