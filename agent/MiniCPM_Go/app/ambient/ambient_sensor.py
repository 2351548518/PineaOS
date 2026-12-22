"""One camera for desktop recognition, local preview and opt-in O5 video."""

import errno
import os
from pathlib import Path
import select
import socket
import struct
import sys
import time

if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.path.insert(0, str(here))
    if here.name == "ambient" and here.parent.name == "app":
        sys.path.insert(1, str(here.parent / "runtime"))
from pinea_models import COMPANION, INTERVAL, model_path
from pinea_device import acquire, release


# Sensor and hand detection target the same rate. The other models have
# independent clocks. Never set exposure via MaixPy Camera.set_fps().
HAND_INTERVAL = INTERVAL["hand"]
WAVE_REPEAT = 0.35
VIDEO_INTERVAL = 0.5
VIDEO_LIMIT = 128 * 1024
ISP_BUFFERS = 3
GESTURES = frozenset(("palm", "wave", "victory", "fist", "thumb", "point", "ok"))
# COCO class IDs of the board's YOLO26n model. In particular, skip person (0).
OBJECTS = {
    15: "cat",
    16: "dog",
    25: "umbrella",
    32: "ball",
    39: "bottle",
    41: "cup",
    46: "banana",
    47: "apple",
    58: "plant",
    63: "laptop",
    64: "mouse",
    66: "keyboard",
    67: "phone",
    73: "book",
    74: "clock",
    76: "scissors",
}
EVENTS = GESTURES | frozenset(OBJECTS.values()) | {"face", "smile"}
PACKETS = {event: event.encode("ascii") for event in EVENTS | {"ready", "alive", "error"}}
HAND_PACKETS = {
    status: b"H" + status.encode("ascii") for status in GESTURES | {"", "hand", "partial"}
}


