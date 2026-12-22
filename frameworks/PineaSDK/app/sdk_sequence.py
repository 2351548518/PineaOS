"""One still from a live Camera page, then one read-only Photos view.

Only the desktop starts this sequence. The handoff comes from the camera's
publication receipt, never from sorting, listing or polling the photo library.
"""

from pathlib import Path
import os
import re
import stat
import json
import tempfile

PICTURES = Path("/maixapp/share/picture")
_NAME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}/[0-9]{6}_[0-9]{6}\.jpg")
_LIMIT = 16 * 1024 * 1024
RECEIPTS = Path("/var/lib/pineadesk/receipts63")


def ready(page):
    """Call after show(page.frame()). The shutter is never a simulated tap."""
    if page.name != "camera" or not page.handle or page.result or page.press is not None:
        return False
    camera = page.adapter
    return (
        not getattr(page, "_sequence_attempted", False)
        and page.frames >= 3
        and page.media_count >= 3
        and not page.dirty
        and not page.errors
        and camera.primary is not None
        and camera.preview is not None
        and camera.frame is not None
        and not camera.paused
        and not camera.work
        and not camera.options.get("raw")
        and not camera.capture_attempted
    )


def _stamp(meta):
    # Windows fstat() and lstat() disagree on ctime. Use creation time
    # there; the paired Linux board uses inode change time throughout.
    change = (
        getattr(meta, "st_birthtime_ns", meta.st_ctime_ns) if os.name == "nt" else meta.st_ctime_ns
    )
    return [meta.st_dev, meta.st_ino, meta.st_size, meta.st_mtime_ns, change]


def _read(receipt, *, decode):
    from PIL import Image

    if type(receipt) is not dict or set(receipt) != {"path", "stamp"}:
        raise ValueError("Missing camera receipt")
    rel, expected = receipt["path"], receipt["stamp"]
    if (
        type(rel) is not str
        or not _NAME.fullmatch(rel)
        or type(expected) is not list
        or len(expected) != 5
        or any(type(n) is not int for n in expected)
        or not 0 < expected[2] <= _LIMIT
    ):
        raise ValueError("Invalid camera receipt")
    path = PICTURES / rel
    if path.resolve(strict=True) != path:
        raise ValueError("Unexpected picture location")
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or _stamp(meta) != expected:
            raise ValueError("Changed photo")
        if os.name == "posix" and os.readlink(f"/proc/self/fd/{stream.fileno()}") != str(path):
            raise ValueError("Unexpected file descriptor")
        stream.seek(-2, os.SEEK_END)
        if stream.read(2) != b"\xff\xd9":
            raise ValueError("Incomplete JPEG")
        stream.seek(0)
        frame = None
        with Image.open(stream, formats=["JPEG"]) as im:
            if min(im.size) < 2 or im.width * im.height > 4_600_000:
                raise ValueError("Invalid picture size")
            if decode:
                im.draft("RGB", (640, 480))
                im.thumbnail((854, 480), Image.Resampling.BILINEAR)
                frame = im.convert("RGB")
        if _stamp(os.fstat(stream.fileno())) != expected or _stamp(path.lstat()) != expected:
            raise ValueError("Photo replaced while reading")
    return frame


def capture_once(page, *, publication=None):
    """Return a JSON-compatible receipt for the JPEG just committed by this page.

    Mark the attempt before entering the camera adapter. A failed or interrupted
    save is never retried automatically, even if the caller polls again.
    """
    if not ready(page):
        raise RuntimeError("Camera preview not ready or already used")
    page._sequence_attempted = True
    published = [] if publication is None else publication
    try:
        reply = page.adapter.request("capture", "photo", receipt=published)
        if reply != ("capture", "photo") or len(published) != 1:
            reason = b"space" if reply == ("capture", "space") else b"error"
            page.event(5, data=b"capture\n" + reason)
            raise RuntimeError("Camera did not confirm a saved picture")
        target, origin = published[0]
        stamp = _stamp(target.lstat())
        # The last hard link from the camera's temporary directory has gone;
        # ctime changed, while device, inode, size and mtime must still match.
        if stamp[:4] != _stamp(origin)[:4]:
            raise ValueError("Unexpected published inode")
        receipt = {"path": target.relative_to(PICTURES).as_posix(), "stamp": stamp}
        _read(receipt, decode=False)
        page.event(5, data=b"capture\nphoto")
        return receipt
    except (ValueError, TypeError, OSError, AttributeError, OverflowError) as exc:
        raise RuntimeError("Could not verify saved picture") from exc


class PhotoError(RuntimeError):
    """No path, pixel or user-provided text in the public error."""


def _record(key, create=False):
    if not isinstance(key, str) or not re.fullmatch(r"[a-f0-9]{16}", key):
        raise PhotoError("photo_invalid")
    if create:
        RECEIPTS.mkdir(mode=0o700, exist_ok=True)
    meta = RECEIPTS.lstat()
    if (
        not stat.S_ISDIR(meta.st_mode)
        or RECEIPTS.resolve(strict=True) != RECEIPTS
        or (os.name == "posix" and (meta.st_uid or meta.st_mode & 0o077))
    ):
        raise PhotoError("photo_invalid")
    return RECEIPTS / key


