"""PineaDesk — a persistent foreground and a conservative exclusive fallback."""

import os
import sys
import time

ENTRY = time.monotonic()
BASE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, BASE)
STATE_DIR = "/run/pineadesk"
SAFE = sys.argv[1:] == ["--safe"]
PRIVATE = set(
    [
        "app_store",
        "desktop_monitor",
        "face_recognizer",
        "face_tracking",
        "http_file_browser",
        "image_generation",
        "local_chat",
        "local_vlm",
        "maixhub",
        "map_ocr_cam2",
        "map_omni_cam2",
        "o5_harness",
        "map_vision_cam2",
        "map_voxcpm_cam2",
        "modelbest_update",
        "mouse",
        "picoclaw",
        "rtmp_live",
        "rtsp_stream",
        "speech",
        "thermal_camera",
        "thermal160_camera",
        "thermal256_camera",
        "thermal256_night_vision",
        "tof_camera",
        "usb_hand_ctrl",
        "usb_pose_mario",
        "webrtc_stream",
    ]
) | {
    "camera",
    "classifier",
    "detector",
    "find_blobs",
    "line_tracking",
    "maixhub",
    "map_vision_cam2",
    "map_ocr_cam2",
    "map_voxcpm_cam2",
    "scan_qrcode",
}
from navigation import reserved, edge, EdgeFilter, curtain


def paths():
    global ROOT, STATE, NEXT, Path
    from pathlib import Path

    ROOT = Path(BASE)
    STATE = Path(STATE_DIR)
    NEXT = Path("/tmp/run_app.txt")


def runtime():
    global capture_client, can_overlap_capture
    from session import capture_client, can_overlap_capture

    global \
        managed_python, \
        NEEDS_NOTICE, \
        RESOURCE_CLIENTS, \
        Standby, \
        verified, \
        EXPERIMENTAL, \
        NATIVE, \
        list_apps, \
        pacing
    import pacing
    from session import (
        managed_python,
        NEEDS_NOTICE,
        RESOURCE_CLIENTS,
        Standby,
        verified,
        EXPERIMENTAL,
        NATIVE,
    )
    from registry import list_apps


if __name__ != "__main__":
    paths()
    runtime()


def visit_system(host, item):
    """Keep a broken optional app bundle from taking down the resident launcher."""
    from session import SDK_ROOT, sdk_ready

    if sdk_ready(item["id"]):
        try:
            sdk = str(SDK_ROOT / "sdk")
            if sdk not in sys.path:
                sys.path.insert(0, sdk)
            from pinea_runtime import visit

            return visit(host, update_status, item)
        except (
            ImportError,
            SyntaxError,
            AttributeError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ):
            # A targeted photo must never fall back to scanning the library.
            if getattr(host, "flow", None):
                raise
            # No action is replayed. The fallback starts on its read-only landing page.
            host.wait_lift = True
            if getattr(host, "ending", False):
                return
    if getattr(host, "flow", None):
        raise RuntimeError("SDK unavailable")
    from system_pages import visit

    # A failed SDK visit resets its sheet in finally. The fallback still
    # belongs to this application even when the failed visit already drew.
    if getattr(host, "controls", None):
        host.controls.bind(item, "system")
    return visit(host, update_status, item)


def read_ahead(app_id, base=None):
    """Advisory page-cache hints only. Never launch or open an application device."""
    if not app_id.isascii() or not app_id.replace("_", "").replace("-", "").isalnum():
        return 0
    if not hasattr(os, "posix_fadvise") or not hasattr(os, "O_NOFOLLOW"):
        return 0
    directory = (base or Path("/maixapp/apps")) / app_id
    total = 0
    try:
        import stat

        if directory.resolve() != directory or Standby.memory() < 150:
            return 0
        for file in (
            directory / app_id,
            directory / "main.py",
            directory / "dl_lib/libdatachannel.so",
        ):
            if not file.is_file() or file.resolve() != file:
                continue
            fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            try:
                meta = os.fstat(fd)
                if meta.st_uid != 0 or not stat.S_ISREG(meta.st_mode):
                    continue
                amount = min(8 * 1024**2 - total, meta.st_size)
                if amount <= 0:
                    break
                chunk = 128 * 1024
                for offset in range(0, amount, chunk):
                    os.posix_fadvise(
                        fd, offset, min(chunk, amount - offset), os.POSIX_FADV_WILLNEED
                    )
                total += amount
            finally:
                os.close(fd)
    except (ValueError, OSError, AttributeError):
        pass
    return total


def update_status(name):
    # Only lifecycle information goes into /run. No content, input coordinates or frames.
    path = STATE / "state.tmp"
    path.write_text(f"{os.getpid()} {name}\n", "utf8")
    path.replace(STATE / "state")
    kind, _, key = name.partition(" ")
    if kind in ("active", "system", "surface") and key != "returning" and " " not in key:
        from overview import record

        record(STATE, key)


class Gate:
    flow = None
    """Discard contacts during loading. A fresh press is required inside an app."""

    def __init__(self, touch):
        self.touch = touch
        self.enabled = False
        self.blocked = True
        self.intercept = None
        self.pending = None
        self.delivered = False
        self.checked = 0
        self.track = None
        self.controls = None
        self.edge_active = False
        self.overlay = None

    def sample(self):
        x, y, p = self.touch.read()
        if p and self.flow:
            self.flow.cancel("touch")
        if not self.enabled or self.blocked:
            self.blocked = bool(p) or not self.enabled
            return 0, 0, 0
        if self.controls and self.controls.input(x, y, p):
            self.checked = time.monotonic()
            return 0, 0, 0
        if self.track:
            self.track(x, y, p)
        if self.intercept:
            self.checked = time.monotonic()
            return self.intercept(x, y, p)
        return x, y, p

    def read(self):
        if not self.intercept:
            return self.sample()
        event, self.pending = self.pending, None
        if event is None or time.monotonic() - self.checked > 0.08:
            event = self.sample()
        self.delivered = bool(event[2])
        return event

    def read_idle(self):
        # The hosted chat explicitly requested a wait during an inactive turn.
        # Do not delay first contact, interception or the lift gate.
        if self.blocked:
            time.sleep(0.018)
        elif self.enabled and not self.intercept and not (self.controls and self.controls.moving):
            pacing.wait_input(self.touch, 88)
        return self.read()

    def read_quiet(self):
        # Quiet Rust pages have no pending redraw. An edge may have been
        # intercepted before the app saw a down event, so never pace a drag.
        if (
            self.enabled
            and not self.blocked
            and not self.pending
            and not self.delivered
            and not self.edge_active
            and not (self.controls and self.controls.moving)
            and isinstance(self.intercept, EdgeFilter)
            and self.intercept.start is None
            and not self.intercept.inside
            and (not self.intercept.forward or (self.overlay is not None and not self.overlay.busy))
        ):
            pacing.wait_input(self.touch, 64)
        return self.read()

    def pump(self):
        # Display-only clients may never request a touch. Process the overlay
        # independently, retaining at most one fresh sample for a slow reader.
        if not self.enabled or not (self.intercept or (self.controls and self.controls.busy)):
            return
        tracking = self.edge_active or (self.controls and self.controls.moving)
        if time.monotonic() - self.checked < (
            0.007 if tracking else 0.08 if self.pending else 0.024
        ):
            return
        event = self.sample()
        self.pending = event if event[2] or self.delivered else None

    def available(self):
        if self.intercept and (self.pending or self.delivered):
            return True
        return self.touch.available()