class Engine:
    """One camera, three staggered local tasks. No frame history or face gallery."""

    def __init__(self, *, clock=time.monotonic):
        from maix import nn
        from pet_vision import Engine as Vision

        self.clock = clock
        self.hand = self.face = self.objects = None
        try:
            self.hand = Vision("hand", clock=clock, responsive=True)
            self.face = Vision("smile", clock=clock)
            self.objects = nn.YOLO26(model_path(COMPANION["object"][0]), dual_buff=False)
        except BaseException:
            self.close()
            raise
        self.interval = HAND_INTERVAL
        self.reset_observations()

    def reset_observations(self):
        """Drop a half-finished gesture and local history, retaining loaded models."""
        for model in (self.hand, self.face):
            model._reset()
        self.hand_status = ""
        self.wave_at = float("-inf")
        self.next_face = self.next_object = float("-inf")
        self.hand_seen = self.face_seen = float("-inf")
        self.palm_since = self.gesture = None
        self.previous_face = False
        self.previous_objects = set()
        self.seen = {}
        self.notified = set()
        self.quiet_after = self.clock() + INTERVAL["idle_after"]

    def close(self):
        self.objects = None
        for model in (self.hand, self.face):
            if model is not None:
                model.close()
        self.hand = self.face = None

    def _wake(self, now):
        # A hand, face or changed set of objects brings all tasks back to
        # normal speed. No pixels or motion fingerprint need to survive.
        self.quiet_after = now + INTERVAL["idle_after"]
        self.next_face = min(self.next_face, now + INTERVAL["face_active"])
        self.next_object = min(self.next_object, now + 0.50)

    def _hands(self, img, now):
        event = self.hand.ambient(img, now)
        self.hand_status = event
        gap = now - self.hand_seen
        if gap > 0.40:
            self.gesture = None
            self.palm_since = None
        if not event or event == "partial":
            self.palm_since = None
            return
        if gap > 0.40:
            self._wake(now)
        self.hand_seen = now
        if event != "palm":
            self.palm_since = None
        if event not in GESTURES:
            return
        if event == "wave":
            # Each reversal is transient. Keep a short grace period so the
            # ending palm isn't mistaken for another high five.
            self.wave_at = now
        elif event == self.gesture:
            return
        if event == "palm":
            if self.palm_since is None:
                self.palm_since = now
            if self.hand.waving(now) or now - self.palm_since < 0.14 or now - self.wave_at < 1.40:
                return
        self.gesture = event
        self._wake(now)
        return event

    def _faces(self, img, now):
        event = self.face.ambient(img, now)
        present = bool(event)
        if present != self.previous_face:
            self._wake(now)
        # Keep a visible face within the 850 ms tracking limit.
        if now >= self.quiet_after:
            self.next_face = now + (
                INTERVAL["face_background"] if present else INTERVAL["face_idle"]
            )
        else:
            self.next_face = now + (
                INTERVAL["face_active"] if present else INTERVAL["face_background"]
            )
        stable = present and self.previous_face and now - self.face_seen <= 0.9
        self.previous_face = present
        if not present:
            return
        self.face_seen = now
        if stable:
            # A smiling arrival is one event, not two successive greetings.
            if event == "smile":
                self.notified.add("face")
                self.seen["smile"] = now
            self.seen["face"] = now
            return event

    def _objects(self, img, now):
        batch = self.objects.detect(img, conf_th=0.60, iou_th=0.45)
        scores = {}
        for obj in batch:
            name = OBJECTS.get(obj.class_id)
            if name and obj.score >= 0.60 and obj.w >= 20 and obj.h >= 20:
                scores[name] = max(scores.get(name, 0), obj.score * obj.w * obj.h)
        found = set(scores)
        stable = found & self.previous_objects
        if found != self.previous_objects:
            self._wake(now)
        self.previous_objects = found
        # Confirm new arrivals quickly, then check static surroundings less often.
        self.next_object = now + (
            INTERVAL["object_confirm"]
            if found - stable
            else INTERVAL["object_idle"]
            if now >= self.quiet_after
            else INTERVAL["object_active"]
        )
        for name in stable:
            self.seen[name] = now
        # A new cup can be interesting in front of an already-seen large laptop.
        new = stable - self.notified
        if new:
            return max(new, key=lambda name: (scores[name], name)), new

    def step(self, img):
        if self.hand is None:
            raise RuntimeError("closed")
        now = self.clock()
        # A sustained detection stays latched. Brief missed frames do not
        # re-arm it. These collections can never grow beyond the vocabulary.
        for name in tuple(self.notified):
            hold = 1.8 if name == "smile" else 8.0
            if now - self.seen[name] > hold:
                self.notified.discard(name)
        gesture = self._hands(img, now)
        # Never run both slow models in one turn. A wave goes straight to
        # the desktop, while the next turn services overdue background work.
        face = item = None
        if gesture != "wave":
            if self.next_face <= now and self.next_face <= self.next_object:
                face = self._faces(img, now)
            elif now >= self.next_object:
                item = self._objects(img, now)
        cooldown = WAVE_REPEAT if gesture == "wave" else 1.5
        if gesture and now - self.seen.get(gesture, float("-inf")) >= cooldown:
            self.seen[gesture] = now
            return gesture
        if face and face not in self.notified:
            self.notified.add(face)
            self._wake(now)
            return face
        if item:
            # Only greet the most salient object of the same arrival. When
            # superseded by a gesture, wait for another fresh detection.
            name, group = item
            self.notified.update(group)
            return name


def _stop(link, timeout=0):
    # During initialization only a shutdown is expected.
    return bool(select.select([link], [], [], timeout)[0])


def _send(link, event):
    packet = PACKETS[event]
    if link.send(packet) != len(packet):
        raise BrokenPipeError()


def _preview(link, header, frame):
    """Synchronous scatter/gather. The SDK thumbnail lives through the send."""
    small = frame.resize(192, 144)
    if hasattr(link, "sendmsg"):
        try:
            pixels = small.to_bytes(copy=False)
        except TypeError:
            pixels = small.to_bytes()
        try:
            link.sendmsg((header, pixels))
        finally:
            # A non-copying SDK buffer is invalid as soon as small dies.
            del pixels
    else:
        link.send(header + small.to_bytes())


def _jpeg(frame):
    """Keep the native resolution. Never retain a borrowed SDK buffer."""
    if frame.width() != 640 or frame.height() != 480:
        return
    for quality in (80, 58, 36):
        # The existing app uses MaixPy's RGB888 -> JPEG path. Copy just the
        # compressed bytes so no SDK buffer survives a control/lease change.
        encoded = frame.to_jpeg(quality)
        data = bytes(encoded.to_bytes())
        del encoded
        if len(data) <= VIDEO_LIMIT:
            if data.startswith(b"\xff\xd8") and data.endswith(b"\xff\xd9"):
                return data
            return
        del data


