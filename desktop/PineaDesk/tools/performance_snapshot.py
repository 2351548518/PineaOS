"""Read-only PineaDesk report. Never launches an app, samples input, or stores pixels."""

import argparse
from pathlib import Path
import json, re, time, os
from statistics import median

STATE = Path("/run/pineadesk")
LAYER = Path("/proc/ax_proc/vo/layer_status")
PWM = Path("/sys/class/pwm/pwmchip0/pwm3")
TIMING = re.compile(
    r"^(minicpm_go|benchmark) warm (False|True) first feedback (\d+) interactive (\d+) return ms (\d+) .*error False$",
    re.M,
)


def parse(text):
    if text.startswith("FAIL") or "\nFAIL" in text or not re.search(r"^PASS \d+$", text, re.M):
        return {"complete": False}
    rows = {}
    for ident, warm, first, ready, back in TIMING.findall(text):
        key = ident + ("_warm" if warm == "True" else "_cold")
        rows.setdefault(key, []).append(list(map(int, [first, ready, back])))
    if not rows:
        return {"complete": False}
    result = {"complete": True, "apps": {}}
    for key, trials in rows.items():
        result["apps"][key] = dict(
            n=len(trials),
            **dict(zip(("feedback_ms", "interactive_ms", "return_ms"), map(median, zip(*trials)))),
        )
    cycle = re.findall(
        r"^park cycle minicpm_go pid (\d+) interactive (\d+) parked (True|False)$", text, re.M
    )
    if (
        len(cycle) == 2
        and cycle[0][0] == cycle[1][0]
        and [x[2] for x in cycle] == ["True", "False"]
    ):
        result["resume_same_process_ms"] = int(cycle[-1][1])
    for tag, key in (("@next", "next_page_ms"), ("@prev", "previous_page_ms")):
        match = re.search(r"^" + tag + r" (\[[\d, ]+\])$", text, re.M)
        if match:
            result[key] = json.loads(match[1])
    imu = re.search(r"^imu interactive (\d+) total frames (\d+) exit (\d+)$", text, re.M)
    if imu:
        result["imu_ms"] = {"interactive": int(imu[1]), "exit_approx": int(imu[3])}
    result["rust"] = "rust True" in text.splitlines()
    for tag in ("legacy", "paced"):
        scenes = re.findall(r"^" + tag + r" @(?:next|prev) (\[[\d, ]+\])$", text, re.M)
        if not scenes:
            continue
        group = [json.loads(s) for s in scenes]
        intervals = [y - x for row in group for x, y in zip(row, row[1:])]
        if intervals:
            result[tag + "_pages"] = dict(
                samples=len(group),
                frame_count=[len(row) for row in group],
                interval_median_ms=median(intervals),
                interval_range_ms=[min(intervals), max(intervals)],
                end_median_ms=median(row[-1] for row in group if row),
            )
    vo = re.search(r"^received (\d+) discarded (\d+)$", text, re.M)
    if vo:
        result["layer0"] = dict(received=int(vo[1]), discarded=int(vo[2]))
    period = re.search(r"^calibrated ms ([\d.]+)$", text, re.M)
    if period:
        result["period_ms"] = float(period[1])
    return result


def status():
    values = (STATE / "state").read_text().split()
    if len(values) != 2 or values[1] != "home" or not values[0].isdigit():
        raise RuntimeError("Please take the sample from the idle desktop")
    p = Path("/proc") / values[0]
    if b"/maixapp/apps/pinea_desk/main.py" not in (p / "cmdline").read_bytes().split(b"\0"):
        raise RuntimeError("Foreground is not the installed desktop")
    return p


def memory(p):
    for row in (p / "smaps_rollup").read_text().splitlines():
        if row.startswith("Pss:"):
            return round(int(row.split()[1]) / 1024, 2)
    return None


def counters(p):
    ticks = {}
    for thread in (p / "task").iterdir():
        try:
            fields = (thread / "stat").read_text().rsplit(") ", 1)[1].split()
            key = (
                "main"
                if thread.name == p.name
                else ("display" if (thread / "comm").read_text().startswith("vo") else "other")
            )
            ticks[key] = ticks.get(key, 0) + int(fields[11]) + int(fields[12])
        except FileNotFoundError:
            continue
    return ticks


def switches(p):
    total = {}
    for thread in (p / "task").iterdir():
        try:
            ctl = Path("/proc", thread.name, "timerslack_ns")
            line = (thread / "status").read_text().split("voluntary_ctxt_switches:", 1)[1]
            role = "main" if thread.name == p.name else "other"
            if (thread / "comm").read_text().startswith("vo"):
                role = "display"
            if ctl.is_file() and ctl.read_text().strip() == "2000000":
                role = "uart_coalesced"
            total[role] = total.get(role, 0) + int(line.split()[0])
        except (OSError, IndexError, ValueError):
            continue
    return total


def screen():
    raw = LAYER.read_text().split(" layer0 info ", 1)[1].split(" layer30 info ", 1)[0]
    n = int(raw.split("ADJ-CNT", 1)[1].strip().splitlines()[0].split()[6])
    return n, int((PWM / "enable").read_text()) * int((PWM / "duty_cycle").read_text())


def sample(seconds):
    p = status()
    if not (STATE / "inflight").exists():
        raise RuntimeError("Not the default desktop")
    start, pwm = screen()
    t0 = time.monotonic()
    a = counters(p)
    sa = switches(p)
    time.sleep(seconds)
    b = counters(p)
    sb = switches(p)
    elapsed = time.monotonic() - t0
    end, pwm2 = screen()
    if p != status() or start > end or min(pwm, pwm2) <= 0:
        raise RuntimeError("Desktop changed during the sample")
    slots = {
        "elapsed_s": round(elapsed, 2),
        "frames_submitted": end - start,
        "desktop_pss_mib": memory(p),
        "voluntary_switches_per_s": {
            k: round((sb[k] - v) / elapsed, 1) for k, v in sa.items() if k in sb and sb[k] >= v
        },
        "core_percent": {
            k: round(100 * (b[k] - v) / os.sysconf('SC_CLK_TCK') / elapsed, 2)
            for k, v in a.items()
            if k in b and b[k] >= v
        },
    }
    # Compact kernels may not export task/<pid>/children. Match PPid first.
    for child in Path("/proc").glob("[0-9]*"):
        try:
            if (child / "stat").read_text().rsplit(") ", 1)[1].split()[1] != p.name:
                continue
            if b"@idle" in (child / "cmdline").read_bytes().split(b"\0"):
                slots["standby_pss_mib"] = memory(child)
        except (OSError, IndexError, UnicodeError):
            pass
    return slots


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--seconds", type=int, choices=range(3, 61), default=10)
    args = cli.parse_args()
    log = STATE / "trial.log"
    data = {
        "idle": sample(args.seconds),
        "last_trial": parse(log.read_text()) if log.is_file() else None,
    }
    print(json.dumps(data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
