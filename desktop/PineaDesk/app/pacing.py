"""Panel cadence, Linux resource readings and input pacing for the PineaCam."""

import math
import os
import time
from pathlib import Path

VO = Path("/proc/ax_proc/vo/display_status")
THERMAL = Path("/sys/class/thermal/thermal_zone0/temp")
FREQ = Path("/sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq")
BATTERY = Path("/sys/class/power_supply/cw2015-battery/uevent")
WLAN = Path("/sys/class/net/wlan0")
WIRELESS = Path("/proc/net/wireless")
MAP_STATUS = Path("/run/pinea-network/status")
WIFI_LIMITS = (-78, -67, -55)


def _sample(path):
    # sysfs/procfs sizes cannot be trusted. No scans, network calls or SDK.
    try:
        with path.open("rb") as f:
            return f.read(4096).strip()
    except OSError:
        return b""


def battery():
    """Capacity, presence and charging from one kernel power-supply snapshot."""
    fields = {}
    for line in _sample(BATTERY).splitlines():
        key, _, value = line.partition(b"=")
        fields[key] = value
    if fields.get(b"POWER_SUPPLY_PRESENT", b"1") != b"1":
        return None, False
    raw = fields.get(b"POWER_SUPPLY_CAPACITY", b"")
    if not raw.isdigit() or len(raw) > 3 or int(raw) > 100:
        return None, False
    return int(raw), fields.get(b"POWER_SUPPLY_STATUS") == b"Charging"


def wifi_level(previous=-2):
    """0 disconnected, 1..4 linked, -1 linked without RSSI, -2 unknown."""
    state = _sample(WLAN / "operstate")
    if state in (b"down", b"lowerlayerdown", b"dormant", b"notpresent"):
        return 0
    carrier = _sample(WLAN / "carrier")
    if carrier == b"0":
        return 0
    if carrier != b"1" and state != b"up":
        return -2
    for row in _sample(WIRELESS).splitlines():
        columns = row.split()
        if len(columns) < 4 or columns[0] != b"wlan0:":
            continue
        try:
            dbm = int(columns[3].rstrip(b"."))
        except ValueError:
            break
        if not -127 <= dbm < 0:
            break
        level = 1
        for limit in WIFI_LIMITS:
            # Keep a 2 dB margin on either side of each category boundary.
            if 1 <= previous <= 4:
                limit += -2 if previous > level else 2
            if dbm < limit:
                break
            level += 1
        return level
    return -1


def map_alert():
    """Use the monitor's last verified uplink. No sockets in the display loop."""
    fields = {}
    for line in _sample(MAP_STATUS).splitlines():
        key, _, value = line.partition(b"=")
        fields[key] = value
    updated = fields.get(b"updated", b"")
    if not updated.isdigit() or len(updated) > 11 or not 0 <= time.time() - int(updated) <= 90:
        return False
    return fields.get(b"iface") == b"wlan0" and fields.get(b"state") in (
        b"no_ip",
        b"no_route",
        b"gateway",
        b"dns",
        b"tcp",
        b"tls",
        b"timeout",
        b"service",
    )


POWER_SOCKET = "/run/pinea-power.sock"


def power_meter():
    """Optional PineaPower snapshot. Call only from a worker, never in frame rendering."""
    import socket

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            sock.connect(POWER_SOCKET)
            sock.sendall(b"READ\n")
            with sock.makefile("rb") as stream:
                reply = stream.readline(64)
            tag, n, active, _, _ = reply.split()
            if (
                reply.endswith(b"\n")
                and tag == b"P1"
                and active in (b"0", b"1")
                and n.isdigit()
                and 0 <= int(n) <= 100
            ):
                return int(n), active == b"1"
    except (OSError, ValueError):
        pass
    return battery()


class HomeMeters:
    """Lazy, rate-limited sampling on the home page only."""

    def __init__(self):
        self._worker = self._power = None
        self.next_wifi = self.next_power = 0.0
        self.value = (None, False, -2)

    def _refresh_power(self):
        self._power = power_meter()

    def poll(self, now):
        if now < self.next_wifi:
            return self.value
        percent, charging, old = self.value
        self.next_wifi = now + 2.0
        if now >= self.next_power:
            self.next_power = now + 10.0
            if os.path.exists(POWER_SOCKET):
                if self._worker is None or not self._worker.is_alive():
                    import threading

                    self._worker = threading.Thread(target=self._refresh_power, daemon=True)
                    self._worker.start()
            else:
                self._power = None
                percent, charging = battery()
        if self._power is not None:
            percent, charging = self._power
        # -3 is an associated AP whose MAP path failed, distinct from no carrier.
        signal = wifi_level(old)
        if (signal > 0 or signal == -1) and map_alert():
            signal = -3
        self.value = (percent, charging, signal)
        return self.value