def _video_packet(link, video, arrived, data):
    header = b"J" + video[1:] + struct.pack("!d", arrived)
    try:
        if hasattr(link, "sendmsg"):
            link.sendmsg((header, data))
        else:
            link.send(header + data)
    except (BlockingIOError, MemoryError):
        pass
    except OSError as exc:
        if exc.errno not in (errno.ENOBUFS, errno.EMSGSIZE, errno.ENOMEM):
            raise


class Capture:
    """One process and one lease. Release ISP settings before closing the pipe."""

    def __init__(self, camera, clock=time.monotonic):
        self.camera = camera
        self.isp = self.frames = None
        self.clock = clock
        self.warm_until = clock() + 1.2
        self.retries = 14
        self.paced = False
        self.verify = 3

    def configure(self):
        result = accelerators(self.camera)
        if result is not None:
            self.isp, self.frames = result
        elif self.retries:
            self.retries -= 1
            self.warm_until = self.clock() + 0.25

    def read(self, block_ms):
        if self.warm_until is not None and self.clock() >= self.warm_until:
            self.warm_until = None
            # The ISP publishes its sensor profile only after streaming starts.
            self.configure()
            if self.isp is not None:
                try:
                    self.paced = self.isp.apply()
                except (RuntimeError, OSError):
                    self.paced = False
        if self.frames is not None:
            try:
                image = self.frames.read(self.camera, self.verify > 0)
                if image is not None and self.verify:
                    self.verify -= 1
                return image
            except (TypeError, ValueError, RuntimeError, OSError, MemoryError):
                # An unsupported DMA layout costs a single dropped frame.
                # Never retry a failing native mapping for this camera lease.
                self.frames = None
        return self.camera.read(block_ms=block_ms)

    def release(self):
        if self.isp is not None and self.warm_until is None:
            return self.isp.reset()
        return True


def accelerators(camera):
    """Optional board-specific acceleration. Unknown firmware keeps SDK defaults."""
    isp = frames = None
    try:
        import maix

        if (
            sys.version_info[:2] != (3, 13)
            or maix.__version__ != "4.12.6"
            or camera.get_channel() != 0
            or os.path.exists("/run/pineadesk/strict-camera")
        ):
            return None, None
        with open("/proc/ax_proc/isp/status", "rb") as f:
            info = f.read(2048)
        if b"AX620E_ISP_V4.0.39" in info and b"binFileName" not in info:
            # The first status read can return just the 269-byte pipe header.
            return None
        if (
            b"AX620E_ISP_V4.0.39" not in info
            or b"/opt/etc/os04d10_sipeed_sdr_2lane_1440p30.bin" not in info
        ):
            return None, None
        import _ambient_isp as isp

        sdk = os.stat(maix._maix.__file__)
        # Release validates SHA-256. Fast check here also disables the C++
        # image bridge after a replacement of the underlying MaixPy binary.
        if (sdk.st_size, int(sdk.st_mtime)) == (13388216, 1795172252):
            import _ambient_frame as frames
    except (ImportError, OSError, AttributeError, RuntimeError, ValueError):
        pass
    return isp, frames


