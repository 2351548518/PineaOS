"""Display service counters. Never read image content or create DRM devices."""

from pathlib import Path
import time, sys, struct, os, re

D = Path('/run/pineadesk')
VO = Path('/proc/ax_proc/vo')


def counters(pid):
    try:
        data = struct.unpack('=7Q', (D / 'graphics24').read_bytes())
    except (OSError, struct.error):
        return (0,) * 5
    return data[2:] if data[:2] == (24, pid) else (0,) * 5


def observe(sec):
    state = (D / 'state').read_text()
    assert state.split()[1:] == ["home"] and not (D / 'buddy-pause').exists()
    pid = int(state.split()[0])
    p = Path('/proc', str(pid))

    def sample():
        assert (D / 'state').read_text() == state
        vo = next(
            x for x in (p / 'task').iterdir() if (x / 'comm').read_text().strip() == 'vo0-thread'
        )
        scheduler = list(map(int, (vo / 'schedstat').read_text().split()))
        assert scheduler[0] > 0
        ticks = (p / 'stat').read_text().rsplit(")", 1)[1].split()
        video = (VO / 'layer_status').read_text().split('layer0 info')[1].split('layer30 info')[0]
        panel = (VO / 'display_status').read_text()
        assert 'V0+G' in panel and 'AR24' in panel
        irq = int(re.search(r'OFFLINE\s+DSI-\S+\s+V0\+G\s+(\d+)', panel)[1])
        refresh = int(video.split('LQTotal')[1].strip().splitlines()[0].split()[-1])
        primary = int(video.split('ADJ-CNT')[1].strip().splitlines()[0].split()[6])
        return (
            time.monotonic(),
            (int(ticks[11]) + int(ticks[12])) / os.sysconf('SC_CLK_TCK'),
            scheduler[0] * 1e-9,
            scheduler[2],
            irq,
            refresh,
            primary,
            *counters(pid)[:4],
        )

    a = sample()
    for _ in range(sec):
        time.sleep(1)
        assert (D / 'state').read_text() == state
    b = sample()
    dt = b[0] - a[0]
    diff = [(y - x) / dt for x, y in zip(a[1:], b[1:])]
    print(
        "owner",
        pid,
        "seconds",
        round(dt, 2),
        "desktop/VO single core %",
        *(round(x * 100, 3) for x in diff[:2]),
        "per_sec VO_schedules IRQ layer primary atomic pacing plane errors",
        *(round(x, 2) for x in diff[2:]),
        flush=True,
    )
    print(
        "sysfs pan",
        Path("/sys/class/graphics/fb0/pan").read_text().strip(),
        "counters",
        counters(pid),
    )


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2 or not 3 <= int(sys.argv[1]) <= 180:
        raise SystemExit("pass seconds 3..180")
    observe(int(sys.argv[1]))
