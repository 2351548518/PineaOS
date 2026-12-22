"""Bounded Linux service health summary. No application requests or task data."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time


UNIT = "minicpm-go.service"


def kib(path, key):
    with path.open("r", encoding="ascii", errors="replace") as fp:
        for line in fp:
            if line.startswith(key + ":"):
                return int(line.split()[1])
    raise ValueError(key)


def started(proc):
    # Field 22 follows the parenthesized process name, which may contain spaces.
    return int((proc / "stat").read_bytes().rsplit(b")", 1)[1].split()[19])


def observe(report, key, value):
    row = report.setdefault(key, dict(first=value, last=value, min=value, max=value, n=0))
    row.update(last=value, min=min(row["min"], value), max=max(row["max"], value), n=row["n"] + 1)


def sample(report, previous):
    report["samples"] += 1
    failed = False
    try:
        observe(report, "MemAvailableKiB", kib(Path("/proc/meminfo"), "MemAvailable"))
    except (OSError, ValueError, IndexError):
        failed = True
    try:
        result = subprocess.run(
            [
                "/usr/bin/systemctl",
                "show",
                "--no-pager",
                "--property=MainPID,ActiveState,NRestarts",
                UNIT,
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"LC_ALL": "C"},
            text=True,
            check=True,
            timeout=5,
        )
        data = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        pid, state, restarts = int(data["MainPID"]), data["ActiveState"], int(data["NRestarts"])
        observe(report, "MainPID", pid)
        observe(report, "NRestarts", restarts)
        summary = report.setdefault("ActiveState", {"first": state, "counts": {}})
        summary["last"] = state
        counts = summary["counts"]
        counts[state] = counts.get(state, 0) + 1
        if state != "active" or pid <= 0:
            report["inactive_samples"] += 1
            failed = True
        else:
            proc = Path("/proc") / str(pid)
            identity = pid, started(proc)
            rss = kib(proc / "status", "VmRSS")
            with os.scandir(proc / "fd") as entries:
                fds = sum(1 for _ in entries)
            if started(proc) != identity[1]:
                raise ValueError("process changed")
            if previous and identity != previous:
                report["process_changes"] += 1
            previous = identity
            observe(report, "VmRSSKiB", rss)
            observe(report, "FD", fds)
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError):
        report["probe_errors"] += 1
        failed = True
    report["failures"] += int(failed)
    return previous


def publish(path, report):
    data = json.dumps(report, separators=(",", ":"))
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".go-health-")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as fp:
            fp.write(data + "\n")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)
    return data


def watch(duration, interval, output):
    start = time.monotonic()
    report = dict(
        service=UNIT,
        duration_s=duration,
        interval_s=interval,
        start_unix=int(time.time()),
        samples=0,
        failures=0,
        probe_errors=0,
        inactive_samples=0,
        process_changes=0,
    )
    previous = None
    while True:
        previous = sample(report, previous)
        elapsed = time.monotonic() - start
        report.update(elapsed_s=round(elapsed, 3), complete=elapsed >= duration)
        data = publish(output, report)
        if report["complete"]:
            return data
        due = min(duration, (int(elapsed // interval) + 1) * interval)
        time.sleep(max(0, start + due - time.monotonic()))


def tick(output, duration, interval):
    """One sample per process so no Python heap stays resident between probes."""
    now = time.monotonic()
    previous = None
    if output.exists():
        if (
            output.is_symlink()
            or output.stat().st_uid != os.getuid()
            or output.stat().st_size > 8192
        ):
            raise ValueError("unexpected report")
        report = json.loads(output.read_bytes())
        if report.get("complete") or report["service"] != UNIT:
            raise ValueError("report already complete or invalid")
        if report.get("identity"):
            previous = tuple(report["identity"])
    else:
        report = dict(
            service=UNIT,
            duration_s=duration,
            interval_s=interval,
            start_unix=int(time.time()),
            start_mono=now,
            samples=0,
            failures=0,
            probe_errors=0,
            inactive_samples=0,
            process_changes=0,
        )
    report["identity"] = sample(report, previous)
    elapsed = time.monotonic() - report["start_mono"]
    report.update(elapsed_s=round(elapsed, 3), complete=elapsed >= duration)
    publish(output, report)
    if report["complete"]:
        return 0
    due = min(duration, (int(elapsed // interval) + 1) * interval)
    return max(0.05, round(due - elapsed, 3))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--duration", type=int, default=86400, help="seconds")
    cli.add_argument("--interval", type=int, default=60, help="seconds")
    cli.add_argument("--output", type=Path, default=Path("/run/minicpm-go-health.json"))
    cli.add_argument(
        "--tick", action="store_true", help="sample once and print seconds until next check"
    )
    args = cli.parse_args()
    if min(args.duration, args.interval) < 1:
        cli.error("duration and interval must be positive seconds")
    if args.output.parent not in (Path("/run"), Path("/tmp")) or args.output.suffix != ".json":
        cli.error("choose a .json file directly in /run or /tmp")
    if args.tick:
        print(tick(args.output, args.duration, args.interval))
    else:
        print(watch(args.duration, args.interval, args.output))
