"""On-board synthetic window lifetime + read-only network regression, no input injection."""

from pathlib import Path
import gc
import os
import sys

root = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(root / "sdk"))
import pinea_runtime as rt

assert __debug__ and root == rt.ROOT and rt.native_host()


def sample():
    gc.collect()
    mem = {}
    for row in Path("/proc/self/smaps_rollup").read_text().splitlines():
        if row.startswith(("Private_Clean:", "Private_Dirty:")):
            mem[row.split(":")[0]] = int(row.split()[1])
    return len(os.listdir("/proc/self/fd")), mem["Private_Clean"] + mem["Private_Dirty"]


def cycle():
    with rt.Application("settings") as page:
        page._hardware = True
        assert page.window
        page.frame()
        page.event(1, 166, 122)
        page.poll()
        page.frame()
        assert page.adapter is None and page.errors == 0 and not page.native_stats[3]
        page.event(5, data=b"focus\n0")
        page.event(5, data=b"focus\n1")
        # Exiting directly from the Network page must also drop its socket.
    page.close()
    assert page.handle is None and page.window is None


for _ in range(10):
    cycle()
baseline = sample()
print("after warmup fd/private KiB", *baseline)
for batch in range(6):
    for _ in range(20):
        cycle()
    current = sample()
    print("additional windows", 20 * (batch + 1), "fd/private KiB", *current)
    assert current[0] == baseline[0]
assert "maix" not in sys.modules
assert "PIL.ImageFont" not in sys.modules
print("PASS window lifetime")