class Host:
    camera_release = None
    auto_capture_at = 0.0
    graphics = None
    wm = None
    controls = None
    panel_frame = None
    scan_fit = None
    activity_due = 0.0
    pull = None
    bar = None
    activity_page = False
    overlay = None
    buddy = None
    visible_buffer = None
    pointer = None
    pointer_frame = None
    pet_header = None
    pet_base = None
    meters = None
    rising = None
    switch_card = None
    launch_surface = None
    queued = None
    flow = None
    reclaim_at = None
    artwork_dirty = False
    collect_on_idle = False
    core = None

    def __init__(self, screen, touch, maix_app, image):
        from desktop_ui import Desktop, resume_card

        self.resume_card = resume_card
        from PIL import Image
        import motion

        self.blitter = None
        try:
            if not (STATE / "software").exists():
                import native_blit

                if native_blit.available():
                    self.blitter = native_blit
        except (ImportError, OSError, ValueError):
            pass
        if self.blitter and not SAFE:
            import shell_core

            shell_core.connect(self.blitter)
            self.core = shell_core
            self.graphics = shell_core.graphics
            if self.graphics:
                self.wm = self.graphics.wm
        self.Image = Image
        self.motion = motion
        self.standby = Standby()
        self.period = 1 / (pacing.refresh_rate() or 60)
        self.calibrate_at = time.monotonic() + 1.5
        self.drag = None
        self.pixels = []
        self.pages = {}
        self.openings = {}
        self.prefetch_at = time.monotonic() + 0.3
        self.ui = Desktop()
        self.meters = pacing.HomeMeters()
        from system_bar import SystemBar

        self.bar = SystemBar()
        self.bar.poll()
        self.ui.sheets = ROOT / "tiles"
        self.ui.warm = not SAFE and not (STATE / "cold").exists()
        self.ui.light = self.ui.warm and (
            (STATE / "light").exists() or not (STATE / "full").exists()
        )
        from preferences import read

        options = read() if not SAFE else None
        if options:
            self.ui.theme = options["theme"]
            self.ui.warm = options["mode"] != "cold"
            self.ui.light = options["mode"] == "light"
            if options["mode"] == "full" and not (STATE / "light").exists():
                (STATE / "full").touch(mode=0o600)
        self.screen, self.touch, self.app, self.image = screen, touch, maix_app, image
        self.scan_fit = self.fixed_fit(screen, image)
        self.touch_wait_fd = self.find_touch_fd()
        if not SAFE and sys.platform == "linux":
            try:
                from bt_pointer import Pointer, PointerPlane

                self.pointer = Pointer(self, touch)
                self.touch = self.pointer
                if self.graphics:
                    self.graphics = PointerPlane(self.graphics, self.pointer)
            except (ImportError, AttributeError, TypeError):
                pass
        self.page = 0
        self.confirm = None
        self.error = False
        self.pressed = None
        self.feedback = 0
        self.last_clock = None
        self.home_frame = None
        self.paused_tile = False
        self.ending = False
        self.current = None
        self.buffer = None
        self.wait_lift = True
        self.refresh()
        if not SAFE:
            import native_blit
            from shade import Sheet

            self.controls = Sheet(self, update_status, native_blit.Window())
            self.reload_overlay()

    def reload_overlay(self):
        if self.overlay:
            self.overlay.close()
        self.overlay = None
        try:
            from overlay import load

            self.overlay = load()
            if self.overlay:
                self.overlay.desktop = self.overlay_page
        except (ImportError, ValueError, RuntimeError, OSError):
            pass

    def overlay_page(self, delta):
        # The local finder can only inspect the current index or move one
        # page. It cannot launch applications or select settings.
        if (
            delta not in (-1, 0, 1)
            or self.current
            or self.confirm
            or self.error
            or self.ui.settings
            or self.pressed
            or self.drag
            or self.ending
            or not self.overlay
            or self.overlay.target != "pineadesk"
            or not self.overlay.active
        ):
            return None
        if delta:
            if not 0 <= self.page + delta < self.ui.pages:
                return None
            self.page += delta
            self.home()
        return self.page, tuple((a["id"], a["name"]) for a in self.apps), tuple(self.ui._hits)

    def overlay_touch(self, x, y, pressed):
        return self.overlay.touch(x, y, pressed, self.format, self.buffer)

    def combined_pet(self):
        return bool(
            self.buddy
            and self.overlay
            and self.overlay.target == "pineadesk"
            and not self.overlay.active
        )

    def activity_tick(self):
        now = time.monotonic()
        if self.bar and now >= self.activity_due:
            from system_bar import publish

            self.activity_due = now + 0.5
            try:
                publish()
            except (OSError, ValueError, RuntimeError):
                pass

    def bar_tick(self):
        self.activity_tick()
        if self.bar and self.bar.poll() and self.buffer is not None:
            if not self.current and self.companion_allowed() and self.buddy:
                self.buddy.last_frame = None
                return
            self.output(self.format, self.buffer)

    def overlay_tick(self):
        if self.combined_pet():
            return
        if self.overlay and self.overlay.target and self.overlay.poll() and self.buffer is not None:
            self.output(self.format, self.buffer)

    def refresh(self):
        self.pages.clear()
        self.pixels.clear()
        self.openings.clear()
        self.apps = list_apps()
        if not self.apps:
            raise RuntimeError("Empty registry")
        for item in self.apps:
            item["managed"] = managed_python(item["id"]) or (
                item["id"] in NATIVE and verified(item["id"])
            )
        self.index = {row["id"]: row for row in self.apps}

    def output(self, op, data, *, owner=None):
        if owner is not None and self.wm and self.controls and owner != self.controls.token:
            self.wm.frame(owner)
            return
        # Keep the original source separate from the scanout lifetime. A
        # screen request or return animation must never see our own overlay.
        shown, visible, pet = op, data, None
        if self.buddy:
            self.buddy.last_frame = None
        if (
            self.overlay
            and self.overlay.target
            and not self.combined_pet()
            and not (self.controls and self.controls.visible)
        ):
            shown, visible, pet = self.overlay.layers(op, data)
        self.scanout(shown, visible, data, op, pet=pet)

    @staticmethod
    def fixed_fit(screen, image):
        # DisplayAx runs a second pool clear and TDP resize for FIT_CONTAIN
        # even at 1:1. Only the fixed-size layer-0 scanout may bypass it.
        try:
            if (
                not SAFE
                and not (STATE / "strict-fit").exists()
                and (screen.width() == 640 and screen.height() == 480)
            ):
                return image.Fit.FIT_FILL
        except (AttributeError, TypeError, ValueError, OSError, RuntimeError):
            pass
        return None

    def present_fixed(self, frame):
        if self.graphics:
            self.graphics.idle(False)
        # FIT_FILL may have value zero. Keep the SDK's format conversion,
        # rotation and ownership. A failed fast path is retired for this host.
        if self.scan_fit is not None:
            try:
                result = self.screen.show(frame, self.scan_fit)
                if result is None or getattr(result, "value", result) == 0:
                    return
            except (TypeError, ValueError, OSError, RuntimeError):
                pass
            self.scan_fit = None
        self.screen.show(frame)

    def show_panel(self, raw):
        # The panel is the sole overlay above the application. Never publish
        # these temporary pixels as application content or a desktop cache.
        self.present_pixels(raw, self.image.Format.FMT_RGB888)
        self.panel_frame = raw

    def present_pixels(self, raw, fmt):
        visible = self.pointer.paint(raw) if self.pointer and self.pointer.visible else raw
        frame = self.image.from_bytes(640, 480, fmt, visible, copy=False)
        self.present_fixed(frame)
        # Keep borrowed bytes alive only until the next scanout. The clean
        # app, overlay, panel and header caches never contain the cursor.
        self.pointer_frame = visible if visible is not raw else None

    def refresh_pointer(self):
        if self.ending or self.buffer is None:
            return
        if self.controls and self.controls.visible:
            rows = self.graphics.rows if self.graphics else 0
            if rows and self.controls.pixels is not None:
                if not self.graphics.show(self.controls.pixels, rows):
                    self.controls.present(rows)
                    return
                if rows == 480:
                    return
            elif self.panel_frame is not None:
                self.show_panel(self.panel_frame)
                return
            else:
                return
        raw = self.visible_buffer or self.buffer
        fmt = (
            self.image.Format.FMT_RGB888
            if len(raw) == 640 * 480 * 3
            else self.image.Format.FMT_RGBA8888
        )
        self.present_pixels(raw, fmt)

    def scanout(self, shown, visible, data, op=b'R', *, header=None, pet=None):
        # Keep live content on the primary plane when the hardware shade
        # covers only part of the display. Fully hidden frames are ACKed only.
        if self.wm and self.controls:
            action = self.wm.frame(self.controls.token)
            if action < 0:
                return
            hidden = not action
        else:
            partial = self.graphics and 0 < self.graphics.rows < 480
            hidden = self.controls and self.controls.visible and not partial
        if hidden:
            self.buffer = data
            self.format = op
            self.visible_buffer = None
            return
        if header is not None or pet is not None or (self.bar and self.bar.active):
            from system_bar import compose

            visible = compose(
                shown,
                visible,
                self.bar,
                home=getattr(self, "current", None) is None,
                header=header,
                pet=pet,
            )
        fmt = self.image.Format.FMT_RGB888 if shown == b'R' else self.image.Format.FMT_RGBA8888
        self.present_pixels(visible, fmt)
        self.visible_buffer = visible if visible is not data else None
        self.buffer = data
        self.format = op

    def paint(self, picture):
        self.output(b'R', picture.tobytes())

    def band(self, refresh=False):
        # All pages share one clock, companion and status header.
        # Camera previews never enter this cache.
        if not self.companion_allowed() or self.buddy.opened or not self.ui.banner:
            return None
        base = self.ui.banner[1]
        if self.pet_base is not base:
            self.pet_base = base
            self.pet_header = None
            self.buddy.last_frame = None
        if refresh or self.pet_header is None:
            pic = self.buddy.picture(base)
            if pic is not None:
                self.pet_header = pic.tobytes()
        return self.pet_header

    @staticmethod
    def topped(raw, header):
        if header is None:
            return raw
        return b"".join((header, memoryview(raw)[len(header) :]))

    def paint_page(self, picture, *, refresh=False):
        header = self.band(refresh)
        if header is None:
            return self.paint(picture)
        raw = self.packed(picture) if refresh else picture.tobytes()
        self.scanout(b'R', raw, raw, header=header)

    def cached_page(self, page, *, prefetch=False):
        # A new minute or link reading only changes the header. Reuse the grid.
        key = (page, self.ui.theme, self.ui.refresh_banner())
        if key not in self.pages:
            old = self.ui.page, self.ui._hits
            im = self.ui.draw(self.apps, page)
            stored = self.core.freeze(im) if self.core and prefetch else im
            self.pages[key] = (stored, list(self.ui._hits))
            self.ui.page, self.ui._hits = old
            for k in tuple(self.pages):
                if k != key and (
                    k[1:] != key[1:] or len(self.pages) > 3 and abs(k[0] - self.page) > 1
                ):
                    self.pages.pop(k)
            self.pixels = [
                (pic, raw)
                for pic, raw in self.pixels
                if any(pic is obj for obj, _ in self.pages.values())
            ]
        im, hits = self.pages[key]
        if prefetch:
            return
        if self.core and isinstance(im, self.core.ColdImage):
            im = im.restore()
            self.pages[key] = (im, hits)
        if im.info.get("clock") != self.ui.banner[0]:
            im.paste(self.ui.banner[1], (0, 0))
            im.info["clock"] = self.ui.banner[0]
            self.pixels = [(pic, raw) for pic, raw in self.pixels if pic is not im]
        return im, hits

    def card_key(self, item):
        return (item["id"], self.ui.theme, item["managed"], int(time.time() // 3600))

    def card(self, item, *, prefetch=False):
        key = self.card_key(item)
        if key not in self.openings:
            hits = self.ui._hits
            self.openings[key] = self.ui.transition(
                item, "loading", NEEDS_NOTICE.get(item["id"], "")
            )
            if self.core and prefetch:
                self.openings[key] = self.core.freeze(self.openings[key])
            self.ui._hits = hits
            if len(self.openings) > 3:
                self.openings.pop(next(iter(self.openings)))
        image = self.openings[key]
        if not prefetch and self.core and isinstance(image, self.core.ColdImage):
            return image.restore()
        return image

    def calibrate(self):
        if time.monotonic() >= self.calibrate_at:
            hz = pacing.refresh_rate()
            if hz:
                self.period = 1 / hz
            self.calibrate_at = time.monotonic() + (90 if hz else 4)

    def prefetch(self):
        self.calibrate()
        self.standby.maintain(self.ui.warm)
        if self.paused_tile != bool(self.standby.paused):
            self.home()
            return
        if self.reclaim_at is not None and time.monotonic() >= self.reclaim_at:
            self.reclaim_at = None
            # Keep only the visible page and direct neighbours after a jump.
            # Returning via Home may hit the cache without creating a new page.
            self.pages = {k: v for k, v in self.pages.items() if abs(k[0] - self.page) <= 1}
            if self.core:
                for k, (img, hits) in self.pages.items():
                    if k[0] != self.page:
                        self.pages[k] = (self.core.freeze(img), hits)
                for k, card in self.openings.items():
                    self.openings[k] = self.core.freeze(card)
            self.pixels = [
                (pic, raw)
                for pic, raw in self.pixels
                if any(pic is v[0] for v in self.pages.values())
            ]
            if self.collect_on_idle:
                self.collect_on_idle = False
                import gc

                gc.collect()
            pacing.release_heap()
            self.artwork_dirty = False
            return
        if self.ui.settings or time.monotonic() < self.prefetch_at:
            return
        if self.standby.reason:
            self.release_animation()
            self.ui.shade = None
            self.prefetch_at = time.monotonic() + 3
            return
        # One piece of unprivileged artwork per idle slot. Never launch an
        # application or a sensor from the page cache.
        self.prefetch_at = time.monotonic() + 0.16
        for page in (self.page + 1, self.page - 1):
            if 0 <= page < self.ui.pages:
                key = page, self.ui.theme, self.ui.banner[0][0]
                if key not in self.pages:
                    self.cached_page(page, prefetch=True)
                    self.artwork_dirty = True
                    return
        if self.controls and not self.controls.warmed:
            self.controls.prime()
            self.prefetch_at = time.monotonic() + 0.035
            return
        if not self.controls and self.ui.shade is None:
            self.ui.warm_shade(self.apps)
            return
        if self.page == 0:
            # Keep the two regular cards and the camera within the same
            # three-entry budget. At capacity replacement doesn't grow len().
            for i, item in enumerate(self.apps[:8]):
                if (
                    (i < 2 or item["id"] == "camera")
                    and item["managed"]
                    and self.card_key(item) not in self.openings
                ):
                    self.card(item, prefetch=True)
                    self.artwork_dirty = True
                    return
        if self.artwork_dirty:
            # Some artwork is built after the usual post-app trim. Release
            # temporary RGB and LZ4 work buffers once that batch is complete.
            self.artwork_dirty = False
            pacing.release_heap()
        self.prefetch_at = time.monotonic() + 1.0

    def prepare(self, factory):
        if self.blitter:
            try:
                return factory(self.blitter)
            except (AttributeError, TypeError, ValueError, OSError, RuntimeError):
                return None

    def render(self, fast, draw, p, band=None):
        if fast:
            try:
                data = fast(p)
            except (ValueError, OSError, RuntimeError):
                fast = None
        if not fast:
            image = draw(p)
            if band is None:
                self.paint(image)
                return None
            data = self.topped(image.tobytes(), band)
        if band is not None:
            # The animated grid has no hit targets. Commit the clean buffer
            # once at settle, not a second 900 KiB copy at every position.
            self.scanout(b'R', data, self.buffer)
        else:
            self.output(b'R', data)
        return fast

    def animate(self, draw, duration, fast=None, first=0, last=1, band=None):
        for t in pacing.timeline(duration, self.period * (1 if fast else 2)):
            fast = self.render(fast, draw, first + (last - first) * t, band)
        self.render(fast, draw, last, band)

    def slide(self, old, im, direction):
        header = self.band()
        layers = self.motion.planes(old, im)
        return (
            lambda p: self.motion.paging(old, im, direction, p),
            self.prepare(
                lambda lib: lib.prepare_paging(
                    self.packed(old), self.packed(im), direction, header=header, layers=layers
                )
            ),
            header,
        )

    def packed(self, im):
        # Hold only the two most recent home surfaces. Never retain client frames here.
        for pic, data in self.pixels:
            if pic is im:
                return data
        data = im.tobytes()
        self.pixels = (self.pixels + [(im, data)])[-2:]
        return data

    def release_animation(self, keep_compressed=False):
        # Only static artwork can survive a camera launch. Never retain an
        # uncompressed adjacent surface, packed animation input or live frame.
        self.pixels.clear()
        if keep_compressed and self.core:
            cold = self.core.ColdImage
            self.openings = {k: v for k, v in self.openings.items() if isinstance(v, cold)}
            self.pages = {
                k: v
                for k, v in self.pages.items()
                if v[0] is self.home_image
                or (abs(k[0] - self.page) == 1 and isinstance(v[0], cold))
            }
        else:
            self.openings.clear()
            self.pages = {
                key: value for key, value in self.pages.items() if value[0] is self.home_image
            }

    def prime_return(self, now, *, burst=False):
        """At most one unassigned worker. Only in full warm mode."""
        pool = self.standby
        if (
            not self.ui.warm
            or self.ui.light
            or pool.paused
            or pool.spare
            or pool.reason
            or now < pool.after
            or self.ending
        ):
            return None
        try:
            if pool.memory() < (272 if burst else 220):
                return None
            if burst:
                temperature = pacing.temperature()
                if temperature is None or temperature >= 62:
                    return None
        except (OSError, ValueError):
            return None
        # maintain() rechecks temperature and headroom. Do not send a
        # selection or touch the camera until wait_camera has finished.
        pool.maintain(True)
        return pool.spare

    def surface(self, page):
        im, hits = self.cached_page(page)
        if page == 0 and self.standby.paused and self.apps[0]["id"] == "minicpm_go":
            im = self.resume_card(im)
        return im, hits

    def highlight(self, x, y, dt):
        if self.error or self.confirm or self.ui.settings or self.drag:
            return
        if self.overlay and self.overlay.active:
            return
        step = 2 if dt >= 0.75 else 1
        if self.feedback == step:
            return
        self.feedback = step
        for rect, action in self.ui._hits:
            left, top, right, bottom = rect
            if action in self.index and left <= x < right and top <= y < bottom:
                self.paint_page(self.motion.pressed(self.home_image, rect, step == 2))
                break

    def drag_to(self, dx, dy, now):
        if self.confirm or self.error or self.ui.settings:
            return
        if not self.drag:
            if abs(dx) < 15 or abs(dx) <= abs(dy):
                return
            direction = 1 if dx < 0 else -1
            dest = self.page + direction
            if not 0 <= dest < self.ui.pages:
                self.paint_page(self.home_image)
                self.drag = {"edge": True}
                return
            im, hits = self.surface(dest)
            draw, fast, header = self.slide(self.home_image, im, direction)
            self.drag = dict(
                direction=direction,
                dest=dest,
                im=im,
                hits=hits,
                draw=draw,
                fast=fast,
                band=header,
                p=0,
                due=0,
                x=0,
                t=now,
                v=0,
            )
        drag = self.drag
        if drag.get("edge"):
            return
        x = max(0, min(640, -dx * drag["direction"]))
        if x != drag["x"]:
            dt = now - drag["t"]
            drag["v"] = (x - drag["x"]) / dt if 0.002 <= dt < 0.12 else 0
            drag["x"], drag["t"] = x, now
        if now + 0.001 < drag["due"]:
            return
        p = pacing.finger(x)
        if abs(p - drag["p"]) < 0.001:
            return
        drag["fast"] = self.render(drag["fast"], drag["draw"], p, drag["band"])
        drag["p"] = p
        drag["due"] = pacing.frame_due(drag["due"], now, self.period * (1 if drag["fast"] else 2))

    def settle(self, dx, dt):
        d, self.drag = self.drag, None
        if d.get("edge"):
            return
        x = max(0, -dx * d["direction"])
        v = d["v"] if time.monotonic() - d["t"] < 0.10 else 0
        advance = x >= 156 or (x >= 55 and (v > 435 or dt < 0.21))
        end = 1 if advance else 0
        if abs(end - d["p"]) > 0.002:
            # Interpolate in physical pixels. Starting in the renderer's eased
            # coordinate used to jerk forward even after a slow, stationary drag.
            p = d["p"]
            start = round(640 * p * p * (3 - 2 * p))
            distance = 640 * end - start
            duration = 0.072 + 0.11 * abs(distance) / 640
            if distance:
                slope = v * duration / distance
                for t in pacing.timeline(duration, self.period * (1 if d["fast"] else 2)):
                    pos = start + distance * self.motion.release(t, slope)
                    d["fast"] = self.render(d["fast"], d["draw"], pacing.finger(pos), d["band"])
            self.render(d["fast"], d["draw"], end, d["band"])
        if advance:
            self.page = self.ui.page = d["dest"]
            self.ui._hits = d["hits"].copy()
            self.home_image = d["im"]
        if d["band"] is not None:
            self.buffer = self.packed(self.home_image)
        self.prefetch_at = time.monotonic() + 0.17
        self.reclaim_at = time.monotonic() + 0.8
        self.wait_lift = True

    def stats(self):
        stats = pacing.snapshot()
        pool = self.standby
        if pool.paused:
            mode = "会话已挂起"
        elif not self.ui.warm:
            mode = "已关闭预热"
        elif pool.reason:
            mode = pool.reason
        elif pool.spare:
            from select import select

            mode = "预热就绪" if select([pool.spare.sock], [], [], 0)[0] else "预热中"
        else:
            mode = "等待预热"
        stats["state"] = mode + "  ·  点此刷新"
        return stats

    def update_meters(self):
        if self.meters is None:
            return False
        status = self.meters.poll(time.monotonic())
        if self.ui.link_status == status:
            return False
        self.ui.link_status = status
        return True

    def home(self, direction=0, paint=True):
        # A retained exclusive client recreates the touchscreen on return.
        if self.pointer and self.touch is not self.pointer and self.touch is not None:
            self.pointer.touch = self.touch
            self.touch = self.pointer
        self.pull = self.rising = None
        self.switch_card = None
        if self.overlay:
            self.overlay.enter("pineadesk" if paint and not self.ui.settings else None)
        self.confirm = None
        self.error = False
        self.pressed = None
        self.feedback = 0
        self.last_clock = time.time() // 60
        self.page = max(0, min(self.page, (len(self.apps) - 1) // 8))
        self.paused_tile = bool(self.standby.paused)
        self.drag = None
        if self.ui.settings:
            self.ui.metrics = self.stats()
            im = self.ui.draw(self.apps, self.page)
        else:
            self.update_meters()
            im, hits = self.surface(self.page)
            self.ui._hits = hits.copy()
            self.ui.page = self.page
        if direction:
            draw, fast, header = self.slide(self.home_image, im, direction)
            self.animate(draw, 0.185, fast, band=header)
            if header is not None:
                self.buffer = self.packed(im)
            self.wait_lift = True
        elif paint or self.buffer is None:
            self.paint_page(im, refresh=True)
        self.home_image = im
        if paint:
            self.home_status()
            self.reclaim_at = time.monotonic() + 1.2

    def home_status(self):
        # During a gated hardware check, verify the page before tapping a tile.
        # Never retain a framebuffer or a list of user applications.
        if (STATE / "buddy-pause").exists() and not self.ui.settings:
            try:
                path = STATE / "qa-page.tmp"
                path.write_text(f"{os.getpid()} {self.page}\n", "ascii")
                path.replace(STATE / "qa-page")
            except OSError:
                pass
        update_status(
            "settings" if self.ui.settings else "paused minicpm_go" if self.paused_tile else "home"
        )

    def warning(self, item):
        # A client may fail while the sheet owns scanout. Detach it before
        # painting, otherwise the error frame is only acknowledged and lost.
        if self.controls and self.controls.visible:
            self.controls.bind()
            self.panel_frame = None
        if self.overlay:
            self.overlay.close()
        self.confirm = None
        self.error = True
        self.paint(self.ui.transition(item, "error", "应用未能正常运行。点按屏幕返回桌面。"))
        update_status("error")

    def save_preferences(self):
        from preferences import save

        mode = ("light" if self.ui.light else "full") if self.ui.warm else "cold"
        self.ui.save_failed = not save(self.ui.theme, mode)

    def overview(self):
        from overview import browse

        if self.error or self.confirm or (self.buddy and self.buddy.opened):
            return
        try:
            browse(self, STATE, update_status)
        except (OSError, ValueError, RuntimeError, MemoryError):
            self.wait_lift = True
            if not self.ending:
                self.ui.settings = False
                self.home()

    def cycle_warm(self):
        if self.standby.spare:
            self.standby.spare.close()
            self.standby.spare = None
        if not self.ui.warm:
            self.ui.warm = True
            self.ui.light = False
            (STATE / "cold").unlink(missing_ok=True)
            (STATE / "light").unlink(missing_ok=True)
            (STATE / "full").touch(mode=0o600)
        elif not self.ui.light:
            self.ui.light = True
            (STATE / "full").unlink(missing_ok=True)
            (STATE / "light").touch(mode=0o600)
        else:
            self.ui.warm = self.ui.light = False
            (STATE / "cold").touch(mode=0o600)
            (STATE / "light").unlink(missing_ok=True)
            (STATE / "full").unlink(missing_ok=True)
        self.standby.after = time.monotonic() + 0.9
        self.save_preferences()

    def camera_busy(self):
        worker = self.camera_release
        if worker is None:
            return False
        if worker.is_alive():
            return True
        self.camera_release = None
        # A fast switch via Home should not boot the pet camera between
        # two clients. An explicit tap to open the pet bypasses this grace.
        self.auto_capture_at = time.monotonic() + 0.55
        return False

    def wait_camera(self, item, managed):
        """Wait before spawning, never on a client's five-second hello timer."""
        # Only the verified IMU and synthetic benchmark never open capture
        # devices. Even Settings and Monitor have camera-based QR readers.
        if not self.camera_busy() or (managed and can_overlap_capture(item["id"])):
            return True
        update_status("loading " + item["id"])
        hits = self.ui._hits
        try:
            card = self.ui.transition(
                item, "loading", "相机正在收尾，稍后自动打开。上滑或侧滑可取消。"
            )
        finally:
            self.ui._hits = hits
        self.enter_page(item, card)
        raw = card.tobytes() if getattr(self, "blitter", None) else None
        cancelled = []
        gesture = EdgeFilter(cancelled.append)
        start = due = time.monotonic()
        while self.camera_busy():
            if self.wm:
                self.wm.pulse()
            if NEXT.exists():
                self.ending = True
                return False
            gesture(*self.touch.read())
            if cancelled or self.app.need_exit():
                self.app.set_exit_flag(False)
                self.wait_lift = True
                self.home()
                return False
            now = time.monotonic()
            if now >= due:
                if raw is None:
                    self.paint(self.motion.waiting(card, now - start))
                else:
                    self.output(b'R', self.motion.waiting_rgb(raw, now - start))
                due = now + 0.10
            self.camera_release.join(0.009 if gesture.start else 0.025)
        if managed and item["id"] not in ("settings", "photos"):
            self.switch_card = card
        return True

    def choose(self, action, exclusive=False):
        if action == "@recent":
            self.overview()
            self.reclaim_at = time.monotonic() + 0.75
            return
        if action in ("@jobs", "@ai"):
            if "minicpm_go" not in self.index:
                return
            self.activity_page = action
            try:
                self.choose("minicpm_go")
            finally:
                self.activity_page = False
            return
        if self.buddy and self.ui.settings:
            self.buddy.leave(background=True)
        if action in (None, "@refresh", "@prev", "@next", "@warm"):
            before = self.page
            if action == "@warm":
                self.cycle_warm()
            if action == "@refresh":
                self.refresh()
            if action == "@prev":
                self.page = max(0, self.page - 1)
            if action == "@next":
                self.page = min(self.page + 1, self.ui.pages - 1)
            self.home(self.page - before)
            self.prefetch_at = time.monotonic() + 0.16
            return
        item = self.index.get(action)
        if not item:
            return
        from session import SDK_PAGES, sdk_ready

        if (action in SDK_PAGES and sdk_ready(action)) or (
            action == "minicpm_go" and item["managed"]
        ):
            # Long press also uses the independent app. Firmware compatibility
            # is only enabled for projects explicitly restored by the owner.
            exclusive = False
            if action not in ("settings", "photos") and not item["managed"]:
                return self.warning(item)
        managed = not exclusive and item["managed"] and verified(action)
        if not exclusive and item["managed"] and not managed:
            return self.warning(item)
        if self.buddy and self.overlay and hasattr(self.buddy, "skin"):
            self.overlay.skin = self.buddy.skin
        if self.buddy:
            # Release the camera while the launcher transition is running.
            # Hosted clients wait at their I handshake before executing an
            # app. Let import and animation overlap the sensor shutdown.
            self.buddy.leave(
                background=not exclusive and (not managed or action not in ("settings", "photos"))
            )
        if self.overlay:
            self.overlay.close()
        if not self.wait_camera(item, managed):
            return
        in_flow = (
            action == "benchmark"
            and getattr(self, "flow", None)
            and self.flow.current() == "benchmark"
        )
        if (
            not exclusive
            and (action in ("settings", "photos") or in_flow)
            and hasattr(self, "screen")
        ):
            if self.controls:
                self.controls.bind(item, "system")
            try:
                visit_system(self, item)
            except (
                ImportError,
                SyntaxError,
                AttributeError,
                OSError,
                RuntimeError,
                ValueError,
                KeyError,
                TypeError,
            ):
                if self.controls:
                    self.controls.bind()
                self.warning(item)
            finally:
                if self.controls:
                    self.controls.bind()
                self.collect_on_idle = True
                self.reclaim_at = time.monotonic() + 0.85
            return
        # Resolve one route per released icon. A pending application must not
        # ever receive a second, synthetic confirmation press.
        if managed:
            self.hosted(item)
            return
        if not exclusive and action in {"speech", "local_chat", "local_vlm", "image_generation"}:
            try:
                from maix import sys as board_info

                total = board_info.memory_info().get("hw_total", 0)
                if 0 < total < 4 * 1024**3:
                    self.error = True
                    self.paint(
                        self.ui.transition(
                            item, "error", "这个本地模型需要 4 GiB 内存，本机只有 1 GiB。"
                        )
                    )
                    update_status("error")
                    return
            except (ImportError, AttributeError, RuntimeError, OSError):
                pass
        entry = dict(item, managed=False, compat=bool(exclusive))
        if not exclusive and action == "settings":
            entry["fast_return"] = True
        backend = None
        if not exclusive:
            try:
                from settings_surface import adapter

                candidate, notice = adapter(action)
                if candidate is not None and candidate.available(action):
                    backend = candidate
                    entry.update(notice=notice, native_surface=True)
            except (ImportError, AttributeError, KeyError, ValueError, OSError, RuntimeError):
                pass
        if self.standby.spare:
            self.standby.spare.close()
            self.standby.spare = None
            self.standby.after = time.monotonic() + 0.75
        read_ahead(action)
        self.switch_card = self.ui.transition(entry, "loading")
        if hasattr(self, "home_image") and not exclusive:
            self.enter_page(entry, self.switch_card)
        if self.buddy and self.buddy.closing:
            self.buddy.stop()
        try:
            if backend is None:
                self.handoff(entry)
            else:
                if not any(x["id"] == action and x["name"] == item["name"] for x in list_apps()):
                    raise RuntimeError("Registry changed")
                backend.visit(self, update_status, action)
        except (ImportError, AttributeError, KeyError, OSError, RuntimeError, ValueError):
            if not self.ending:
                self.warning(item)

    def follow_once(self, app_id, client=None):
        """Observe one official switch without touching its request or the input gate."""
        if self.ending or getattr(self, "_pet_checked", False):
            return
        self._pet_checked = True
        try:
            from exclusive_pet import launch, launch_go

            if client is None:
                launch(app_id)
            elif (
                app_id == "minicpm_go"
                and client is self.current
                and client.app_id == app_id
                and client.ready
                and client.frames
                and client.finished
                and not client.parked
                and not client.stopping
                and verified(app_id)
            ):
                launch_go(self.index)
        except (ImportError, ValueError, OSError, RuntimeError, KeyError, AttributeError):
            pass  # An optional companion must never suppress the actual handoff.

    def handoff(self, item):
        if item["id"] not in self.index:
            raise RuntimeError("Unknown target")
        current = next((x for x in list_apps() if x["id"] == item["id"]), None)
        if (
            not current
            or current["name"] != item["name"]
            or current.get("firmware_id") != item.get("firmware_id")
        ):
            raise RuntimeError("Registry changed")
        firmware = current.get("firmware_id")
        if NEXT.exists():
            raise RuntimeError("Another app is switching")
        if self.switch_card is not None:
            self.paint(self.switch_card)
            self.switch_card = None
        if (
            item["id"] == "settings"
            and item.get("fast_return")
            and not getattr(self, "uart_rebound", False)
        ):
            try:
                from native_return import eligible, visit
            except ImportError:
                pass
            else:
                if eligible():
                    visit(self, update_status)
                    return
        if not firmware and item.get("compat") and not SAFE:
            from retained import try_visit

            if try_visit(self, update_status, item):
                return
        self.app.switch_app(firmware or item["id"])
        if not NEXT.is_file():
            raise RuntimeError("No switch request")
        from overview import record

        record(STATE, item["id"])
        if not firmware:
            self.follow_once(item["id"])
        self.standby.close()
        self.ending = True
        update_status("handoff")

    def pull_to(self, dx, dy, now):
        if (
            self.ui.settings
            or self.error
            or self.confirm
            or self.format != b'R'
            or (self.buddy and self.buddy.opened)
            or (self.overlay and self.overlay.active)
        ):
            return
        if self.pull is None:
            if dy < 8 or dy <= abs(dx):
                return
            from copy import copy

            preview = copy(self.ui)
            preview.settings = True
            # The bottom of the shade is static. Submit the first moving
            # rows before querying CPU, memory and display hardware.
            self.pull = [
                self.visible_buffer or self.buffer,
                None,
                preview,
                self.ui.shade[1] if self.ui.shade else None,
                0,
                0.0,
            ]
        base, sheet, preview, rgb, rows, due = self.pull
        depth = min(480, max(0, round(1.22 * dy)))
        # All dynamic labels end above y=220. A short, cancelled pull
        # uses only the prepacked bottom rows, with no hardware queries.
        if sheet is None and (rgb is None or depth > 220):
            self.fill_shade()
            rgb = self.pull[3]
            now = time.monotonic()
        if depth != rows and now + 0.001 >= due:
            self.scanout(b'R', curtain(base, rgb, depth), self.buffer)
            self.pull[4:] = [depth, pacing.frame_due(due, now, self.period)]

    def fill_shade(self):
        preview = self.pull[2]
        preview.metrics = self.stats()
        self.pull[1] = preview.draw(self.apps, self.page)
        self.pull[3] = self.pull[1].tobytes()

    def finish_pull(self, commit):
        base, sheet, preview, rgb, rows, _ = self.pull
        # When only the lower static section is visible, give the first
        # release frame to the display before sampling live controls.
        early = commit and sheet is None and rgb is not None and rows <= 220
        if commit and sheet is None and not early:
            self.fill_shade()
            sheet, rgb = self.pull[1], self.pull[3]
        end = 480 if commit else 0
        if commit:
            if self.overlay:
                self.overlay.close()
            if self.buddy:
                self.buddy.leave(background=True)
        duration = 0.05 + 0.09 * abs(rows - end) / 480
        for t in pacing.timeline(duration, self.period):
            ease = t * t * (3 - 2 * t) if early else 1 - (1 - t) ** 3
            d = round(rows + (end - rows) * ease)
            if early and sheet is None:
                # Do not reveal the live readout band until it is populated.
                self.scanout(b'R', curtain(base, rgb, min(250, d)), self.buffer)
                self.fill_shade()
                sheet, rgb = self.pull[1], self.pull[3]
            else:
                self.scanout(b'R', curtain(base, rgb, d), self.buffer)
        if commit and sheet is None:
            self.fill_shade()
            sheet, rgb = self.pull[1], self.pull[3]
        self.pull = None
        if commit:
            self.ui.settings = True
            self.ui._hits = preview._hits
            self.ui.metrics = preview.metrics
            self.home_image = sheet
            self.output(b'R', rgb)
            self.home_status()
        else:
            self.paint_page(self.home_image)
        self.wait_lift = True

    def raise_shade(self, dx, dy, now):
        """Slide the shade back up with the finger. Nothing underneath is clickable."""
        if self.rising is None:
            if dy > -8 or -dy <= abs(dx):
                return
            self.ui.settings = False
            try:
                home, _ = self.surface(0)
                base = self.topped(self.packed(home), self.band(refresh=True))
            finally:
                self.ui.settings = True
            self.rising = [base, self.buffer, 480, 0.0]
        base, rgb, rows, due = self.rising
        n = max(0, min(480, round(480 + dy * 1.35)))
        if n != rows and now + 0.001 >= due:
            self.scanout(b'R', curtain(base, rgb, n), self.buffer)
            self.rising[2:] = [n, pacing.frame_due(due, now, self.period)]

    def finish_raise(self, commit):
        base, rgb, rows, _ = self.rising
        self.rising = None
        end = 0 if commit else 480
        for t in pacing.timeline(0.06 + 0.092 * abs(rows - end) / 480, self.period):
            n = round(end + (rows - end) * (1 - t) ** 3)
            self.scanout(b'R', curtain(base, rgb, n), self.buffer)
        if commit:
            self.ui.settings = False
            self.page = 0
            self.home()
        else:
            self.output(b'R', rgb)
        self.wait_lift = True

    def released(self, x, y, dx, dy, duration):
        nav = edge(x, y, dx, dy)
        if nav:
            if (
                nav == "home"
                and duration >= 0.55
                and not (
                    self.ui.settings
                    or self.confirm
                    or self.error
                    or (self.buddy and self.buddy.opened)
                )
            ):
                return self.overview()
            dismiss = (
                self.confirm
                or self.error
                or self.ui.settings
                or (self.buddy and self.buddy.opened)
                or (self.overlay and self.overlay.active)
            )
            if self.overlay:
                self.overlay.close()
            if self.buddy:
                if getattr(self.buddy, "sheet", ""):
                    self.buddy.dismiss()
                self.buddy.opened = False
                self.buddy.contact = None
                if nav == "settings":
                    self.buddy.leave()
            if nav == "back" and not dismiss:
                self.page = max(0, self.page - 1)
            if nav == "home":
                self.page = 0
            self.ui.settings = nav == "settings"
            self.home()
            return
        if self.error:
            self.home()
        elif abs(dx) > 55 and abs(dx) > abs(dy) and not self.ui.settings:
            self.choose("@next" if dx < 0 else "@prev")
        elif abs(dx) + abs(dy) < 38:
            if self.bar and self.bar.hit(x, y, home=True) and not self.ui.settings:
                self.choose("@jobs")
                return
            if reserved(x, y) and self.companion_allowed() and self.buddy.intercept(x, y, True):
                self.buddy.intercept(x, y, False)
                return
            if self.controls and not self.ui.settings and self.ui.target_at(x, y) == ":settings":
                self.controls.open()
                return
            theme = self.ui.theme
            action = self.ui.tap(x, y)
            if action in self.index and (dx or dy) and self.ui.target_at(x + dx, y + dy) != action:
                self.paint_page(self.home_image)
                return
            if self.ui.theme != theme:
                self.save_preferences()
            self.choose(action, exclusive=duration >= 0.75)

    def tile_center(self, name):
        pos = next(
            (
                i
                for i, row in enumerate(self.apps[self.page * 8 : self.page * 8 + 8])
                if row["id"] == name
            ),
            None,
        )
        return None if pos is None else (87 + 155 * (pos % 4), 168 + 137 * (pos // 4))

    def rgb_frame(self):
        if self.format == b'R':
            return self.buffer
        if self.format != b'Q':
            raise ValueError("Unsupported frame format")
        if self.blitter:
            try:
                return self.blitter.rgba_to_rgb(self.buffer)
            except (AttributeError, ValueError, OSError, RuntimeError):
                pass
        return self.Image.frombytes("RGBA", (640, 480), self.buffer).convert("RGB").tobytes()

    def desktop_rgb(self):
        if self.launch_surface is not None:
            pic, self.launch_surface = self.launch_surface, None
            return pic.tobytes()
        raw = self.packed(self.home_image)
        return self.topped(raw, self.band())

    def enter_page(self, item, card):
        """Open an in-process page or a launch card over the actual desktop."""
        origin = self.tile_center(item["id"])
        source = self.desktop_rgb()
        fast = self.prepare(lambda lib: lib.prepare_opening(source, card, origin))
        self.animate(lambda p: self.motion.opening(self.home_image, card, origin, p), 0.132, fast)

    def reveal_page(self, picture, center):
        source = self.desktop_rgb()
        fast = self.prepare(lambda lib: lib.prepare_returning(picture, source, center))
        self.animate(
            lambda p: self.motion.returning(picture, self.home_image, center, p),
            0.132,
            fast,
            1.0,
            0.0,
        )

    def return_page(self, last, center, first=0.0, *, shade=False, rows=0):
        # Do not retain application frames in the artwork cache.
        self.home(paint=False)
        clean = self.packed(self.home_image)
        header = self.band(refresh=True)
        target = self.topped(clean, header)
        if (shade and rows >= 480) or (not shade and first >= 1):
            # The foreground already completed its exit. Only replace the
            # static destination with the newly sampled live desktop.
            self.scanout(b'R', target, clean)
        elif shade:
            source = last if isinstance(last, bytes) else last.tobytes()
            for t in pacing.timeline(0.055 + 0.087 * (480 - rows) / 480, self.period):
                self.scanout(
                    b'R', curtain(source, target, round(480 - (480 - rows) * (1 - t) ** 3)), clean
                )
            self.scanout(b'R', target, clean)
        else:
            fast = self.prepare(lambda lib: lib.prepare_returning(last, target, center))

            def back(p):
                nonlocal last
                if isinstance(last, bytes):
                    last = self.Image.frombytes("RGB", (640, 480), last)
                return self.motion.returning(last, self.home_image, center, p)

            self.animate(back, 0.123 * (1 - first), fast, first, band=header)
            self.buffer = clean
        if self.overlay:
            self.overlay.enter(None if self.ui.settings else "pineadesk")
            self.overlay_tick()
        self.home_status()

    def release_scanner_uart(self, client):
        """Transfer the listener only to the scanner owning the foreground."""
        if (
            client is not self.current
            or client.app_id != "scan_qrcode"
            or self.ending
            or getattr(self, "uart_released", False)
        ):
            return False
        from maix import comm

        comm.rm_default_comm_listener()
        self.uart_released = True
        return True

    def hosted(self, item):
        if item["id"] != "scan_qrcode":
            return self._hosted(item)
        try:
            return self._hosted(item)
        finally:
            # The child has been reaped. Firmware 1.1.12 allows only one
            # re-registration per renderer. Local scans never spend it.
            if getattr(self, "uart_released", False) and not self.ending:
                if getattr(self, "uart_rebound", False):
                    self.ending = True
                else:
                    from maix import comm

                    self.uart_rebound = True
                    comm.add_default_comm_listener()
                    self.uart_released = False

    def _hosted(self, item):
        entered = self.switch_card is not None
        self.switch_card = None
        # The same physical display remains open through client startup and shutdown.
        observe_go = item["id"] == "minicpm_go" and not NEXT.exists()
        if self.overlay:
            self.overlay.close()
        self.calibrate()
        update_status("loading " + item["id"])
        center = self.tile_center(item["id"])
        gate = Gate(self.touch)
        gate.flow = self.flow
        # Advance the visual return immediately on a bottom-edge pull. The
        # foreground still owns gesture recognition and decides whether to exit.
        contact = None
        preview = preview_src = None
        progress = 0.0
        due_preview = 0.0
        preview_until = 0.0
        shade_rows = 0
        shade_commit = False
        draining = False
        camera_lifted = False
        recent_hold = False
        down_at = 0.0
        returning_at = None
        start_amount = 0.0
        pending_warm = None
        expire_warm = 0.0
        # Only the repeated-open path has waited on a previous capture.
        # No extra process during an ordinary visit, a recording or a still.
        burst = entered and item["id"] == "camera"

        def restore():
            nonlocal preview, preview_src, progress, shade_rows
            shade_rows = 0
            if preview and self.buffer:
                self.output(self.format, self.buffer)
            preview = preview_src = None
            progress = 0.0

        def track(x, y, down):
            nonlocal \
                contact, \
                preview, \
                preview_src, \
                progress, \
                due_preview, \
                preview_until, \
                shade_rows, \
                shade_commit
            nonlocal down_at, recent_hold
            nonlocal pending_warm, expire_warm, burst
            if down:
                burst = False
                if y < 456 and contact is None and pending_warm is not None and not preview:
                    if self.standby.spare is pending_warm:
                        self.standby.spare = None
                        pending_warm.close()
                    pending_warm = None
                    expire_warm = 0.0
                if contact is None:
                    recent_hold = False
                    down_at = time.monotonic()
                    if preview:
                        restore()
                    contact = (x, y)
                a, b = contact
                if self.overlay and self.overlay.active:
                    return
                if b < 24 and self.ui.shade:
                    # During a top swipe, reuse only the static part of the sheet.
                    # The client still commits navigation, including media cleanup.
                    gate.edge_active = item["id"] != "minicpm_go"
                    shade_commit = edge(a, b, x - a, y - b) == "settings"
                    if y - b < 8 or abs(x - a) > y - b:
                        if preview:
                            restore()
                        return
                    now = time.monotonic()
                    if now + 0.001 < due_preview:
                        return
                    rows = min(246, round((y - b) * 1.22))
                    if rows == shade_rows:
                        return
                    if preview is None:
                        if self.format not in (b'R', b'Q'):
                            return
                        preview_src = self.rgb_frame()
                        panel = self.ui.shade[1]
                        preview = lambda rows: curtain(preview_src, panel, rows)
                    self.scanout(b'R', preview(rows), self.buffer, self.format)
                    shade_rows = rows
                    due_preview = pacing.frame_due(due_preview, now, self.period)
                    return
                if b < 456:
                    return
                gate.edge_active = item["id"] != "minicpm_go"
                # Begin visible feedback after a small intentional movement.
                # The actual navigation threshold stays in navigation.edge.
                if b - y < 7 or abs(x - a) > b - y:
                    if preview:
                        restore()
                    return
                now = time.monotonic()
                if now + 0.001 < due_preview:
                    return
                if preview is None:
                    if self.format not in (b'R', b'Q') or not self.blitter:
                        return
                    preview_src = self.rgb_frame()
                    target = self.packed(self.home_image)
                    if self.buddy and self.ui.banner and not self.buddy.opened:
                        # The companion is suspended, so this needs no device
                        # access. Prepare the landing surface before lift.
                        base = self.ui.banner[1]
                        band = self.buddy.picture(base)
                        if band is not None:
                            self.pet_base, self.pet_header = base, band.tobytes()
                        if self.pet_base is base:
                            target = self.topped(target, self.pet_header)
                    preview = self.prepare(
                        lambda lib: lib.prepare_returning(preview_src, target, center)
                    )
                    if preview is None:
                        return
                recent_hold = now - down_at >= 0.55 and edge(a, b, x - a, y - b) == "home"
                t = min(0.37, (b - y) / 570.0)
                if abs(t - progress) > 0.001:
                    self.scanout(b'R', preview(t), self.buffer, self.format)
                    progress = t
                    due_preview = pacing.frame_due(due_preview, now, self.period)
                    if item["id"] == "camera" and b - y >= 24 and not expire_warm:
                        # Schedule after the first feedback. A cancelled swipe
                        # must not leave another interpreter in a long preview.
                        expire_warm = now + 3.0
                        pending_warm = self.prime_return(now)
            elif contact is not None:
                gate.edge_active = False
                if (
                    preview
                    and not shade_rows
                    and progress >= 0.102
                    and time.monotonic() - down_at >= 0.55
                ):
                    recent_hold = True
                contact = None
                if preview:
                    if shade_rows and not shade_commit:
                        restore()
                    else:
                        preview_until = time.monotonic() + 0.14

        def navigate(nav):
            if nav == "back" and self.overlay and self.overlay.active:
                self.overlay.lens.close()
                self.overlay.dirty = True
                return
            if nav == "back" and client.request_back():
                return
            client.quick_settings = nav == "settings"
            client.request_stop()

        count_due = 0.0
        owner = None

        def present(op, data):
            nonlocal fast, loading, count_due, owner
            if client.stopping or draining:
                return
            # Test mode only. Count acknowledged frames below the shade,
            # without recording sensor contents or adding per-frame file I/O.
            if (
                gate.controls
                and gate.controls.visible
                and item["id"] == "camera"
                and time.monotonic() >= count_due
            ):
                count_due = time.monotonic() + 0.24
                if (STATE / "buddy-pause").exists():
                    try:
                        marker = STATE / "qa-shade-frames.tmp"
                        marker.write_text(
                            f"{os.getpid()} {client.proc.pid} {client.frames}\n", "ascii"
                        )
                        marker.replace(STATE / "qa-shade-frames")
                    except OSError:
                        pass
            # A ready client may finish the transition early. Never queue stale loading frames.
            if not gate.enabled and not client.stopping:
                limit = start + (0.050 if fast_open else 0.115)
                while time.monotonic() < limit:
                    tick()
                    pause = min(due, limit) - time.monotonic()
                    if pause > 0:
                        time.sleep(pause)
                if self.overlay and item["id"] not in PRIVATE:
                    self.overlay.enter(item["id"])
                    if self.overlay.target:
                        gate.intercept = self.overlay_touch
                        gate.overlay = self.overlay
                if item["id"] != "minicpm_go":
                    gate.intercept = EdgeFilter(navigate, gate.intercept)
                if self.controls:
                    self.controls.bind(item)
                    gate.controls = self.controls
                    if self.wm:
                        owner = self.controls.token
                    self.prime_at = time.monotonic() + 0.22
            if not preview:
                if owner is None:
                    self.output(op, data)
                else:
                    self.output(op, data, owner=owner)
            if not gate.enabled:
                gate.enabled = True
                gate.track = track
                update_status("active " + item["id"])
                # tick() only runs before the first frame. Release its
                # full-screen RGB inputs for every hosted app at that boundary.
                fast = None
                if capture_client(item["id"]):
                    loading = None
                    self.release_animation(keep_compressed=True)
                if item["id"] == "minicpm_go":
                    import agent_bridge

                    agent_bridge.chat_shown()
                    fast = loading = None
                    self.release_animation()
                    # Full warm mode explicitly trades RAM for faster switching.
                    # Keep at most one unassigned interpreter. It starts no app.
                    if (
                        self.ui.warm
                        and not self.ui.light
                        and not self.standby.spare
                        and not self.standby.paused
                        and not self.standby.reason
                        and self.standby.memory() >= 220
                    ):
                        self.standby.after = 0
                        self.standby.maintain(True)

        def tick():
            nonlocal due, fast
            now = time.monotonic()
            if now < due:
                return
            dt = now - start
            if dt < duration:
                stride = self.period * (1 if fast else 2)
                p = min(1, (dt + stride) / duration)
                fast = self.render(
                    fast, lambda t: self.motion.opening(self.home_image, loading, center, t), p
                )
                due = pacing.next_deadline(start, stride, time.monotonic())
            else:
                if fast:
                    self.output(b'R', self.motion.waiting_rgb(fast(1.0), dt - duration))
                else:
                    self.paint(self.motion.waiting(loading, dt - duration))
                due = pacing.next_deadline(start + duration, self.period * 5, time.monotonic())

        def finish_exit(alive):
            # A Rust page closes its camera and may flush a recording *before*
            # it can send E. Cover the preview now, servicing the exit protocol
            # between display deadlines. No touches go to either surface.
            nonlocal draining, preview, preview_src, progress, shade_rows
            draining = True
            gate.track = gate.pending = None
            gate.intercept = lambda *_: (0, 0, 0)
            gate.delivered = gate.edge_active = False
            shade = client.quick_settings
            if preview and bool(shade_rows) == shade:
                duration = (
                    0.055 + 0.087 * (480 - shade_rows) / 480 if shade else 0.125 * (1 - progress)
                )
                duration = max(1, round(duration / self.period)) * self.period
                started = time.monotonic()
                for t in pacing.timeline(duration, self.period):
                    point = (
                        round(480 - (480 - shade_rows) * (1 - t) ** 3)
                        if shade
                        else progress + (1 - progress) * t
                    )
                    self.scanout(b'R', preview(point), self.buffer, self.format)
                    until = started + t * duration
                    while alive:
                        delay = until - time.monotonic()
                        if delay <= 0.001:
                            break
                        alive = client.step(present, gate, delay)
                dest = preview(480 if shade else 1.0)
            elif shade:
                # The very first pull after boot can beat the idle prefetch.
                if not self.ui.shade:
                    self.ui.warm_shade(self.apps)
                dest = self.ui.shade[1]
            else:
                dest = self.packed(self.home_image)
            self.scanout(b'R', dest, dest)
            preview = preview_src = None
            if shade:
                shade_rows = 480
            else:
                progress = 1.0
            return alive

        try:
            session = (
                self.standby.take(item["id"], managed=True)
                if getattr(self.flow, "interactive51", False)
                else self.standby.take(item["id"])
            )
            with session as client:
                self.current = client
                if item["id"] == "scan_qrcode":
                    client.request_uart = self.release_scanner_uart
                if getattr(self.flow, "interactive51", False):
                    client.agent_ticket = self.flow.ticket()
                    client.agent_watch63 = True
                elif self.flow and item["id"] == "camera":
                    client.flow = self.flow
                client.activity_page = self.activity_page
                loading = self.card(item)
                # A ready local renderer needs only the short resume transition.
                # Device-dependent pages keep the usual loading animation.
                fast_open = client.resumed or getattr(client, "native", False) is True
                duration = 0.085 if fast_open else 0.142
                fast = (
                    None
                    if entered
                    else self.prepare(
                        lambda lib: lib.prepare_opening(self.desktop_rgb(), loading, center)
                    )
                )
                start = due = time.monotonic()
                if entered:
                    start -= duration
                # No client.step (including the I ACK) until the child holding
                # the camera lease has exited. Keep animating and discard taps.
                # Go, benchmark and IMU already support concurrent handoff.
                closing = getattr(self.buddy, "closing", None)
                if (
                    closing is not None
                    and item["id"] != "minicpm_go"
                    and not can_overlap_capture(item["id"])
                ):
                    while closing.is_alive():
                        gate.read()
                        tick()
                        now = time.monotonic()
                        if now - start > 3.5:
                            raise TimeoutError("Camera release timed out")
                        closing.join(max(0.001, min(0.04, due - now)))
                    self.buddy.closing = None
                while True:
                    if self.wm:
                        self.wm.pulse()
                    if gate.controls:
                        gate.controls.tick()
                    if self.app.need_exit():
                        if gate.controls and not NEXT.exists() and gate.controls.back():
                            self.app.set_exit_flag(False)
                            continue
                        client.request_stop()
                        self.app.set_exit_flag(False)
                        if self.overlay:
                            self.overlay.close()
                    if draining or not gate.enabled:
                        # Clear queued contacts during a long media flush.
                        # The gate is muted and a fresh lift is still required.
                        gate.read()
                        if not draining and not client.stopping:
                            tick()
                    elif (
                        gate.intercept or (gate.controls and gate.controls.busy)
                    ) and not client.stopping:
                        # Only a direct read (T or Z) can receive a planned press.
                        # Never stage these events for later in the idle pump.
                        if not (
                            self.overlay
                            and self.overlay.active
                            and self.overlay.lens.mode == "local"
                            and item["id"] == "benchmark"
                        ):
                            gate.pump()
                        if (
                            not preview
                            and not client.stopping
                            and not (gate.controls and gate.controls.busy)
                        ):
                            self.overlay_tick()
                    # Go acknowledges a control-centre pull with D, not X.
                    # Finish the slide while it releases its resources too.
                    if not draining and (
                        client.quick_settings
                        or (client.stopping and item["id"] in RESOURCE_CLIENTS)
                    ):
                        alive = finish_exit(True)
                        if (
                            capture_client(item["id"])
                            and client.stopping
                            and hasattr(client, "retire_camera")
                        ):
                            # The desktop is on screen. Transfer only the IPC
                            # endpoint; input, frame ownership and WM stay here.
                            self.camera_release = client.retire_camera(alive)
                            if self.camera_release is not None:
                                break
                        if not alive:
                            break
                        continue
                    timeout = (
                        0.04
                        if gate.enabled or client.stopping
                        else min(0.04, due - time.monotonic())
                    )
                    if (
                        preview
                        and not shade_rows
                        and (client.stopping or client.leaving)
                        and not client.quick_settings
                    ):
                        now = time.monotonic()
                        if returning_at is None:
                            returning_at, start_amount = now, progress
                            due_preview = now
                        if now >= due_preview and progress < 0.91:
                            progress = min(
                                0.91, start_amount + (now - returning_at + self.period) / 0.135
                            )
                            self.scanout(b'R', preview(progress), self.buffer, self.format)
                            due_preview = pacing.frame_due(due_preview, now, self.period)
                        if progress < 0.91:
                            timeout = min(timeout, max(0.0, due_preview - time.monotonic()))
                    elif (
                        preview
                        and not contact
                        and not client.quick_settings
                        and time.monotonic() > preview_until
                    ):
                        restore()
                    if gate.enabled and not draining and not client.stopping and not preview:
                        if burst and client.frames >= 10 and time.monotonic() >= start + 1.26:
                            burst = False
                            if not contact and not (gate.controls and gate.controls.busy):
                                stamp = time.monotonic()
                                pending_warm = self.prime_return(stamp, burst=True)
                                if pending_warm is not None:
                                    expire_warm = stamp + 4.0
                        if expire_warm and time.monotonic() >= expire_warm:
                            if pending_warm is not None and self.standby.spare is pending_warm:
                                self.standby.spare = None
                                pending_warm.close()
                            pending_warm = None
                            expire_warm = 0.0
                        if gate.controls and gate.controls.busy:
                            self.activity_tick()
                        else:
                            self.bar_tick()
                            if (
                                gate.controls
                                and not gate.controls.warmed
                                and time.monotonic() >= self.prime_at
                            ):
                                gate.controls.prime()
                                self.prime_at = time.monotonic() + 0.04
                        if self.standby.spare and time.monotonic() >= self.standby.after:
                            if getattr(client, "native", False) is True:
                                spare, self.standby.spare = self.standby.spare, None
                                spare.close()
                            else:
                                self.standby.maintain(False)
                    if gate.intercept and self.overlay and self.overlay.busy:
                        timeout = 0.012
                    if gate.edge_active and not client.stopping:
                        timeout = 0.008
                    if gate.controls and gate.controls.moving:
                        timeout = min(timeout, 0.007)
                    if not client.step(present, gate, timeout):
                        break
                # A final input request and end-of-session can also coincide.
                if not draining and (
                    client.quick_settings or (client.stopping and item["id"] in RESOURCE_CLIENTS)
                ):
                    finish_exit(False)
                if client.parked:
                    self.standby.park(client)
                elif not client.finished and not client.stopping:
                    raise RuntimeError("Unexpected client exit")
            if gate.controls:
                gate.controls.bind()
                gate.controls = None
                self.panel_frame = None
            if self.overlay:
                self.overlay.close()
            if item["id"] == "minicpm_go":
                self.reload_overlay()
            if item["id"] == "app_store":
                self.refresh()
            if NEXT.exists():
                # Forward switch requests including AI operation to the session owner.
                if observe_go:
                    self.follow_once(item["id"], client)
                self.ending = True
                update_status("handoff")
                return
            self.app.set_exit_flag(False)
            update_status("returning")
            # Sample before publishing home. A contact spanning the animation
            # still needs a lift, but a fresh touch may arrive before the next
            # desktop idle poll. The worker never reads the physical device.
            if capture_client(item["id"]) and self.camera_release is not None:
                camera_lifted = not self.touch.read()[2]
            if draining:
                last = self.buffer
            elif gate.enabled and item["id"] not in RESOURCE_CLIENTS and not client.parked:
                last = preview_src if preview and preview_src is not None else self.rgb_frame()
            else:
                last = loading if loading is not None else self.card(item)
            self.ui.settings = client.quick_settings
            self.current = None
            preview = preview_src = None
            self.return_page(last, center, progress, shade=self.ui.settings, rows=shade_rows)
            if item["id"] == "minicpm_go" and client.parked and getattr(client, "card63", None):
                self.flow, client.card63 = client.card63, None
                self.queued = "@sequence"
            elif (
                item["id"] == "minicpm_go"
                and getattr(client, "open_after", None)
                and client.finished
                and not client.stopping
                and not self.ui.settings
                and not self.ending
            ):
                # Defer until Go released its camera, audio and display surfaces.
                self.queued = client.open_after
                if self.queued == "@sequence":
                    self.flow = client.flow
            elif (
                item["id"] == "camera"
                and getattr(client, "open_gallery", False)
                and not client.stopping
                and not self.ui.settings
                and not self.ending
            ):
                self.queued = "photos"
            elif recent_hold and not self.ui.settings and (client.leaving or client.stopping):
                self.queued = "@recent"
        except (OSError, ValueError, RuntimeError, KeyError, IndexError):
            if NEXT.exists():
                self.ending = True
                return
            self.app.set_exit_flag(False)
            self.warning(item)
        finally:
            # Break Gate -> track -> Gate immediately, including cancelled
            # gestures. A leftover preview must not pin a full RGB client frame.
            if item["id"] == "camera":
                try:
                    (STATE / "qa-shade-frames").unlink(missing_ok=True)
                except OSError:
                    pass
            if gate.controls:
                gate.controls.bind()
                self.panel_frame = None
            gate.controls = gate.track = gate.intercept = None
            self.current = None
            self.wait_lift = not camera_lifted
            if (
                capture_client(item["id"])
                and self.camera_release is not None
                and not self.ending
                and not self.ui.settings
                and getattr(self.ui, "warm", False)
            ):
                # Begin the usual idle library preload while camera teardown
                # drains. No application selection or device access until join.
                self.standby.after = 0
                self.standby.maintain(True)
            else:
                self.standby.after = time.monotonic() + 0.04
            # Cython shares closure storage for nested callables. Detach full
            # surfaces before any cyclic collection or standby maintenance.
            fast = loading = preview = preview_src = None
            self.collect_on_idle = True
            self.reclaim_at = time.monotonic() + 0.85

    def companion_allowed(self):
        return (
            self.buddy is not None
            and not self.current
            and not self.confirm
            and not self.error
            and not self.ui.settings
            and not self.ending
            and not (self.overlay and self.overlay.active)
        )

    def companion_tick(self):
        if not self.companion_allowed():
            if self.buddy and (self.buddy.sensor or getattr(self.buddy, "sheet", "")):
                self.buddy.leave(background=self.ui.settings)
            return
        if self.drag or self.pressed or self.pull:
            # Keep the last video frame fresh while an edge gesture is held.
            # The navigation layer still owns composition until finger-up.
            if getattr(self.buddy, "sheet", "") == "live":
                self.buddy.tick()
            return
        b = self.buddy
        # Keep draining an existing stream. Do not start a new one under a
        # finger that is still finishing the transition back to the launcher.
        if not getattr(b, "sensor", None) and (
            getattr(self, "wait_lift", False) or getattr(self, "rising", None)
        ):
            return
        busy = self.camera_busy()
        if not busy and (
            b.opened or getattr(b, "sensor", None) or time.monotonic() >= self.auto_capture_at
        ):
            b.tick()
        if b.lens_request and not busy:
            b.lens_request = False
            if self.overlay and self.overlay.target == "pineadesk" and not self.overlay._hidden():
                b.leave()
                self.overlay._press(self.format, self.buffer)
                if self.overlay.active:
                    self.output(self.format, self.buffer)
                    return
        # The pristine home surface stays in self.buffer for desktop transitions and the lens.
        if not b.opened:
            old = self.pet_header
            header = self.band(refresh=True)
            if header is None or old is header:
                return
            raw = self.packed(self.home_image)
            self.scanout(b'R', raw, raw, header=header)
        else:
            pic = b.picture(self.home_image, packed=True)
            if pic is not None:
                self.scanout(b'R', pic, self.buffer)

    @staticmethod
    def find_touch_fd():
        # Borrow the existing MaixPy descriptor for poll only. Never open a
        # second reader or consume input outside TouchScreen.read().
        try:
            if Path("/sys/class/input/event1/device/name").read_text().strip() != "hyn_ts":
                return None
            matches = [
                int(f.name)
                for f in Path("/proc/self/fd").iterdir()
                if os.path.realpath(f) == "/dev/input/event1" and int(f.name) < 1024
            ]
            if len(matches) == 1:
                return matches[0]
        except (OSError, ValueError):
            pass
        return None

    def wait_desktop(self, ms):
        if self.wm:
            self.wm.pulse()
        if self.graphics:
            sheet = self.controls
            still = (
                not sheet
                or not sheet.busy
                or (
                    getattr(sheet, "rows", 0) == 480
                    and sheet.source is None
                    and sheet.notified
                    and not sheet.moving
                    and not sheet.s[0]
                )
            )
            self.graphics.idle(
                ms >= 85
                and not self.pressed
                and not self.drag
                and not self.pull
                and not self.current
                and not self.queued
                and not self.ending
                and still
                and not (self.buddy and self.buddy.opened)
                and not (self.overlay and self.overlay.busy)
            )
        if self.pointer and self.pointer.fd is not None:
            moving = self.controls and self.controls.moving
            paused = (
                self.pressed or self.drag or self.pull or (self.controls and self.controls.busy)
            )
            sensor = None if paused or not self.buddy else self.buddy.sensor
            try:
                self.pointer.wait(min(ms, 7) if moving else ms, sensor.sock if sensor else None)
                return
            except (OSError, ValueError, TypeError, AttributeError):
                pass
        if self.core and self.core.wait(self, ms):
            return
        if self.controls and self.controls.moving:
            ms = min(7, ms)
        if (
            ms > 20
            and self.buddy
            and self.buddy.sensor
            and not self.pressed
            and not self.drag
            and not self.pull
            and not (self.controls and self.controls.busy)
        ):
            import select

            try:
                channel = self.buddy.sensor.sock
                fd = getattr(self, "touch_wait_fd", None)
                if fd is None:
                    select.select([channel], [], [], 0.014)
                else:
                    # Wake immediately on either actual contact or a sensor
                    # message. Use a tighter deadline while animating the pet.
                    delay = min(ms, 38 if self.buddy.jump > time.monotonic() else 85)
                    select.select([fd, channel], [], [], delay * 0.001)
                return
            except (OSError, ValueError, TypeError, AttributeError):
                self.touch_wait_fd = None
        pacing.wait_input(self.touch, ms)

    def start_buddy(self):
        from buddy import Buddy

        self.buddy = Buddy()

    def sample27(self):
        if self.ending:
            return None
        if self.app.need_exit():
            import agent_bridge

            agent_bridge.release()
            if NEXT.exists():
                return
            if self.controls and self.controls.back():
                self.app.set_exit_flag(False)
                return False
            if self.overlay:
                self.overlay.close()
                self.wait_lift = True
            self.app.set_exit_flag(False)
            if self.flow:
                self.flow.cancel("back")
                self.flow = None
            self.queued = self.launch_surface = None
            if self.buddy:
                if getattr(self.buddy, "sheet", ""):
                    self.buddy.dismiss()
                self.buddy.opened = False
                self.buddy.contact = None
            self.ui.settings = False
            self.page = 0
            self.home()
        if self.queued:
            # Dispatch on a fresh stack. Repeated switches must not keep
            # a previous application, camera frame or presentation closure alive.
            key, self.queued = self.queued, None
            if key == "@chat63":
                import agent_bridge

                agent_bridge.resume_chat(self)
                return False
            if key == "@sequence":
                try:
                    if self.flow and self.flow.advance(self):
                        self.queued = "@sequence"
                    else:
                        self.flow = None
                except Exception as exc:
                    if self.flow:
                        self.flow.cancel(type(exc).__name__)
                    self.flow = None
                finally:
                    self.launch_surface = None
                return False
            try:
                self.choose(key)
            finally:
                self.launch_surface = None
            return False
        try:
            import agent_bridge

            if agent_bridge.poll(self):
                return False
        except (ImportError, AttributeError, OSError, RuntimeError, ValueError, TypeError):
            pass
        moving = self.controls and self.controls.moving
        x, y, down = (
            self.touch.read0()
            if (self.pressed or moving) and hasattr(self.touch, "read0")
            else self.touch.read()
        )
        if down:
            import agent_bridge

            agent_bridge.release()
        if down and self.graphics:
            self.graphics.idle(False)
        if (
            self.controls
            and not self.wait_lift
            and not self.ui.settings
            and not self.error
            and not self.confirm
            and not self.pressed
            and not (self.buddy and self.buddy.contact)
            and not (self.overlay and self.overlay.active)
            and (self.controls.busy or (down and y < 24))
            and self.controls.input(x, y, down)
        ):
            self.activity_tick()
            # Keep calls and local preview streams alive behind the sheet. No
            # camera frame is copied to the control artwork or a saved surface.
            pet = bool(self.buddy and self.buddy.opened)
            if pet and self.controls.busy:
                self.buddy.tick()
            if not self.queued:
                self.wait_desktop(7 if self.controls.moving else 32 if pet else 85)
            return False
        system_edge = (self.pressed and reserved(*self.pressed[:2])) or (
            down and not self.pressed and reserved(x, y) and not (self.buddy and self.buddy.contact)
        )
        if (
            not system_edge
            and self.companion_allowed()
            and not self.wait_lift
            and not self.pressed
            and self.buddy.intercept(x, y, down)
        ):
            self.companion_tick()
            self.wait_desktop(18 if down else 85)
            return False
        if (
            not system_edge
            and self.overlay
            and self.overlay.target
            and not self.wait_lift
            and (not self.combined_pet() or self.overlay.lift)
        ):
            x, y, down = self.overlay_touch(x, y, down)
        # Each read is consumed once. A sheet, companion or application can
        # consume it before the native launcher tracks a new contact.
        flags = (
            int(bool(down))
            | (2 if self.wait_lift else 0)
            | (4 if self.ui.settings else 0)
            | (8 if self.drag else 0)
            | (16 if self.pull else 0)
            | (32 if self.rising else 0)
            | (64 if self.pressed and self.feedback else 0)
            | (128 if self.buddy and self.buddy.contact else 0)
            | (256 if self.pressed else 0)
        )
        return flags, x, y

    def idle27(self):
        if self.overlay and self.overlay.busy:
            pass
        elif (
            self.buddy
            and self.buddy.opened
            and getattr(self.buddy, "sheet", "") in ("talk", "live")
        ):
            # The call owns the entire screen. Refresh the launcher clock
            # after dismissal, never paint it between two video frames.
            return
        elif self.standby.paused and (self.confirm or self.error):
            self.standby.maintain(False)
        elif not self.confirm and not self.error and time.time() // 60 != self.last_clock:
            self.home()
        elif (
            not self.confirm
            and not self.error
            and not self.ui.settings
            and not self.current
            and not (self.buddy and self.buddy.opened)
            and not (self.controls and self.controls.busy)
            and self.update_meters()
        ):
            # Reuse the cached page, invalidate its RGB bytes and let band()
            # put the current pet over the refreshed header in the same frame.
            self.home_image, _ = self.surface(self.page)
            self.paint_page(self.home_image, refresh=True)
        elif not self.confirm and not self.error:
            self.prefetch()

    def after27(self, down):
        if not self.ending and not self.queued:
            if self.overlay:
                self.overlay_tick()
            self.bar_tick()
            self.companion_tick()
            if down and (self.drag or self.pull or self.rising):
                due = self.drag.get("due", 0) if self.drag else (self.pull or self.rising)[-1]
                wait = max(2, min(10, round(1000 * (due - time.monotonic()))))
            else:
                wait = 9 if down or (self.overlay and self.overlay.busy) else 85
            self.wait_desktop(wait)

    def draw27(self, op, down, a, b, dx, dy, now, dt):
        # Commands have already been ordered and de-duplicated by event_loop.h.
        if op == 1:
            self.idle27()
        elif op == 2:
            self.wait_lift = bool(down)
        elif down:
            if op & 4:
                self.pressed = (a, b, now)
                self.feedback = 0
            if op & 8:
                self.drag_to(dx, dy, now)
            elif op & 16:
                self.pull_to(dx, dy, now)
            elif op & 32:
                self.raise_shade(dx, dy, now)
            if op & 64:
                self.highlight(a, b, dt)
        elif op & 128:
            self.pressed = None
            if op & 256:
                self.finish_pull(bool(op & 1024))
            elif op & 512:
                self.finish_raise(bool(op & 1024))
            elif op & 2048:
                self.settle(dx, dt)
            else:
                if op & 4096:
                    self.paint_page(self.home_image)
                if op & 8192:
                    self.released(a, b, dx, dy, dt)
        self.after27(down)

    def run(self):
        if (
            not SAFE
            and "_pinealoop27" in sys.builtin_module_names
            and not (STATE / "strict-loop").exists()
        ):
            import _pinealoop27

            return _pinealoop27.run(self.sample27, self.draw27)
        # Recovery entry also runs on the factory interpreter without the extension.
        while not self.ending:
            sample = self.sample27()
            if sample is None:
                return
            if sample is False:
                continue
            flags, x, y = sample
            down = flags & 1
            system_edge = (self.pressed and reserved(*self.pressed[:2])) or (
                down and not self.pressed and reserved(x, y) and not (flags & 128)
            )
            if self.wait_lift:
                self.wait_lift = bool(down)
            elif down:
                if self.pressed is None:
                    self.pressed = (x, y, time.monotonic())
                    self.edge_travel = 0
                    self.feedback = 0
                self.end = (x, y)
                now = time.monotonic()
                a, b, start = self.pressed
                self.edge_travel = max(self.edge_travel, abs(x - a) + abs(y - b))
                if not system_edge:
                    self.drag_to(x - a, y - b, now)
                else:
                    if b < 24:
                        self.pull_to(x - a, y - b, now)
                    elif b >= 456 and self.ui.settings:
                        self.raise_shade(x - a, y - b, now)
                if abs(x - a) + abs(y - b) < 15:
                    self.highlight(a, b, now - start)
            elif self.pressed:
                a, b, start = self.pressed
                self.pressed = None
                dt = time.monotonic() - start
                dx, dy = self.end[0] - a, self.end[1] - b
                if self.pull:
                    self.finish_pull(edge(a, b, dx, dy) == "settings")
                elif self.rising:
                    self.finish_raise(edge(a, b, dx, dy) == "home")
                elif reserved(a, b) and self.edge_travel >= 16 and not edge(a, b, dx, dy):
                    if self.feedback:
                        self.paint_page(self.home_image)
                elif self.drag:
                    self.settle(dx, dt)
                elif self.edge_travel >= 38 and abs(dx) + abs(dy) < 38:
                    self.paint_page(self.home_image)
                else:
                    if self.feedback and abs(dx) + abs(dy) >= 38:
                        self.paint_page(self.home_image)
                    self.released(a, b, dx, dy, dt)
            else:
                self.idle27()
            self.after27(down)


def run(test=None):
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    st = os.lstat(STATE_DIR)
    if os.path.islink(STATE_DIR) or st.st_uid or st.st_mode & 0o077:
        raise RuntimeError("Unsafe runtime directory")
    timings = []

    def stamp():
        timings.append(round((time.monotonic() - ENTRY) * 1000))

    stamp()
    before = set(os.listdir("/proc/self/task"))
    if not SAFE and not test:
        import shell_core

        shell_core.arm_output()
    from maix import app, display, image, touchscreen

    created = set(os.listdir("/proc/self/task")) - before
    stamp()
    screen = display.Display(width=640, height=480)
    stamp()
    try:
        start = image.load(os.path.join(BASE, "startup.png"), image.Format.FMT_RGB888)
        if start is not None:
            screen.show(start)
        del start
    except Exception:
        pass
    stamp()
    paths()
    runtime()
    merged = False if (STATE / "strict-uart").exists() else pacing.coalesce_listener(created)
    touch = touchscreen.TouchScreen()
    stamp()
    host = Host(screen, touch, app, image)
    del screen, touch
    stamp()
    host.home()
    stamp()
    host.boot_ms = timings
    host.merged = merged
    (STATE / "session-ready").write_text(str(os.getpid()))
    try:
        if test:
            test(host)
        if host.buddy is None and not SAFE:
            try:
                host.start_buddy()
            except (OSError, ValueError, ImportError):
                pass
        host.run()
    finally:
        if host.pointer:
            host.pointer.disconnect()
        if host.camera_release is not None:
            host.camera_release.join()
        if host.graphics:
            host.graphics.idle(False)
            host.graphics.clear()
        if host.buddy:
            host.buddy.leave()
        if host.overlay:
            host.overlay.close()
        host.standby.close()
        if host.ending or NEXT.exists():
            # Finish background listeners while the previous frame is still
            # visible. The system session owns the next screen open.
            from maix import comm, key

            for finish in (comm.rm_default_comm_listener, key.rm_default_listener):
                if (
                    getattr(host, "uart_released", False)
                    and finish == comm.rm_default_comm_listener
                ):
                    continue
                try:
                    finish()
                except (OSError, RuntimeError):
                    pass
    (STATE / "inflight").unlink(missing_ok=True)


if __name__ == "__main__":
    run()
