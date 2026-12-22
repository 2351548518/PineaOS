"""Read-only post-install checks for the paired ARM64 desktop at rest.

Use python3 -IBu tests/system_post_install.py 15. Does not read app state, framebuffers,
request bodies, environments or private settings. Prints system counters only.
"""

from pathlib import Path
import json, os, re, sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
import system_health as health
import window_manager_live as pulse


def read_pid(name):
    return int(health.output("systemctl", "show", name, "-p", "MainPID", "--value"))


def memory(pid):
    txt = Path("/proc", str(pid), "smaps_rollup").read_text()
    return {
        key + "_kib": int(re.search("^" + key + r":\s+(\d+) kB", txt, re.M)[1])
        for key in ("Rss", "Pss")
    }


def sandbox(name, as_mb, nproc, files):
    import resource

    pid = read_pid(name)
    assert pid > 1
    base = Path("/proc", str(pid))
    attrs = dict(
        line.split(":", 1) for line in (base / "status").read_text().splitlines() if ":" in line
    )
    ids = set(map(int, attrs["Uid"].split()))
    assert len(ids) == 1 and 0 not in ids and int(attrs["Seccomp"]) == 2
    assert (
        int(attrs["NoNewPrivs"]) == 1 and int(attrs["CapEff"], 16) == int(attrs["CapBnd"], 16) == 0
    )
    assert not (base / "root/dev/fb0").exists() and (base / "root/dev/null").is_char_device()
    namespace = (base / "ns/mnt").readlink()
    assert namespace != Path("/proc/1/ns/mnt").readlink()
    mounts = {
        f[4]: f[5].split(",") for f in map(str.split, (base / "mountinfo").read_text().splitlines())
    }
    assert "ro" in mounts["/"]
    req = {"AS": as_mb * 2**20, "NPROC": nproc, "NOFILE": files, "CORE": 0}
    if name == "pineacam-board-status":
        req["FSIZE"] = 0
    else:
        assert "rw" in mounts["/var/lib/minicpm-go"]
    for kind, num in req.items():
        assert resource.prlimit(pid, getattr(resource, "RLIMIT_" + kind)) == (num, num), (
            name,
            kind,
        )
    assert read_pid(name) == pid
    return ids.pop(), namespace, dict(pid=pid, rlimits=req, **memory(pid))


def run(seconds):
    assert __debug__ and sys.platform == "linux" and os.geteuid() == 0 and 5 <= seconds <= 120

    def sample():
        fd = os.open("/run/pineadesk", os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_DIRECTORY)
        try:
            return pulse.check(fd, False)
        finally:
            os.close(fd)

    start = sample()
    health.check(seconds)
    a, m, go = sandbox("minicpm-go", 160, 10, 128)
    b, n, status = sandbox("pineacam-board-status", 96, 1, 32)
    assert a != b and m != n
    end = sample()
    assert end["pid"] == start["pid"] and end["seq"] > start["seq"]
    assert end["rejected"] == start["rejected"]
    print(
        json.dumps(
            dict(
                window=end,
                renderer=memory(end["pid"]),
                go=go,
                status=status,
                isolated_uids=True,
                private_mounts=True,
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    if len(sys.argv) != 2 or not __debug__:
        raise SystemExit("Use 5..120 seconds with assertions")
    run(int(sys.argv[1]))