def serve(link, engine, camera, clock=time.monotonic):
    """Read at most one frame at a time. Never block when sending an event."""
    link.setblocking(False)
    next_frame = clock()
    heartbeat = None
    misses = 0
    preview = b""
    next_preview = next_hand = 0
    last_hand = ""
    video = b""
    epoch = discard = 0
    next_video = 0.0

    def stop(delay=0):
        nonlocal preview, next_preview, epoch, video, next_video, discard, last_hand
        if not _stop(link, delay):
            return False
        if not hasattr(link, "recv"):
            return True
        # Drain switches together. Never start encoding a queued V if v or
        # EOF is already waiting. A malformed or flooded control link closes.
        for _ in range(32):
            try:
                packet = link.recv(8)
            except BlockingIOError:
                return False
            if len(packet) == 2 and packet[:1] == b"P":
                preview = packet
                next_preview = 0
            elif packet == b"p":
                preview = b""
            elif packet == b"v" or len(packet) == 2 and packet[:1] == b"V":
                new = b"" if packet == b"v" else packet
                if video != new:
                    video = new
                    epoch += 1
                    next_video = 0.0
                    # Flush the pre-consent ISP queue, and on stop never use
                    # chat frames for local recognition or reward events.
                    discard = ISP_BUFFERS
                    if hasattr(engine, "reset_observations"):
                        engine.reset_observations()
            else:
                return True
        return True

    while True:
        deadline = next_frame if heartbeat is None else min(heartbeat, next_frame)
        if stop(max(0, deadline - clock())):
            return
        now = clock()
        if heartbeat is not None and now >= heartbeat:
            try:
                _send(link, "alive")
            except BlockingIOError:
                # A full output queue already contains live packets.
                pass
            heartbeat = now + 3
        if now < next_frame:
            continue
        generation = epoch
        frame = camera.read(block_ms=250)
        arrived = clock()
        # A configured 20 Hz pipe is the master clock. Prepare a read just
        # before the next arrival so old frames don't wait for a second timer.
        paced = isinstance(camera, Capture) and camera.paced
        if stop():
            return
        if frame is None:
            misses += 1
            if misses >= 5:
                raise RuntimeError("camera timeout")
            next_frame = clock() + 0.05
            continue
        misses = 0
        # No hand, expression or object inference runs during O5 video.
        fresh = generation == epoch and discard == 0
        if generation == epoch and discard:
            discard -= 1
        event = engine.step(frame) if fresh and not video else None
        if stop():
            return
        if heartbeat is None:
            _send(link, "ready")
            heartbeat = clock() + 3
        fresh = fresh and generation == epoch
        hand = getattr(engine, "hand_status", "") if fresh and not video else ""
        try:
            if fresh and event in EVENTS:
                _send(link, event)
            if hand != last_hand or (hand and now >= next_hand):
                link.send(HAND_PACKETS[hand])
                last_hand = hand
                next_hand = now + 0.34
        except BlockingIOError:
            pass
        if fresh and video and arrived >= next_video:
            next_video = arrived + VIDEO_INTERVAL
            try:
                data = _jpeg(frame)
            except (MemoryError, OSError, RuntimeError, TypeError, ValueError):
                data = None
            # A stop or token change received while encoding wins. The
            # receiver checks the token again for already queued packets.
            if stop():
                return
            if data and video and generation == epoch and clock() - arrived < VIDEO_INTERVAL:
                _video_packet(link, video, arrived, data)
            del data
        if preview and now >= next_preview:
            # P/p preview is always local and independent of V/v.
            # Preview congestion must never stall detection or device release.
            try:
                _preview(link, preview, frame)
            except (BlockingIOError, RuntimeError, MemoryError, ValueError):
                pass
            next_preview = now + 0.095
        del frame
        # Pace starts, not completions. Recover from minor wake-up jitter
        # without chasing a queue of missed deadlines after a long read.
        target = arrived + engine.interval - 0.006 if paced else next_frame + engine.interval
        finished = clock()
        next_frame = target if target > finished else finished + 0.001


def run(link):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if link.family != socket.AF_UNIX or link.type != socket.SOCK_SEQPACKET:
        raise ValueError("expected private control socket")
    link.setblocking(False)
    # Linux doubles SO_SNDBUF. Allow one JPEG plus two preview packets, with
    # a hard queue bound even if the desktop stops polling mid-call.
    try:
        link.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 192 * 1024)
    except OSError:
        pass
    engine = camera = None
    leases = ()
    try:
        if _stop(link):
            return
        from maix import camera as driver, image, key, comm

        comm.rm_default_comm_listener()
        key.rm_default_listener()
        if _stop(link):
            return
        leases = acquire("camera", "npu")
        engine = Engine()
        if _stop(link):
            return
        camera = driver.Camera(640, 480, image.Format.FMT_RGB888, fps=30, buff_num=ISP_BUFFERS)
        reader = Capture(camera)
        try:
            serve(link, engine, reader)
        finally:
            if not reader.release():
                raise RuntimeError("sensor reset failed")
    except (BrokenPipeError, ConnectionResetError, BlockingIOError):
        pass
    except Exception:
        try:
            _send(link, "error")
        except OSError:
            pass
    finally:
        try:
            if camera is not None:
                camera.close()
        finally:
            try:
                if engine is not None:
                    engine.close()
            finally:
                release(leases)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdecimal() or int(sys.argv[1]) < 3:
        raise SystemExit(2)
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    with socket.socket(fileno=int(sys.argv[1])) as control:
        run(control)