def _sync(folder):
    if os.name != "posix":
        return
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _commit(path, **fields):
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            json.dump(fields, f, ensure_ascii=True, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        _sync(path.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


class _Publication(list):
    def __init__(self, path):
        super().__init__()
        self.path = path

    def prepare(self, target, origin):
        _commit(
            self.path,
            prepared={"path": target.relative_to(PICTURES).as_posix(), "stamp": _stamp(origin)},
        )


def _index(receipt):
    """Ask the real Rust gallery to find this file using its own bounded scan."""
    import ctypes as C

    try:
        lib = C.CDLL(str(Path(__file__).resolve().parents[1] / "photos/libapp.so"))
        check = lib.pd_has_photo63
        check.argtypes = [C.c_char_p, C.c_size_t] + [C.c_uint64] * 4
        check.restype = C.c_int
        name = receipt["path"].encode("ascii")
        return check(name, len(name), *receipt["stamp"][:4]) == 1
    except (OSError, AttributeError, ValueError):
        return False


def verify_photo(key, *, index=True):
    """Reconcile a missing ACK by lookup only. Never poll for a 'latest' JPG."""
    try:
        path = _record(key)
        st = path.lstat()
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or st.st_size > 1024
            or (os.name == "posix" and (st.st_uid or st.st_mode & 0o077))
        ):
            raise PhotoError("photo_invalid")
        raw = path.read_bytes()
    except FileNotFoundError as exc:
        raise PhotoError("photo_missing") from exc
    except OSError as exc:
        raise PhotoError("photo_unknown") from exc
    if not raw:
        raise PhotoError("photo_unknown")
    preparing = False
    try:
        record = json.loads(raw)
        preparing = set(record) == {"prepared"}
        if preparing:
            receipt = record["prepared"]
            rel = receipt["path"]
            if not _NAME.fullmatch(rel):
                raise ValueError("invalid name")
            target = PICTURES / rel
            current = _stamp(target.lstat())
            if current[:4] != receipt["stamp"][:4]:
                raise ValueError("wrong file")
            receipt["stamp"] = current
        else:
            receipt = record["saved"]
        _read(receipt, decode=True)
        indexed = _index(receipt) if index else False
        if _stamp((PICTURES / receipt["path"]).lstat()) != receipt["stamp"]:
            raise ValueError("photo changed")
        return receipt, dict(photo=key, saved=True, indexed=indexed)
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
    ) as exc:
        raise PhotoError("photo_unknown" if preparing else "photo_invalid") from exc


def shutter(page, key):
    """Claim before touching hardware. Every duplicate is a read-only lookup."""
    try:
        path = _record(key, create=True)
        if not ready(page):
            if path.exists():
                return verify_photo(key)[1]
            raise PhotoError("no-preview")
        _sync(path.parent.parent)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return verify_photo(key)[1]
        os.close(fd)
        _sync(path.parent)
        try:
            receipt = capture_once(page, publication=_Publication(path))
            _commit(path, saved=receipt)
        except (OSError, RuntimeError, ValueError):
            # An interrupted acknowledgement may still have a recoverable
            # publication. Check that same inode without replaying the command.
            pass
        return verify_photo(key)[1]
    except OSError as exc:
        raise PhotoError("photo_unknown") from exc


class _Single:
    """Hold a bounded preview, not a filename or gallery worker."""

    def __init__(self, frame):
        self.frame = frame
        self.zoom = self.tile = None
        self.drawn = 0

    def media(self, key, w, h, zoom):
        from PIL import Image, ImageOps

        if key != "@capture" or (w, h) != (640, 480) or self.frame is None:
            raise ValueError("Unexpected single-photo request")
        if self.tile is None or self.zoom != zoom:
            scale = ImageOps.fit if zoom else ImageOps.contain
            image = scale(self.frame, (w, h), method=Image.Resampling.BILINEAR)
            self.tile = (*image.size, image.tobytes())
            self.zoom = zoom
        self.drawn += 1
        return self.tile

    def close(self):
        self.frame = self.tile = None


def open_photo(page, receipt):
    """Before the first tick or frame, switch Photos to its private one-image view.

    Return the verified RGB888 first frame for reveal_page. On any failure the
    caller must leave this page, never fall through to the ordinary gallery.
    """
    if (
        page.name != "photos"
        or not page.handle
        or page.result
        or page.press is not None
        or page.labels
        or page.media_count
        or page.errors
        or getattr(page, "_sequence_attempted", False)
    ):
        raise RuntimeError("Expected a fresh Photos page")
    page._sequence_attempted = True
    try:
        one = _Single(_read(receipt, decode=True))
        previous, page.adapter = page.adapter, one
        if hasattr(previous, "close"):
            previous.close()
        # This command drops the scan queue before any Tick can open a folder.
        # The Rust view receives a fixed media token. No path crosses the ABI.
        page.event(5, data=b"single_capture\n1")
        raw = page.frame()
        if (
            page.errors
            or page.result
            or page.media_count != 1
            or one.drawn != 1
            or one.tile is None
            or one.zoom
            or type(raw) is not bytes
            or len(raw) != 640 * 480 * 3
        ):
            raise ValueError("Single-photo mode unavailable")
        w, h, rgb = one.tile
        row = h // 2
        start = (((480 - h) // 2 + row) * 640 + (640 - w) // 2) * 3
        if raw[start : start + 3 * w] != rgb[row * 3 * w : (row + 1) * 3 * w]:
            raise ValueError("Photo was not rendered")
        return raw
    except (ValueError, TypeError, OSError, AttributeError, OverflowError) as exc:
        raise RuntimeError("Could not display saved picture") from exc
