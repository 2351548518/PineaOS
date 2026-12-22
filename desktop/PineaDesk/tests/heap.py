"""Isolated A53 allocator trial with launcher sprites. No hardware/app sessions."""

import ctypes as C, gc, json, resource, subprocess, sys, time
from pathlib import Path


class Heap(C.Structure):
    _fields_ = [
        (k, C.c_size_t)
        for k in "arena ordblks smblks hblks hblkhd usmblks fsmblks uordblks fordblks keepcost".split()
    ]


def trial(kib):
    root = Path("/maixapp/apps/pinea_desk")
    sys.path.insert(0, str(root))
    glib = C.CDLL(None)
    glib.mallinfo2.restype = Heap
    if kib:
        assert glib.mallopt(-3, kib * 1024) == 1
    import registry, desktop_ui, shell_core, native_blit, quick_panel, motion

    assert native_blit.available()
    ui = desktop_ui.Desktop()
    ui.sheets = root / "tiles"
    ui.theme = 2
    apps = registry.list_apps()
    for entry in apps:
        entry["managed"] = True
    assert len(apps) >= 24
    home = ui.draw(apps, 0)
    head = ui.banner[1].tobytes()
    hot = home.tobytes()
    cards = [shell_core.freeze(ui.transition(a)) for a in apps[:3]]
    pages = [shell_core.freeze(ui.draw(apps, i)) for i in (1, 2)]
    assert all(isinstance(a, shell_core.ColdImage) for a in pages + cards)

    def sample():
        stats = glib.mallinfo2()
        return [
            sum(
                int(l.split()[1])
                for l in Path("/proc/self/smaps").read_text().splitlines()
                if l.startswith("Pss:")
            ),
            stats.uordblks // 1024,
            stats.fordblks // 1024,
            stats.hblkhd // 1024,
        ]

    def burst(i):
        nextpage = pages[i % 2].restore()
        frame = native_blit.prepare_paging(
            hot, nextpage.tobytes(), 1, header=head, layers=motion.planes(home, nextpage)
        )
        for j in range(1, 12):
            raw = frame(j / 12)
        panel = quick_panel.render_rgb(ui, apps, apps[i % 4]["name"], {"temp": 40 + i})
        frame = native_blit.prepare_opening(hot, cards[i % 3].restore().tobytes(), (360, 230))
        for j in range(1, 8):
            raw = frame(j / 8)
        assert len(raw) == len(panel[0]) == len(hot)

    for i in range(4):
        burst(i)
    gc.collect()
    glib.malloc_trim(0)
    before = sample()
    faults = resource.getrusage(0).ru_minflt
    times = []
    for i in range(12):
        start = time.process_time()
        burst(i)
        times.append(round((time.process_time() - start) * 1000, 2))
    misses = resource.getrusage(0).ru_minflt - faults
    high = sample()
    glib.malloc_trim(0)
    print(
        json.dumps(
            dict(
                threshold=kib,
                begin=before,
                high=high,
                idle=sample(),
                faults=misses,
                med_ms=sorted(times)[6],
                total_ms=round(sum(times), 1),
            )
        ),
        flush=True,
    )


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux":
        raise SystemExit(2)
    if sys.argv[1:] == ["--sweep"]:
        for k in (0, 256, 768, 1024, 1408, 0):
            subprocess.run([sys.executable, "-IB", __file__, str(k)], check=True)
    else:
        trial(int(sys.argv[1]))
