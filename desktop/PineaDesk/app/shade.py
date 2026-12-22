"""Quick settings is an input/scanout layer, never an app or an app exit."""

import time
import quick_panel
from pacing import frame_due


class Speaker:
    """Shared ALSA softvol control. Never open a physical PCM or a microphone."""

    def __init__(self):
        self.ctl = None
        self.lib = None
        self.retry = 0.0

    def close(self):
        if self.ctl:
            self.lib.snd_ctl_close(self.ctl)
            self.ctl = None

    def _open(self):
        import ctypes as C
        from pathlib import Path

        if Path("/proc/asound/card0/id").read_text().strip() != "Audio":
            raise OSError
        lib = self.lib = C.CDLL("libasound.so.2")
        P, I, L, Z, S = C.c_void_p, C.c_int, C.c_long, C.c_size_t, C.c_char_p

        def fn(name, result, *args):
            call = getattr(lib, "snd_" + name)
            call.argtypes = list(args)
            call.restype = result
            return call

        fn("ctl_close", I, P)
        ctl = P()
        if fn("ctl_open", I, C.POINTER(P), S, I)(C.byref(ctl), b"hw:0", 0) < 0:
            raise OSError
        self.ctl = ctl
        info = C.create_string_buffer(fn("ctl_elem_info_sizeof", Z)())
        fn("ctl_elem_info_set_interface", None, P, I)(info, 2)  # SND_CTL_ELEM_IFACE_MIXER
        fn("ctl_elem_info_set_name", None, P, S)(info, b"Pinea Speaker")
        query = fn("ctl_elem_info", I, P, P)
        if query(ctl, info) < 0:
            # First boot: instantiate softvol on a null sink. No audio threads.
            sink = P()
            if fn("pcm_open", I, C.POINTER(P), S, I, I)(C.byref(sink), b"pinea42_init", 0, 1) < 0:
                raise OSError
            fn("pcm_close", I, P)(sink)
            if query(ctl, info) < 0:
                raise OSError
        if (
            fn("ctl_elem_info_get_type", I, P)(info) != 2
            or fn("ctl_elem_info_get_count", I, P)(info) != 1
            or fn("ctl_elem_info_get_min", L, P)(info) != 0
            or fn("ctl_elem_info_get_max", L, P)(info) != 100
        ):
            raise OSError
        self.data = C.create_string_buffer(fn("ctl_elem_value_sizeof", Z)())
        fn("ctl_elem_value_set_interface", None, P, I)(self.data, 2)
        fn("ctl_elem_value_set_name", None, P, S)(self.data, b"Pinea Speaker")
        self.get = fn("ctl_elem_value_get_integer", L, P, I)
        self.set_value = fn("ctl_elem_value_set_integer", None, P, I, L)
        self.fetch = fn("ctl_elem_read", I, P, P)
        self.commit = fn("ctl_elem_write", I, P, P)

    def _level(self, value):
        try:
            if not self.ctl:
                if time.monotonic() < self.retry:
                    return None
                self._open()
            if value is not None:
                self.set_value(self.data, 0, max(0, min(100, int(value))))
                if self.commit(self.ctl, self.data) < 0:
                    raise OSError
            if self.fetch(self.ctl, self.data) < 0:
                raise OSError
            result = self.get(self.data, 0)
            if not 0 <= result <= 100:
                raise ValueError
            return result
        except (OSError, AttributeError, ValueError, TypeError, ImportError):
            self.close()
            self.retry = time.monotonic() + 3.0
            return None

    def read(self):
        return self._level(None)

    def write(self, value):
        return self._level(value)


