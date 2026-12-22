"""Scoped foreground transactions. Never parse assistant output or replay after a crash."""

import json
import os
import re
import time
from pathlib import Path

RESULT = Path("/run/pineadesk/command-status")
APPS = {"camera", "settings", "photos", "benchmark"}


def validate(steps):
    if not isinstance(steps, list) or not 2 <= len(steps) <= 8:
        raise ValueError("step count")
    seen = set()
    prev = None
    for i, s in enumerate(steps):
        if not isinstance(s, str) or s == prev:
            raise ValueError("step")
        if s == "snap":
            if "snap" in seen or prev != "camera":
                raise ValueError("shutter")
        elif s == "photos":
            if "snap" not in seen or s in seen or steps[i + 1 : i + 2] != ["view"]:
                raise ValueError("gallery")
        elif s == "view":
            if prev != "photos":
                raise ValueError("viewer")
        elif s == "read":
            if prev not in ("camera", "home", "settings"):
                raise ValueError("observation")
        elif s == "mode":
            if prev != "benchmark":
                raise ValueError("benchmark selector")
        elif s == "pet":
            if prev != "home":
                raise ValueError("pet")
        elif re.fullmatch(r"brightness:(?:[1-9][0-9]|100)", s):
            if prev != "settings":
                raise ValueError("display")
        elif s not in ("home", "camera", "settings", "benchmark"):
            raise ValueError("unknown action")
        seen.add(s)
        prev = s
    return tuple(steps)


