"""Read-only health and local service probes. No user records, media, settings or keys."""

import time, os, json, subprocess, re, sys, http.client, struct, shutil
from contextlib import closing
from pathlib import Path


def output(*cmd):
    return subprocess.check_output(cmd, text=True, timeout=10).strip()


def request(port, method, path, expected):
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=3)) as conn:
        conn.request(method, path, b"{}" if method == "POST" else None)
        resp = conn.getresponse()
        assert resp.status == expected, (path, resp.status)
        return resp.read(4097) if port == 18765 else None


def snapshot():
    ticks = list(map(int, Path("/proc/stat").read_text().splitlines()[0].split()[1:9]))
    irq = sum(
        sum(map(int, line.split()[1:3]))
        for line in Path("/proc/interrupts").read_text().splitlines()
        if "npu_err" in line
    )
    return sum(ticks), ticks[3], ticks[4], irq


def limits():
    # Report the actual cgroup files, not merely the requested unit values.
    group = output("systemctl", "show", "minicpm-go", "-p", "ControlGroup", "--value")
    assert group == "/system.slice/minicpm-go.service"
    root = Path("/sys/fs/cgroup")
    result = {"controllers": (root / "cgroup.controllers").read_text().split()}
    for setting, name in (("MemoryMax", "memory.max"), ("TasksMax", "pids.max")):
        requested = output("systemctl", "show", "minicpm-go", "-p", setting, "--value")
        path = root / group[1:] / name
        result[name] = {
            "requested": requested,
            "effective": path.read_text().strip() if path.is_file() else "unavailable",
        }
    return result


def check(seconds):
    services = ("pineadesk", "minicpm-go", "pineacam-board-status", "systemd-resolved", "ssh")
    ids = {}

    def services_ok():
        for name in services:
            result = output(
                "systemctl", "show", name, "-p", "MainPID", "-p", "NRestarts", "-p", "ActiveState"
            )
            st = dict(line.split("=", 1) for line in result.splitlines())
            assert st["ActiveState"] == "active" and int(st["MainPID"]) > 1, name
            assert ids.setdefault(name, st) == st, name

    services_ok()
    state = Path("/run/pineadesk/state")
    label = state.read_text()
    assert label.split()[1:] == ["home"] and not state.with_name("buddy-pause").exists()
    pid = int(label.split()[0])
    assert Path("/proc", str(pid), "exe").samefile("/usr/local/libexec/pineadesk/frontend21")
    for name in ("systemd-resolve", "minicpm-go"):
        subprocess.run(["runuser", "-u", name, "--", "test", "-r", "/etc/hosts"], check=True)
    assert "127.0.0.1" in output("resolvectl", "query", "-4", "localhost")
    for _ in range(3):
        request(18766, "GET", "/", 200)
        request(18766, "POST", "/v1/home", 403)
        board = json.loads(request(18765, "POST", "/board-status", 200))
        assert abs(board["uptime_seconds"] - float(Path("/proc/uptime").read_text().split()[0])) < 3
        assert abs(board["root_free_gib"] - shutil.disk_usage("/").free / (2**30)) < 0.1
    failed = output("systemctl", "--failed", "--no-legend", "--no-pager")
    assert not failed, "failed units"
    first = snapshot()
    blocked = {}
    for _ in range(seconds):
        time.sleep(1)
        assert state.read_text() == label
        lines = output("ps", "-eLo", "state=,comm=").splitlines()
        for name in ("npu_task_launch", "npu_utilization"):
            blocked[name] = blocked.get(name, 0) + sum(row.split() == ["D", name] for row in lines)
    end = snapshot()
    elapsed = end[0] - first[0]
    irq = end[3] - first[3]
    assert elapsed > 0 and not irq
    services_ok()
    graphics = struct.unpack("=7Q", state.with_name("graphics24").read_bytes())
    assert graphics[:2] == (24, pid) and graphics[-2:] == (0, 0)
    assert Path("/sys/class/graphics/fb0/pan").read_text().strip() == "0,0"
    display = Path("/proc/ax_proc/vo/display_status").read_text()
    assert all(i in display for i in ("V0+G", "480x640  NV12", "480x640  AR24"))
    dmesg = output("dmesg")
    problems = re.findall(
        r"Out of memory|oom[-_]kill|Killed process |kernel panic|stack trace:|segfault|BUG:|unable to handle kernel|allocation failure|I/O error",
        dmesg,
        re.I,
    )
    assert not problems, "check kernel history"
    print(
        json.dumps(
            dict(
                seconds=seconds,
                services=sorted(ids),
                failed_units=0,
                limits=limits(),
                restarts={n: int(st["NRestarts"]) for n, st in ids.items()},
                cpu_idle_pct=round(100 * (end[1] - first[1]) / elapsed, 1),
                cpu_iowait_pct=round(100 * (end[2] - first[2]) / elapsed, 1),
                load_1m=os.getloadavg()[0],
                mean_waiting={k: round(v / seconds, 2) for k, v in blocked.items()},
                npu_error_delta=irq,
                thermal_C=round(
                    int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1
                ),
                memory_available_mib=board["memory_available_mib"],
                root_free_gib=board["root_free_gib"],
                graphics_flips=graphics[4],
                graphics_errors=graphics[5],
                renderer=pid,
                service_checks=9,
                kernel_fault_matches=len(problems),
            ),
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    if not __debug__ or len(sys.argv) != 2 or not 5 <= int(sys.argv[1]) <= 120 or os.getuid() != 0:
        raise SystemExit("use on the idle paired board with 5..120 seconds")
    check(int(sys.argv[1]))
