"""Compare two staged settings bundles offscreen: python3 -IB benchmark_menu.py old new.

Each directory has sdk/pinea_runtime.py and settings/{libapp.so,settings_adapter.py,
settings_wireless.py}. Each child measures one first open and 15 subsequent opens.
No desktop, real network, input, display, or camera is required. Frame checks are
in memory only. Timings exclude hashes, memory sampling and interpreter startup.
"""

import gc
import hashlib
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
import time


REPEATS = 15
POLLS = 1000
STRIDE = 640 * 3


def memory_kib():
    """Linux reports smaps and smaps_rollup in KiB. Exclude shared pages from private."""
    for name in ("smaps_rollup", "smaps"):
        try:
            fields = dict.fromkeys(("Pss:", "Private_Dirty:", "Private_Clean:", "Rss:"), 0)
            with (Path("/proc/self") / name).open("rb") as lines:
                for line in lines:
                    key = line.split(b":", 1)[0].decode("ascii", "ignore") + ":"
                    if key in fields:
                        fields[key] += int(line.split()[1])
            if fields["Pss:"]:
                return dict(
                    pss=fields["Pss:"],
                    rss=fields["Rss:"],
                    private=fields["Private_Dirty:"] + fields["Private_Clean:"],
                )
        except OSError:
            continue
    return dict(pss=None, rss=None, private=None)


def digest(pixels, second=False):
    if len(pixels) != STRIDE * 480:
        raise RuntimeError("Expected 640x480 RGB")
    if not second:
        return hashlib.sha256(pixels).hexdigest()
    # Skip the available-memory label only (x=90..291, y=128..151 inclusive).
    mv = memoryview(pixels)
    h = hashlib.sha256()
    start = 0
    for y in range(128, 152):
        h.update(mv[start : y * STRIDE + 90 * 3])
        start = y * STRIDE + 292 * 3
    h.update(mv[start:])
    return h.hexdigest()


def fixture(runtime):
    """Keep the real adapter load and serialization, intercept all device requests."""
    driver = runtime._driver
    counts = {"queries": 0, "drivers": 0, "stamps": 0}

    def network(section):
        if section != "network":
            raise AssertionError("Unexpected query")
        counts["queries"] += 1
        return {
            "wlan0": "192.0.2.2",
            "gateway": "192.0.2.1",
            "signal": "-60 dBm",
            "eth0": "—",
            "usb0": "—",
            "usb1": "—",
        }

    def load(name, screen):
        if name != "settings":
            raise AssertionError("Unexpected application")
        adapter = driver(name, screen)
        counts["drivers"] += 1
        adapter._query = network
        return adapter

    runtime._driver = load
    original = runtime.Application._request

    def request(page, key, value):
        if (key, value) != ("settings", "network"):
            raise AssertionError("Unexpected device request")
        return original(page, key, value)

    runtime.Application._request = request
    stamp = runtime._stamp

    def counted(*args):
        counts["stamps"] += 1
        return stamp(*args)

    runtime._stamp = counted
    return counts


def measure(runtime, counts, memory, sample):
    values, images = {}, {}
    counts.update(queries=0, drivers=0, stamps=0)
    now = time.perf_counter_ns
    start = now()
    with runtime.Application("settings") as page:
        created = now()
        pixels = page.frame()
        drawn = now()
        values["open_ms"] = (drawn - start) / 1e6
        values["init_ms"] = (created - start) / 1e6
        values["first_frame_ms"] = (drawn - created) / 1e6
        values["first_frame_callbacks"] = page.labels
        values["first_frame_stamps"] = counts["stamps"]
        values["first_frame_driver_loads"] = counts["drivers"]
        if sample:
            memory[sample + "_home"] = memory_kib()
        images["home"] = digest(pixels)
        del pixels

        start = now()
        pixels = page.frame()
        values["warm_frame_ms"] = (now() - start) / 1e6
        if digest(pixels) != images["home"]:
            raise RuntimeError("Warm redraw differs from first frame")
        del pixels

        page.poll()
        cpu = time.process_time_ns()
        for _ in range(POLLS):
            page.poll()
        values["cpu_us_per_idle_poll"] = (time.process_time_ns() - cpu) / (1000 * POLLS)
        if page.dirty or page.result:
            raise RuntimeError("Static home must remain clean")

        # Match the host loop. Include event, poll and rendering in each latency.
        for key, event in (
            ("second", (3, 450, 220, -148, 5)),
            ("return", (3, 120, 220, 148, 5)),
            ("network", (1, 166, 122)),
        ):
            start = now()
            page.event(*event)
            page.poll()
            if not page.dirty or page.result:
                raise RuntimeError("Navigation failed at " + key)
            pixels = page.frame()
            values[key + "_ms"] = (now() - start) / 1e6
            images[key] = digest(pixels, second=(key == "second"))
            del pixels
        values["mock_network_queries"] = counts["queries"]
        if sample:
            memory[sample + "_network"] = memory_kib()
        if page.errors or not counts["queries"]:
            raise RuntimeError("Raster or fixture failure")
        if images["return"] != images["home"] or len(set(images.values())) != 3:
            raise RuntimeError("Unexpected navigation result")
    return values, images


def child(root):
    sys.path.insert(0, str(root / "sdk"))
    import pinea_runtime as runtime

    if runtime.ROOT.resolve() != root:
        raise RuntimeError("SDK resolved outside staged bundle")
    counts = fixture(runtime)
    memory_kib()
    gc.collect()
    memory = {"before": memory_kib()}
    cold, reference = measure(runtime, counts, memory, "cold")
    warm = []
    for i in range(REPEATS):
        row, images = measure(runtime, counts, memory, "last" if i == REPEATS - 1 else "")
        if images != reference:
            raise RuntimeError("Unexpected pixel change on repeat " + str(i + 1))
        warm.append(row)
    gc.collect()
    memory["after_close_gc"] = memory_kib()
    typical = {k: median(v[k] for v in warm) for k in cold}
    print(
        json.dumps(
            dict(
                cold={k: round(v, 4) for k, v in cold.items()},
                median={k: round(v, 4) for k, v in typical.items()},
                process_KiB=memory,
                hashes=reference,
            )
        )
    )


def compare(roots):
    report = {"repeat_count": REPEATS, "idle_polls_per_run": POLLS}
    hashes = []
    for label, root in zip(("old", "new"), roots):
        for rel in (
            "sdk/pinea_runtime.py",
            "settings/libapp.so",
            "settings/settings_adapter.py",
            "settings/settings_wireless.py",
        ):
            if not (root / rel).is_file():
                raise FileNotFoundError(root / rel)
        child_cmd = [sys.executable, "-IB", str(Path(__file__).resolve()), "--child", str(root)]
        result = subprocess.check_output(child_cmd, timeout=90, stdin=subprocess.DEVNULL)
        item = json.loads(result.strip().splitlines()[-1])
        hashes.append(item.pop("hashes"))
        report[label] = item
    checks = {key: value == hashes[1][key] for key, value in hashes[0].items()}
    report["pixels_equal"] = checks
    print(json.dumps(report, indent=2))
    if not all(checks.values()):
        raise SystemExit("Settings pixel comparison failed")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: python3 -IB benchmark_menu.py old new")
    if sys.argv[1] == "--child":
        child(Path(sys.argv[2]).resolve(strict=True))
    else:
        compare([Path(arg).resolve(strict=True) for arg in sys.argv[1:]])
