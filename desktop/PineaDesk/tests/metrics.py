"""Read fixed renderer counters only. Neither frames nor file contents from apps."""

import collections, json, os, re, sys, time
from pathlib import Path

D = Path("/run/pineadesk")


def tally(lines):
    sums = collections.Counter()
    kind = None
    for line in lines:
        if re.match(r"^[0-9a-f]+-[0-9a-f]+ ", line):
            parts = line.split(maxsplit=5)
            name = parts[5].strip() if len(parts) > 5 else ""
            kind = (
                "heap"
                if name == "[heap]"
                else "anonymous"
                if not name
                else "font"
                if name.lower().endswith((".ttf", ".ttc", ".otf"))
                else "code"
                if ".so" in name or name.endswith("/frontend21")
                else "other"
            )
            sums["vmas"] += 1
        elif kind and line.startswith("Pss:"):
            n = int(line.split()[1])
            sums[kind] += n
            sums["pss"] += n
        elif line.startswith("Private_Dirty:"):
            sums["dirty"] += int(line.split()[1])
    return dict(sums)


def read():
    state = (D / "state").read_text().split()
    assert state[1:] == ["home"] and not (D / "buddy-pause").exists()
    p = Path("/proc", state[0])
    assert (p / "exe").resolve() == Path("/usr/local/libexec/pineadesk/frontend21")
    ticks = (p / "stat").read_text().rsplit(")", 1)[1].split()
    with (p / "smaps").open(errors="replace") as f:
        r = tally(f)
    r.update(
        pid=int(state[0]),
        birth=int(ticks[19]),
        minor=int(ticks[7]),
        major=int(ticks[9]),
        fds=len(list((p / "fd").iterdir())),
        threads=len(list((p / "task").iterdir())),
        available=int(Path("/proc/meminfo").read_text().split("MemAvailable:")[1].split()[0]),
    )
    assert (D / "state").read_text().split() == state
    return r


if __name__ == "__main__":
    if not __debug__ or sys.platform != "linux" or len(sys.argv) != 2 or not sys.argv[1].isalnum():
        raise SystemExit(2)
    print(json.dumps(dict(stage=sys.argv[1], **read()), sort_keys=True))