class Flow:
    def __init__(self, steps, tag):
        if not re.fullmatch("[0-9a-f]{16}", tag):
            raise ValueError("task tag")
        self.tag = tag
        # Keep parsing and cursor ownership together in the native library.
        # The desktop process refuses a mismatched or missing ABI.
        from sdk_native import Runner

        if not isinstance(steps, list) or any(type(s) != str or "," in s for s in steps):
            raise ValueError("bad task")
        self.start = time.monotonic()
        self.core = Runner(steps, int(self.start * 1000))
        self.steps = tuple(steps)
        self.apps = APPS.intersection(self.steps)
        self.pos = 0
        self.status = "active"
        self.receipt = None
        self.armed = False
        self.due = self.start
        self.display = False
        self.camera_ready = 0
        self.trace = []
        self.facts = []

    def report(self):
        # Only the last, local status is retained in tmpfs. Never store a frame,
        # filename, transcript or an executable request.
        tmp = RESULT.with_suffix(".new")
        try:
            data = dict(
                start=self.start,
                tag=self.tag,
                engine="rust",
                status=self.status,
                total=len(self.steps),
                done=self.trace,
                facts=self.facts,
                pid=os.getpid(),
            )
            tmp.write_text(json.dumps(data), "ascii")
            tmp.chmod(0o600)
            tmp.replace(RESULT)
        except OSError:
            pass

    def cancel(self, reason):
        if self.status == "active":
            self.core.cancel()
            self.status = "stop:" + reason
            self.report()

    def alive(self):
        if self.status == "active" and self.core.status(int(time.monotonic() * 1000)) < 0:
            self.cancel("timeout")
        return self.status == "active"

    def current(self, offset=0):
        i = self.core.current(offset)
        return self.steps[i] if i >= 0 else ""

    def begin(self):
        if self.core.begin(int(time.monotonic() * 1000)) != self.pos:
            self.cancel("repeated")
            raise RuntimeError("write step already claimed")

    def ack(self, action):
        if self.current() != action or not self.alive():
            self.cancel("order")
            raise RuntimeError("step order")
        position = self.core.ack(action, int(time.monotonic() * 1000))
        if position != self.pos + 1:
            self.cancel("order")
            raise RuntimeError("step confirmation")
        self.pos = position
        self.trace.append([action, round((time.monotonic() - self.start) * 1000)])
        if self.pos == len(self.steps):
            self.status = "done"
        self.report()

    def camera(self, op):
        if not self.alive() or self.current() not in ("camera", "snap"):
            return b'N'
        shutter = self.current() == "snap" or self.current(1) == "snap"
        if op == b'Q':
            if self.armed:
                self.cancel("repeated")
                return b'N'
            if not self.camera_ready:
                self.camera_ready = time.monotonic()
                return b'S' if shutter else b'P'
            # The second request is made only after the fresh preview is on screen.
            if shutter:
                self.ack("camera")
                self.begin()
            self.armed = True
            return b'S' if shutter else b'P'
        if not self.armed or op[:1] != b'F':
            return b'N'
        self.armed = False
        try:
            data = json.loads(op[1:])
            if shutter:
                if (
                    not isinstance(data, dict)
                    or set(data) != {"path", "stamp"}
                    or not isinstance(data["path"], str)
                    or not re.fullmatch(
                        r"[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9]{6}_[0-9]{6}\.jpg", data["path"]
                    )
                    or not isinstance(data["stamp"], list)
                    or len(data["stamp"]) != 5
                    or not all(type(v) is int and v >= 0 for v in data["stamp"])
                ):
                    raise ValueError("invalid receipt")
                self.receipt = data
            elif data is not None:
                raise ValueError("unexpected file")
        except (ValueError, TypeError):
            self.cancel("receipt")
            return b'N'
        self.ack("snap" if shutter else "camera")
        if self.current() == "read":
            self.facts.append("相机预览已出帧")
            self.ack("read")
        # Explicitly leave the camera open on a final camera action.
        return b'K' if self.alive() else b'N'

    def enter(self, page):
        name = page.name
        if not self.alive() or self.current() != name:
            raise RuntimeError("unexpected page")
        self.display = False
        if name == "photos":
            from sdk_sequence import open_photo

            return open_photo(page, self.receipt)
        if name == "benchmark":
            # This private selector must never have access to BenchmarkAdapter.
            if type(page.adapter) is not object:
                raise RuntimeError("unsafe benchmark adapter")
            page._benchmark_labels = set()
            self.mode_pending = False
            first = page.frame()
            self._selector(page, False)
            return first
        if name != "settings":
            raise RuntimeError("invalid system page")
        return page.frame()

    def shown(self, name):
        self.ack(name)
        if name == "photos":
            self.ack("view")
        self.due = time.monotonic() + (1.2 if name == "photos" else 0.34)

    @staticmethod
    def _selector(page, switched):
        # Sample only the labels drawn for this frame. A stale page, a user
        # touch, the warning screen or an incomplete render cannot acknowledge.
        title, number = ("显示提交", b"2 / 5") if switched else ("图像处理", b"1 / 5")
        other = b"1 / 5" if switched else b"2 / 5"
        if (
            page.name != "benchmark"
            or type(page.adapter) is not object
            or page.errors
            or page.result
            or page.press
            or page.dirty
            or other in page._benchmark_labels
            or not {title.encode(), number, "切换模式".encode()} <= page._benchmark_labels
        ):
            raise RuntimeError("unverified benchmark selector")

    def tick(self, page, down):
        if down:
            self.cancel("touch")
        if not self.alive() or time.monotonic() < self.due:
            return
        if page.name == "benchmark" and self.current() == "mode":
            if not self.mode_pending:
                self._selector(page, False)
                self.begin()
                self.mode_pending = True
                # The second top tab is bound to Display. Neither load control
                # is in this row. Only issue one press/release for this step.
                page.touch(198, 125, True)
                page.touch(198, 125, False)
                if not page.dirty or page.result:
                    raise RuntimeError("benchmark tab unchanged")
                self.due = time.monotonic() + 0.10
            else:
                # visit() has rendered and presented the changed frame between ticks.
                self._selector(page, True)
                self.facts.append("跑分 CV 1/5 → 显示 2/5")
                self.ack("mode")
                self.due = time.monotonic() + 0.55
        elif page.name == "settings" and self.current() == "read":
            import sdk_controls

            pct = sdk_controls.enter_display(page)
            self.facts.append("屏幕亮度 %d%%" % pct)
            page.dirty = True
            self.ack("read")
            self.due = time.monotonic() + 0.65
        elif page.name == "settings" and self.current().startswith("brightness:"):
            import sdk_controls

            if not self.display:
                sdk_controls.enter_display(page)
                self.display = True
                self.due = time.monotonic() + 0.33
            else:
                step = self.current()
                self.begin()
                try:
                    sdk_controls.set_brightness(page, int(step.split(":")[1]))
                except (OSError, RuntimeError, ValueError):
                    self.cancel("backlight")
                    page.result = "home"
                    return
                self.ack(step)
                self.due = time.monotonic() + 0.6
            page.dirty = True
        else:
            page.result = "home"

    def advance(self, host):
        """Called at desktop loop boundaries only, after previous owners left."""
        if not self.alive():
            return False
        if (
            host.ending
            or host.current
            or host.queued
            or host.ui.settings
            or host.confirm
            or host.error
            or host.touch.read()[2]
            or (host.controls and host.controls.busy)
        ):
            self.cancel("busy")
            return False
        host.wait_lift = False
        key = self.current()
        before = self.pos
        if key in self.apps:
            import session

            verify = session.verified if key == "benchmark" else session.verified_port
            if key not in host.index or not session.sdk_ready(key) or not verify(key):
                self.cancel("unavailable")
                return False
            self.report()
            self.armed = False
            self.camera_ready = 0
            host.choose(key)
            if self.pos == before or host.queued or host.ending or host.error or host.ui.settings:
                self.cancel("exit")
        elif key == "home":
            self.ack(key)
            self.due = time.monotonic() + 0.30
            if self.current() == "read":
                import sdk_controls

                self.facts.append(
                    "桌面宠物可互动" if sdk_controls.pet_ready(host) else "桌面已显示"
                )
                self.ack("read")
        elif key == "pet":
            import sdk_controls

            if time.monotonic() < self.due:
                host.wait_desktop(28)
                return True
            if not sdk_controls.pet_ready(host) and time.monotonic() < self.due + 1:
                host.wait_desktop(24)
                return True
            self.begin()
            sdk_controls.pat_pet(host)
            self.ack(key)
        else:
            self.cancel("state")
        return self.alive()
