"""Camera receipt and Photos handoff. Synthetic JPEGs, private temporary roots only."""

import io
import ctypes as C
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock, patch

from PIL import Image

SDK = Path(__file__).resolve().parents[1]
INSTALLED = __name__ == "__main__" and sys.argv[1:] == ["--installed"]
if INSTALLED:
    sys.argv.pop()
    BASE = Path("/opt/pineacam/apps16")
    sys.path[:0] = [str(BASE / "sdk"), str(BASE / "camera")]
else:
    sys.path[:0] = [str(SDK / "app"), str(SDK.parents[1] / "apps/camera/app")]
import capture_adapter as camera
import sdk_sequence as seq


class Still:
    def __init__(self, image):
        self.image = image

    def to_jpeg(self, quality):
        stream = io.BytesIO()
        self.image.save(stream, "JPEG", quality=quality)
        return NS(to_bytes=stream.getvalue)


def photos():
    page = NS(
        name="photos",
        adapter=Mock(),
        handle=1,
        press=None,
        result=None,
        labels=0,
        media_count=0,
        frames=0,
        errors=0,
        event=Mock(),
    )

    def frame():
        page.event.assert_called_once_with(5, data=b"single_capture\n1")
        w, h, pixels = page.adapter.media("@capture", 640, 480, False)
        page.media_count += 1
        canvas = Image.new("RGB", (640, 480))
        canvas.paste(Image.frombytes("RGB", (w, h), pixels), ((640 - w) // 2, (480 - h) // 2))
        return canvas.tobytes()

    page.frame = frame
    return page


class Sequence(unittest.TestCase):
    def setUp(self):
        ctx = self.enterContext
        self.root = Path(ctx(tempfile.TemporaryDirectory())).resolve()
        ctx(patch.object(seq, "PICTURES", self.root))
        ctx(patch.object(seq, "RECEIPTS", self.root / ".actions"))
        # Exercise the real JPEG publisher, including hard links. Only the
        # camera's input/thumbnail encoders and non-POSIX fsync calls are fake.
        self.camera = camera.CaptureAdapter((self.root, self.root / "videos"))
        self.addCleanup(self.camera.close)
        dev = self.camera.primary = Mock()
        dev.read.return_value = Still(Image.new("RGB", (1280, 720), (75, 155, 65)))
        self.camera.frame = object()
        self.camera.preview = Mock()
        self.page = NS(
            name="camera",
            handle=1,
            adapter=self.camera,
            frames=3,
            media_count=3,
            event=Mock(),
            press=None,
            result=None,
            errors=0,
            dirty=False,
        )

        def thumb(w, h, fmt, pixels):
            return Still(Image.frombytes("RGB", (w, h), pixels))

        ctx(
            patch.dict(
                sys.modules, {"maix": NS(image=NS(Format=NS(FMT_RGB888=1), from_bytes=thumb))}
            )
        )
        if os.name != "posix":
            ctx(patch.object(camera, "_write", lambda path, data: path.write_bytes(data)))
            ctx(patch.object(camera, "_publish", os.link))

    def once(self):
        self.assertTrue(seq.ready(self.page))
        receipt = seq.capture_once(self.page)
        self.page.event.assert_called_once_with(5, data=b"capture\nphoto")
        return json.loads(json.dumps(receipt))

    def test_claim_and_replay_are_single_shot_even_after_restart(self):
        key = "c" * 16
        with patch.object(seq, "_index", return_value=True):
            proof = seq.shutter(self.page, key)
            self.assertEqual(proof, dict(photo=key, saved=True, indexed=True))
            self.assertEqual(seq.shutter(self.page, key), proof)
            unused = Mock()
            fresh = NS(**vars(self.page))
            del fresh._sequence_attempted
            with (
                patch.object(self.camera, "capture_attempted", False),
                patch.object(self.camera, "request", unused),
            ):
                self.assertEqual(seq.shutter(fresh, key), proof)
            unused.assert_not_called()
            self.camera.primary.read.assert_called_once()
        receipt, proof = seq.verify_photo(key)
        self.assertTrue(proof["saved"])
        self.assertFalse(proof["indexed"])  # the test root is not in the real album
        self.assertNotIn(receipt["path"], json.dumps(proof))
        path = self.root / receipt["path"]
        (path.parent / "235959_999999.jpg").write_bytes(path.read_bytes())
        seq.open_photo(photos(), receipt)
        path.unlink()
        with self.assertRaisesRegex(seq.PhotoError, "photo_invalid"):
            seq.verify_photo(key)

    def test_no_ack_after_publication_recovers_the_original_inode(self):
        commit = seq._commit

        def lose_final_ack(path, **fields):
            if "saved" in fields:
                raise OSError("simulated crash")
            commit(path, **fields)

        with patch.object(seq, "_commit", side_effect=lose_final_ack):
            self.assertTrue(seq.shutter(self.page, "d" * 16)["saved"])
        receipt, _ = seq.verify_photo("d" * 16)
        path = self.root / receipt["path"]
        path.write_bytes(b"unrelated")
        with self.assertRaisesRegex(seq.PhotoError, "photo_unknown"):
            seq.verify_photo("d" * 16)
        self.camera.primary.read.assert_called_once()

    def test_ambiguous_claim_never_repeats(self):
        key = "a" * 16
        with self.assertRaisesRegex(seq.PhotoError, "photo_missing"):
            seq.verify_photo(key)
        seq._record(key, create=True).touch(mode=0o600)
        with self.assertRaisesRegex(seq.PhotoError, "photo_unknown"):
            seq.shutter(self.page, key)
        with self.assertRaisesRegex(seq.PhotoError, "photo_invalid"):
            seq.shutter(self.page, "../fake")
        self.camera.primary.read.assert_not_called()

    def test_receipt_disk_error_has_no_saved_claim(self):
        with patch.object(seq, "_commit", side_effect=OSError("disk unavailable")):
            with self.assertRaisesRegex(seq.PhotoError, "photo_unknown"):
                seq.shutter(self.page, "e" * 16)
        self.assertEqual(len(list(self.root.glob("*/*.jpg"))), 0)

    def test_preview_required_and_manual_request_takes_precedence(self):
        for obj, key, value in [
            (self.page, "name", "photos"),
            (self.page, "handle", None),
            (self.page, "dirty", True),
            (self.page, "frames", 2),
            (self.page, "media_count", 0),
            (self.page, "press", (1, 2, 3)),
            (self.page, "result", "home"),
            (self.page, "errors", 1),
            (self.camera, "frame", None),
            (self.camera, "preview", None),
            (self.camera, "primary", None),
            (self.camera, "paused", True),
            (self.camera, "work", True),
            (self.camera, "capture_attempted", True),
        ]:
            with self.subTest(key=key), patch.object(obj, key, value):
                self.assertFalse(seq.ready(self.page))
                with self.assertRaises(RuntimeError):
                    seq.capture_once(self.page)
        with patch.dict(self.camera.options, raw=1):
            self.assertFalse(seq.ready(self.page))
        self.camera.primary.read.assert_not_called()

    def test_after_borrowed_render_still_has_live_frame(self):
        # On a paired installation the actual Rust library makes the requests.
        # On a host reproduce its raster callback, keeping the real SDK and
        # adapter read / draw / borrow paths on both platforms.
        import pinea_runtime as rt

        preview, primary = self.camera.preview, self.camera.primary
        rgb = bytes((35, 88, 151)) * (512 * 288)
        preview.read.return_value = NS(width=lambda: 512, height=lambda: 288, to_bytes=lambda: rgb)

        def open_synthetic():
            self.camera.preview, self.camera.primary = preview, primary

        self.enterContext(patch.object(self.camera, "_open", open_synthetic))
        if not INSTALLED:
            lib = Mock()
            lib.pd_start.return_value = 1
            buf = C.create_string_buffer(640 * 480 * 3)

            def draw(handle, raster):
                if self.camera.frame is not None:
                    dest = rt.Bitmap()
                    self.assertEqual(raster(1, b"@camera", 7, 512, 288, C.byref(dest)), 1)
                    self.assertEqual(C.string_at(dest.data, dest.size), rgb)
                return C.addressof(buf)

            lib.pd_frame.side_effect = draw
            self.enterContext(patch.object(rt, "_lib", return_value=lib))

            def synthetic_event(page, op=0, **kwargs):
                if not op and not page.frames:
                    self.assertEqual(page.adapter.request("model", "camera"), ("vision", "ready"))
                page.dirty = True

            self.enterContext(patch.object(rt.Application, "event", synthetic_event))
        self.camera.close()
        with rt.Application("camera", adapter=self.camera) as page:
            page.frame(borrowed=True)
            for i in range(3):
                page.poll()
                self.assertTrue(page.dirty)
                self.assertFalse(seq.ready(page))
                shown = bytes(page.frame(borrowed=True))
                self.assertEqual(len(shown), 640 * 480 * 3)
                self.assertEqual((page.frames, page.media_count, page.errors), (i + 1, i + 1, 0))
                self.assertIs(page.adapter.frame, preview.read.return_value)
                self.assertEqual(seq.ready(page), i == 2)
            seq.capture_once(page)
            self.assertFalse(seq.ready(page))
            primary.read.assert_called_once_with(block_ms=950)
            with self.assertRaises(RuntimeError):
                seq.capture_once(page)
        self.assertFalse(seq.ready(page))

    def test_single_shutter_and_no_album_scan(self):
        receipt = self.once()
        path = self.root / receipt["path"]
        self.assertTrue(path.is_file() and (path.parent / ".thumbnail" / path.name).is_file())
        self.assertEqual(len(receipt["stamp"]), 5)
        self.assertFalse(seq.ready(self.page))
        with self.assertRaises(RuntimeError):
            seq.capture_once(self.page)
        self.camera.primary.read.assert_called_once()
        wrong = path.parent / "235959_999999.jpg"
        wrong.write_bytes(b"other picture")
        page = photos()
        previous = page.adapter
        with patch.object(os, "scandir", side_effect=AssertionError("Unexpected scan")):
            frame = seq.open_photo(page, receipt)
            self.assertEqual(len(frame), 640 * 480 * 3)
            previous.close.assert_called_once()
            previous.media.assert_not_called()
            with self.assertRaises(ValueError):
                page.adapter.media(str(wrong), 640, 480, False)
            self.assertEqual(page.adapter.media("@capture", 640, 480, True)[:2], (640, 480))
            with self.assertRaises(RuntimeError):
                seq.open_photo(page, receipt)
        page.adapter.close()
        self.assertIsNone(page.adapter.frame)
        self.assertIsNone(page.adapter.tile)

    def test_never_retry_after_timeout_or_stale_reply(self):
        self.camera.primary.read.return_value = None
        with self.assertRaises(RuntimeError):
            seq.capture_once(self.page)
        with self.assertRaises(RuntimeError):
            seq.capture_once(self.page)
        self.camera.primary.read.assert_called_once()
        self.page.event.assert_called_once_with(5, data=b"capture\nerror")
        self.assertFalse(list(self.root.rglob("*.jpg")))

    def test_reject_unconfirmed_or_substituted_capture(self):
        def fake(key, value, receipt):
            path = self.root / "2026-01-01" / "010101_000001.jpg"
            path.parent.mkdir()
            path.write_bytes(b"first")
            receipt.append((path, path.stat()))
            path.write_bytes(b"replacement")
            return "capture", "photo"

        self.camera.request = fake
        with self.assertRaises(RuntimeError):
            seq.capture_once(self.page)
        self.page.event.assert_not_called()

    def test_failed_view_cannot_be_reported_as_success(self):
        receipt = self.once()
        for visible in (False, True):
            page = photos()
            emit = page.frame

            def wrong():
                if visible:
                    emit()
                return bytes(640 * 480 * 3)

            page.frame = wrong
            with self.assertRaises(RuntimeError):
                seq.open_photo(page, receipt)

    def test_reject_changes_and_invalid_paths(self):
        receipt = self.once()
        for altered in (
            None,
            {},
            dict(receipt, stamp=[1] * 5),
            dict(receipt, extra=True),
            dict(receipt, path="../photo.jpg"),
            dict(receipt, path="2026-06-07/a.jpg"),
            dict(receipt, path="2026-06-07/.thumbnail/120000_123456.jpg"),
        ):
            page = photos()
            with self.assertRaises(RuntimeError):
                seq.open_photo(page, altered)
            page.event.assert_not_called()
        path = self.root / receipt["path"]
        path.write_bytes(b"changed")
        with self.assertRaises(RuntimeError):
            seq.open_photo(photos(), receipt)

    @unittest.skipUnless(INSTALLED, "Use --installed for the paired Rust library")
    def test_native_photo_page_with_temporary_jpeg_only(self):
        from pinea_runtime import Application

        receipt = self.once()
        with Application("photos", adapter=object()) as page:
            raw = seq.open_photo(page, receipt)
            self.assertEqual(page.media_count, 1)
            self.assertEqual(len(raw), 640 * 480 * 3)
            page.poll()
            self.assertFalse(page.dirty)
            page.event(1, 530, 25)
            self.assertTrue(page.dirty)
            self.assertTrue(raw != page.frame())
            self.assertTrue(page.adapter.zoom)
            page.back()
            self.assertEqual(page.result, "home")
            self.assertEqual(page.errors, 0)


if __name__ == "__main__":
    unittest.main()