class Sheet:
    def __init__(self, host, notify, window):
        self.host = host
        self.notify = notify
        self.window = window
        self.s = window.state
        wm = getattr(host, "wm", None)
        self.wm = wm if getattr(wm, "enabled", False) is True else None
        self.speaker = Speaker()
        self.last_volume = 35
        self.bind()

    def bind(self, item=None, kind="active"):
        self.clear_plane()
        self.token = self.wm.bind((2 if kind == "system" else 1) if item else 0) if self.wm else 0
        # Drop every reference associated with the old foreground. Retain no
        # screen captures in the window, artwork cache or lifecycle record.
        self.source = (item.get("name") or item["id"]) if item else None
        self.origin = kind + " " + item["id"] if item else "home"
        self.label = "shade " + item["id"] if item else "settings"
        self.rows = 0
        self.want = 0
        self.target = None
        self.visible = self.notified = self.block = False
        self.due = self.refresh_at = 0.0
        self.pixels = self.action = self.panel_plan = None
        self.drag_light = False
        self.drag_key = None
        self.lock_vertical = False
        self.adjust_at = 0.0
        self.pet_view = False
        self.metrics = {}
        self.hits = ()
        self.steps = None
        self.warmed = False
        for i in range(len(self.s)):
            self.s[i] = 0

    def prime(self):
        if self.warmed or self.visible:
            return
        if self.steps is None:
            self.steps = quick_panel.idle_steps(
                self.host.ui, self.host.apps, self.source, assemble=False
            )
        until = time.monotonic() + 0.002
        try:
            while time.monotonic() < until:
                next(self.steps)
        except StopIteration:
            self.warmed = True
            self.steps = None

    @property
    def busy(self):
        return self.visible or self.s[0] == 1 or self.block

    @property
    def moving(self):
        return self.target is not None or self.s[0] in (1, 3) or self.block

    def redraw(self):
        h = self.host
        title = self.source
        if self.pet_view:
            title = "宠物实时聊" if getattr(h.buddy, "sheet", "") == "live" else "宠物陪伴"
        parts = quick_panel.plan(h.ui, h.apps, title, self.metrics)
        if self.pixels is not None and self.panel_plan == parts:
            return False
        self.pixels, self.hits = quick_panel.render_plan(parts)
        self.panel_plan = parts
        return True

    def draw(self):
        h = self.host
        self.metrics = h.stats()
        self.pet_view = bool(
            self.source is None and getattr(getattr(h, "buddy", None), "opened", False)
        )
        self.metrics["brightness"] = self.backlight()
        volume = self.speaker.read()
        self.metrics["volume"] = volume
        if volume:
            self.last_volume = volume
        meters = getattr(h, "meters", None)
        self.metrics["link_status"] = (
            meters.poll(time.monotonic()) if meters else getattr(h.ui, "link_status", None)
        )
        changed = self.redraw()
        self.refresh_at = time.monotonic() + 3.0
        return changed

    def animate(self, end):
        self.start = self.rows
        self.target = end
        self.t0 = time.monotonic()
        self.due = 0.0
        self.s[1] = int(end == 480)
        self.s[7] = end
        if self.rows == end:
            self.finish()

    def open(self):
        if self.target == 480 or self.notified:
            return
        self.visible = True
        if self.source is None and self.host.buddy and not self.host.buddy.opened:
            self.host.buddy.leave(background=True)
        if self.pixels is None:
            self.draw()
        self.animate(480)

    def back(self):
        if not self.busy:
            return False
        self.drag_light = False
        self.drag_key = None
        self.block = self.block or bool(self.s[0])
        self.s[0] = 0
        self.animate(0)
        return True

    def finish(self):
        h = self.host
        self.target = None
        self.want = self.s[7] = self.rows
        if self.rows:
            if not self.notified:
                self.notify(self.label)
            self.notified = True
            return
        self.pixels = self.panel_plan = None
        if self.wm:
            self.wm.panel(self.token, 0, 0)
        self.clear_plane()
        self.hits = ()
        self.visible = False
        h.panel_frame = None
        if self.pet_view:
            self.pet_view = False
            h.buddy.last_frame = None
            h.companion_tick()
            if self.notified:
                h.home_status()
        elif self.source is None:
            if self.notified:
                h.home()
            else:
                h.paint_page(h.home_image, refresh=True)
            if self.action:
                h.queued = self.action
                self.action = None
        else:
            # Use the last acknowledged, immutable foreground buffer. A camera
            # or live chat may have advanced hundreds of frames underneath.
            h.output(h.format, h.buffer)
            if self.notified:
                self.notify(self.origin)
        self.notified = False

    def clear_plane(self):
        layer = getattr(self.host, "graphics", None)
        if layer:
            layer.clear()

    def present(self, rows):
        h = self.host
        layer = getattr(h, "graphics", None)
        if self.wm:
            hardware = bool(rows and layer and layer.plane)
            action = self.wm.panel(self.token, rows, hardware)
            if action < 0:
                return
            # A fully covered client may have sent its final frame. Restore
            # that exact frame before exposing any pixels in the lower plane.
            if hardware and action and self.source is not None and h.buffer is not None:
                h.output(h.format, h.buffer)
        if rows and layer and layer.show(self.pixels, rows):
            return
        if self.wm and rows:
            self.wm.panel(self.token, rows, 0)
        if not rows:
            self.clear_plane()
        if rows == 480:
            frame = self.pixels
        else:
            base = h.rgb_frame() if self.source is not None else (h.visible_buffer or h.buffer)
            frame = self.window.compose(base, self.pixels, rows) if rows else base
        h.show_panel(frame)

    def hit(self, x, y):
        return next((key for (l, t, r, b), key in self.hits if l <= x < r and t <= y < b), None)

    def backlight(self, value=None):
        try:
            if value is not None:
                self.host.screen.set_backlight(float(value))
            value = round(self.host.screen.get_backlight())
            if 0 <= value <= 100:
                return max(10, value)
        except (AttributeError, OSError, ValueError, TypeError, RuntimeError):
            return None

    def light(self, x, force=False):
        self.adjust("brightness", x, force)

    def adjust(self, key, x, force=False):
        current = self.metrics.get(key)
        if current is None:
            if self.metrics.get("drag") == key:
                self.metrics.pop("drag", None)
            return
        now = time.monotonic()
        if not force and now < self.adjust_at:
            return
        # Update on the display cadence, coalescing input and always flushing release.
        self.adjust_at = now + self.host.period * 0.92
        floor = 10 if key == "brightness" else 0
        first, last = quick_panel.RAIL_LEFT, quick_panel.RAIL_RIGHT
        target = round(
            floor + min(last - first, max(0, x - first)) * (100 - floor) / (last - first)
        )
        if target != current:
            result = self.backlight(target) if key == "brightness" else self.speaker.write(target)
            self.metrics[key] = result
        if force or self.metrics[key] is None:
            self.metrics.pop("drag", None)
            if key == "volume" and self.metrics[key]:
                self.last_volume = self.metrics[key]
        else:
            self.metrics["drag"] = key
        if self.redraw():
            self.present(480)

    def toggle_volume(self):
        current = self.speaker.read()
        if current:
            self.last_volume = current
        self.metrics["volume"] = (
            None if current is None else self.speaker.write(0 if current else self.last_volume)
        )
        if self.redraw():
            self.present(480)

    def tap(self):
        key = self.hit(self.s[2], self.s[3])
        if key is None or key != self.hit(self.s[4], self.s[5]):
            self.animate(480)
            return
        if key in ("@brightness", "@volume", "@mute"):
            if not self.lock_vertical and abs(self.s[5] - self.s[3]) < 10:
                if key == "@mute":
                    self.toggle_volume()
                else:
                    self.adjust(key[1:], self.s[4], True)
            self.animate(480)
            return
        if key == "@warm":
            self.host.cycle_warm()
        elif key.startswith(":theme:"):
            theme = key.rsplit(":", 1)[-1]
            self.host.ui.theme = None if theme == "auto" else int(theme)
            self.host.save_preferences()
        elif key in ("@recent", "@jobs", "@refresh") and self.source is None:
            self.action = key
            self.animate(0)
            return
        self.draw()
        self.want = self.s[7] = 480
        self.rows = 480
        self.present(480)

    def input(self, x, y, down):
        # Rust owns the entire contact, from first down through release. A
        # second finger during settle must also lift before anything can pass.
        if self.block or self.target is not None:
            self.block = bool(down)
            self.tick()
            return True
        if down and not self.s[0]:
            self.lock_vertical = False
        code = self.window.event(x, y, down)
        if code == 0:
            return False
        if self.notified and (down or self.drag_key):
            key = self.hit(self.s[2], self.s[3])
            if down and not self.drag_key and key in ("@brightness", "@volume", "@mute"):
                dx, dy = abs(x - self.s[2]), abs(y - self.s[3])
                if dy >= 10 and dy > dx:
                    self.lock_vertical = True
                if (
                    not self.lock_vertical
                    and key != "@mute"
                    and self.rows == 480
                    and dx >= 12
                    and dx >= 2 * dy
                    and self.metrics.get(key[1:]) is not None
                ):
                    self.drag_key = key[1:]
                    self.drag_light = key == "@brightness"
                    self.adjust_at = 0.0
            if self.drag_key:
                self.adjust(self.drag_key, self.s[4], not down)
                self.s[1] = 1
                self.want = self.s[7] = 480
                if not down:
                    self.drag_key = None
                    self.drag_light = False
                return True
        if code == 2:
            self.want = self.s[7]
            if not self.visible:
                self.visible = True
                self.draw()
                self.due = 0.0
        elif code == 3:
            self.open()
        elif code in (4, 5):
            if self.visible:
                self.animate(0)
            else:
                self.s[7] = 0
        elif code == 6:
            self.animate(480)
        elif code == 7:
            self.tap()
        self.tick()
        return True

    def tick(self):
        if not self.visible:
            return
        now = time.monotonic()
        if now + 0.0007 < self.due:
            return
        if self.target is not None:
            rows = self.window.rows(
                self.start, self.target, round(1000 * (now - self.t0 + self.host.period))
            )
        else:
            rows = self.want
        if rows != self.rows:
            if rows or self.target is None:
                self.present(rows)
            self.rows = rows
            self.due = frame_due(self.due, now, self.host.period)
        if self.target == self.rows:
            self.finish()
        elif self.notified and self.rows == 480 and not self.moving and now >= self.refresh_at:
            # A settled sheet already owns these pixels. Never suppress motion,
            # a user-requested refresh, or the first frame after a new binding.
            if self.draw():
                self.present(480)