def refresh_rate():
    try:
        for line in VO.read_text().splitlines():
            fields = line.split()
            if len(fields) > 5 and fields[0] in ("OFFLINE", "ONLINE") and "DSI" in fields[1]:
                hz = float(fields[5].split("(")[0])
                if 45 <= hz <= 90:
                    return hz
                # AX reports zero for roughly a second after Display opens.
                # Use measured panel timing totals until the rolling rate settles.
                if len(fields) >= 16:
                    hz = float(fields[-3]) * 1000 / abs(int(fields[-8]) * int(fields[-4]))
                    if 45 <= hz <= 90:
                        return hz
    except (OSError, ValueError, ZeroDivisionError):
        pass
    return None


def read_number(path, scale):
    try:
        return int(path.read_text()) / scale
    except (ValueError, OSError):
        return None


def temperature():
    return read_number(THERMAL, 1000)


def snapshot():
    mem = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith(("MemAvailable:", "MemTotal:")):
                k, v, *_ = line.split()
                mem[k] = int(v) // 1024
    except (ValueError, OSError):
        pass
    return dict(
        available=mem.get("MemAvailable:"),
        total=mem.get("MemTotal:"),
        celsius=temperature(),
        ghz=read_number(FREQ, 1e6),
        hz=refresh_rate(),
    )


def next_deadline(start, period, now):
    """Skip expired slots without letting a delayed wake shift the whole sequence."""
    return start + (int(max(0, now - start) / period) + 1) * period


def frame_due(previous, now, period):
    """Stay on the panel clock when touch events run at a different rate."""
    if previous <= 0 or now - previous >= period:
        return now + period
    return max(previous + period, now + period * 0.42)


def timeline(duration, period):
    # The endpoint is submitted by the caller. No 99% + 100% double submission.
    n = max(1, round(duration / period))
    start = time.monotonic()
    i = 1
    while i < n:
        yield i / n
        due = start + i * period
        now = time.monotonic()
        # If rendering already consumed much of the next slot, skip that slot.
        if now > due + period * 0.45:
            i = min(n - 1, max(i, round((now - start) / period)))
            due = start + i * period
        if due > now:
            time.sleep(due - now)
        i = max(i + 1, 1 + round((time.monotonic() - start) / period))


def finger(distance):
    """Inverse of the smoothstep used in both renderers, for one-to-one drags."""
    x = min(1.0, max(0.0, distance / 640))
    return 0.5 - math.sin(math.asin(1 - 2 * x) / 3)


def wait_input(touch, ms):
    start = time.monotonic()
    try:
        if touch.available(ms):
            return
    except (AttributeError, TypeError, OSError, RuntimeError):
        pass
    # Older drivers may return immediately. Keep a bounded polling fallback.
    if time.monotonic() - start < ms * 0.0005:
        time.sleep(min(0.025, ms / 1000))


def coalesce_listener(created):
    """Coalesce only the known SDK UART sleeper, never input or display tasks."""
    try:
        if not any(os.path.realpath(f) == "/dev/ttyS4" for f in Path("/proc/self/fd").iterdir()):
            return False
        # The pair is sampled immediately around the Maix import. If the SDK
        # changes thread layout or disables the listener, leave it untouched.
        if len(created) != 2:
            return False
        pair = {
            (Path("/proc/self/task") / tid / "wchan").read_text().strip(): tid for tid in created
        }
        if set(pair) != {"ep_poll", "hrtimer_nanosleep"}:
            return False
        tid = pair["hrtimer_nanosleep"]
        if tid == str(os.getpid()):
            return False
        worker = Path("/proc") / tid
        with (worker / "timerslack_ns").open("r+") as fd:
            if fd.read().strip() != "50000":
                return False
            if f"Tgid:\t{os.getpid()}" not in (worker / "status").read_text().splitlines():
                return False
            fd.seek(0)
            fd.write("4000000")
        return (worker / "timerslack_ns").read_text().strip() == "4000000"
    except (ValueError, OSError):
        return False


def release_heap():
    """Return unused glibc pages after an application exits, never during a drag."""
    try:
        import ctypes

        trim = ctypes.CDLL(None).malloc_trim
        trim.argtypes = [ctypes.c_size_t]
        trim.restype = ctypes.c_int
        return bool(trim(0))
    except (ImportError, AttributeError, OSError):
        return False


def lower_priority():
    # Only the private preloader may opt in. No priority boost or policy changes
    # for Maix listeners, the launcher, the kernel or any other applications.
    try:
        if not (
            int(
                next(
                    s.split()[1]
                    for s in Path("/proc/self/status").read_text().splitlines()
                    if s.startswith("CapEff:")
                ),
                16,
            )
            & (1 << 23)
        ):
            return None
        old = os.getpriority(os.PRIO_PROCESS, 0)
        new = min(19, old + 8)
        os.setpriority(os.PRIO_PROCESS, 0, new)
        return old, new
    except (OSError, AttributeError, ValueError, StopIteration):
        return None


def restore_priority(saved):
    if saved is None:
        return
    old, new = saved
    # Linux nice is per thread. New library workers inherit the caller's nice.
    # Operate only inside this worker and respect any library-specific policy.
    for task in Path("/proc/self/task").iterdir():
        try:
            tid = int(task.name)
            if os.getpriority(os.PRIO_PROCESS, tid) == new:
                os.setpriority(os.PRIO_PROCESS, tid, old)
        except ProcessLookupError:
            pass
