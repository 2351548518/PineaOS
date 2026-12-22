"""Offline integration tests. Only opens synthetic files in a fresh temporary directory."""

import base64
import os
import sys
import tempfile
import time
import unittest
import zlib
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "frameworks/PineaSDK/app"))
from pinea_hal import device
from gallery_adapter import GalleryAdapter, _duration, _tracks, FRAME_BYTES


# Same synthetic 2 s teal clip as below, with a synthetic 24 kHz mono AAC
# marker only between 1.0 and 1.24 s. Routed exclusively to FakeSpeaker.
SOUND_MOVIE = zlib.decompress(
    base64.b64decode(
        b"eNrVVgtU01UYv3vwGI+NAeoQ3CbMTEMCJAJbvCsekpqGmrw2/n+Q3NjYBoEmzEyZivLQMNRMEzsallIp"
        b"PihmWD7C1JMPIuJxzFcqjdBS1Oj773G8G2aPU6fTPfe3/72/77uv737fd4cQEmZripW5aoUcITqivoBg"
        b"SWFWkFwZEoSQY6NcoShECMnkhXMJZFUYlxFyOIloiKr3C81ay7YfhR5aGFDDNSrJPGinauYZ12QMnQ3W"
        b"RQ9f54HrbgJkGrsiktCo4etDytSa+yPM8xrH0hvkRK4EGkI5YXt2MaAIvXjI2Jkwl5CpLJLCXILENVOg"
        b"r4iX5BEyktKhp8pz87Kh4VkoN06Kb1NEmGQ+hIrMxo7hUqCSCU1tuo9aI5VBe69aoyYwnW3Upf2OKaiD"
        b"Z6J4+MZbNIZNBv3Q4ICgoICgwEChLFdaFBwago3gDQ7CbwBoxdJi9E6DPWhEDnzbnUL1cdSVMKmfInH8"
        b"Oi0NMed+xTkC2m5KiVppXp+Cp1SjMhvXboNlXrXGaHjLPvmImgp04Tw4TwHOqs6y4SwoB9l8bL8wD3oG"
        b"4PQfQKfWZCnu78PxLkKsBMAcQC5gAWAZYD1gO+AA4DjgW8B1wB2YxhXgjZAz3KnzObjyeoRcbyPEdgB4"
        b"AcYCwgHPAWYDIEDYxYAVgFoA6DO3PyRw6A8IHBrtrwfsQwKHaR7LHP37gZOmR6hZ+6DAUSsK8nDN6dAn"
        b"7gcOo9UcOG5qudWkfyJoGJXmoCmxCZo8yHKSIcemITfLVqGEkmrC6JgMrVY7BuzIhO+IqGFGYYQWIW6y"
        b"HTB2Ho4pF5A9tGh0a9c36VDmwFyf0nnc7PrUDkGHNgNzd28bd6ebQbWZGG+H8fYY74DxjhjPwnhnjHfB"
        b"eFeMZ2M8B+PdMJ6L8e4Y74nxwzB+OMaPwHgexnthPG4LH4wfhfF8jBdg/GmbNBFo3gvzX0I6oAcAYY/m"
        b"AqSUZwNO/YNrlGPpBs7qeAmuNRowHQBvDwvWYy0BrAZsBXwE+BwAaYV1AfALpBrwGyewvdMYcAMIO2fY"
        b"s8tuuG5IGWy4T7YfAJ4TdixgGgD8kl0AWAx4A7AFAPpopDpHSVCGVilkMssdGJ8OH7U0h3oMLBKa2frU"
        b"V1JAaKi4my0nNZb4G40nA0ggKolSKcMTgn+uKeOItmsUCmPAS4yDjYELz1k2PGcTqdeMcvlsFQmmsGuX"
        b"g1InHVm9dogeGEX5dTSpe30Sdzmic/P1KCo4DDmGHLWUc2kFf1zTaTyhAwUq+KLXCUMXXbNmoiaZGFMv"
        b"c5KtXGsl3zRErreSd9vK16MhjBAfsT5qiDzTSq4dIjftIcrco9ZH11bvmsReXH9loKR5W/PeMd0CF27f"
        b"KweW3eSXJz3hX/H0N9UdWbqB0s9ETWWnj9zyXlN9dYN/hbjd/ft1vuLnHk1aJI3vK68KGKbza/40aV5q"
        b"xZZ9mx8P7/spYk5PXdPKpm5kMHxwOoXL/SJyyuFL1yL6r6xNI9NmnP1BrRyXEe4b/coEGT1xaSIZM1NZ"
        b"28bU0mc+elIZzIrf/3yBl2dY+ey6/F1Hiryb3Q3pPjUxPeODlymTqyYMn1rje2W8KuEZckNixg91L7f5"
        b"SQ+O/Fh3fNWzTjumdXi1Ea/5xnqNdhbQe+07l/RzOkqfut2Vpo9ulIz65GrGxrtrd0pPXsyvGPnzFE1f"
        b"3viegjHL2/fseC/8BX8iJ39iQ92mY8ffImdtuxDfID1TP114KDTsfHkrZylP4rc4NNK1onShw61bsgV3"
        b"LkcebsmKbBr9q8mQ1NUhQ6DubAp32v7WLn6XoXTF8aS1on2i6jjBuEsbi09tWtR/4l7wnqia+m9FT4a9"
        b"WuSR/uWO/V/WFIPsL9YSk7dQvoFuBFYND/mwvrh2Z8PNsAMHqlP3iWJQZWXtu+vkfZ8mXxzbuddLwK5O"
        b"q0zxSA752qYyX39QaXV3d/ew0dXDOrqfYxqavsvJ2Hxz/pmO6qQqUXX0jQFx/wnxsfzB2eceieNffUQ8"
        b"+V0G/28cCGq3OcIo7/SfWnmWqE89LF7YReYtmFn72MrvDq311TO4ZWVtB3lu43UR41hnHckA7ud1G+Pi"
        b"Tgo+uTyQx97TgVwCxeI7kI95fD6/Tcvg8Irmw7QzJD0/ZiJGO5/fi1B9bMu5TETfwuHAX7ZRLcbO+5xu"
        b"mnD1qjOixjM3ml5a2NxJXk0vbbw+eKLz3ta+wYGPbp5PeGLgUNmPaP379SX7cjJb9ZHBqLffe1ZZ59vK"
        b"nUnOMxKnbWXZrxGNnFqZS7JY9vY1Gbcjxw0ETqzuSp7s9/1wwe7K/KOVPEPpAmGLR5jOk8dr6O413Dt/"
        b"vQj1Gn7tv148sDuUnuA7XfBewoU1dmPfmRrSm9hdcHSs5JhodVnE8hLX/SuKfknYJb0bITHcLmu5KOC8"
        b"uTBjlqnOOdgYq7A/Rf0BsGtKiqupeuwFKlkq8ezU/b/LTkKH3wAMHURn"
    )
)


class FakeSpeaker:
    def __init__(self, outputs):
        self.stdin = self
        self.blocks = []
        self.closed = self.reaped = False
        outputs.append(self)

    def write(self, data):
        if self.closed:
            raise BrokenPipeError()
        self.blocks.append((time.monotonic(), data))
        return len(data)

    def close(self):
        self.closed = True

    def kill(self):
        self.closed = True

    def wait(self, timeout=None):
        self.reaped = True
        return 0


# Generated once on the development host, so the board needs no encoder or lavfi:
# ffmpeg -f lavfi -i color=c=teal:size=160x96:rate=15:duration=2 -c:v libx264
#        -preset ultrafast -bsf:v filter_units=remove_types=6 -pix_fmt yuv420p
#        -movflags faststart -an sample.mp4
MOVIE = zlib.decompress(
    base64.b64decode(
        b"eNrFUk9LG0EUf5tolSBUwWIPQVbIsQ1uGkIRhdg/kEOvFYRassnsmsWd7Lo7WWJPFnoopZ9gtweP9hv0"
        b"mEML6kF6K/Rkbx76HeKbSXYyxn9HH/Pm/d7Mm9+8mfcAQLfZnu+EHgXIALeoJTNqGtQvGwDZmHpeBAAu"
        b"jVoELkn2HGDqN2jAx0i0y1HjfhVulQyOXywwdxC/YzvizuxVNrwXbr/n2nsPUOvCLViEhWjzlhuy0Ykh"
        b"rzibWaPEMRHolIy/fRW1C29/Cudpi7hBuhM5xFIjN9D3amabuBaP0c6p07YRzEdUkKppFshgL08Cy1ae"
        b"MdMJXH2AtcOQNVzEP0IWEiXmkBfthq/gD69DDW0tjXj0BuMrpaJhFI3lZd11Gt1SpayceNzv41zEqJfa"
        b"i16u/w8WttH+zVV6r3hJJvjUXa3F+xpMtE4fHmH0rG+G/vB+rvMNFgw/d/Jbyhsy8fFpnovAqTAW36Ou"
        b"c83jWnNsbXFov+LeByVfvv4aNXcPirk3vVGe2RO0Zocw3jyb1BKWy5LaKNhcgen7rlqmJ86gGwvfmeeJ"
        b"RjDFYVFQrJiNFXvGC4butB1Y2GmaRzEI/XXr86eVuS+QmdvtQbX0HKbLx6n82ercPd4jyYP1WK98/D9A"
        b"1ZUU1SXal+hAop5EZylKQCJdIsmXSL5E8iWSL5F8ieSLJV8s+e4hvws+Ievk"
    )
)


class AdapterTest(unittest.TestCase):
    @staticmethod
    def clean_temp(td):
        # Windows may defer releasing a just-terminated decoder's file lock.
        for _ in range(10):
            try:
                td.cleanup()
                return
            except PermissionError:
                if os.name != "nt":
                    raise
                time.sleep(0.05)
        td.cleanup()

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(self.clean_temp, td)
        self.root = Path(td.name).resolve()
        self.pics, self.clips = self.root / "picture", self.root / "video"
        self.pics.mkdir()
        self.clips.mkdir()
        self.photo = self.pics / "test.png"
        self.movie = self.clips / "test.mp4"
        self.movie.write_bytes(MOVIE)
        self.outputs = []
        self.adapter = GalleryAdapter(
            self.pics, self.clips, speaker_factory=lambda: FakeSpeaker(self.outputs)
        )
        self.addCleanup(self.adapter.close)

    def wait_for(self, event, value=None, timeout=8):
        deadline = time.monotonic() + timeout
        seen = []
        while time.monotonic() < deadline:
            data = self.adapter.read()
            if data:
                if data[0] == event and (value is None or data[1] == value):
                    return data[1]
                seen.append(data)
                if data in (("video_state", "error"), ("video_state", "unsupported")):
                    self.fail(f"decoder failed {data!r}")
            time.sleep(0.01)
        self.fail(f"timed out waiting for {event}={value}, received {seen[-8:]}")

    def media(self, path, w=194, h=115, zoom=False):
        image = self.adapter.media(str(path), w, h, zoom)
        if image is None:
            self.wait_for("media_ready")
            image = self.adapter.media(str(path), w, h, zoom)
        return image

    def test_still_and_file_replacement(self):
        Image.new("RGB", (320, 200), "red").save(self.photo)
        image = self.media(self.photo)
        self.assertEqual(image.mode, "RGB")
        self.assertEqual(image.size, (194, 115))
        self.assertEqual(image.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(self.media(self.photo, 608, 258).size, (413, 258))
        self.assertEqual(self.media(self.photo, 640, 480, True).size, (640, 480))
        Image.new("RGB", (300, 100), "blue").save(self.photo)
        self.assertEqual(self.media(self.photo).getpixel((0, 0)), (0, 0, 255))

    def test_corrupt_still_and_bounded_cache(self):
        self.photo.write_bytes(b"truncated")
        self.assertIsNone(self.media(self.photo))
        self.assertIsNone(self.adapter.media(str(self.photo), 194, 115, False))
        self.assertIsNone(self.adapter.media(str(self.photo), 640, 480, True))
        self.assertFalse(self.adapter._jobs)
        self.assertEqual(len(self.adapter._ignored), 1)
        Image.new("RGB", (100, 80), "red").save(self.photo)
        self.assertEqual(self.media(self.photo).getpixel((0, 0)), (255, 0, 0))
        for n in range(12):
            p = self.pics / f"many{n}.jpg"
            Image.new("RGB", (64, 64), "red").save(p)
            self.assertIsNotNone(self.media(p, 640 if n % 3 else 194, 480, True))
        self.assertLessEqual(len(self.adapter._cache), 10)
        pixels = sum(v.width * v.height for v in self.adapter._cache.values() if v)
        self.assertLessEqual(pixels, 700000)

    def test_path_and_boundaries(self):
        outside = self.root / "outside.mp4"
        outside.write_bytes(MOVIE)
        hidden = self.clips / ".pineadesk-trash"
        hidden.mkdir()
        (hidden / "test.mp4").write_bytes(MOVIE)
        (self.pics / "mixed.mp4").write_bytes(MOVIE)
        with self.photo.open("wb") as stream:
            stream.truncate(16 * 1024 * 1024 + 1)
        for path in (
            outside,
            self.photo,
            self.pics / "mixed.mp4",
            hidden / "test.mp4",
            self.clips / ".." / "outside.mp4",
            "https://invalid.local/test.mp4",
        ):
            self.assertIsNone(self.adapter._item(str(path)))
            self.assertEqual(
                self.adapter.request("video_play", str(path)), ("video_state", "unsupported")
            )
        self.assertIsNone(self.adapter.media(str(self.movie), 641, 480, False))
        self.assertIsNone(self.adapter.media(str(self.movie), 0, 480, False))
        self.assertIsNone(self.adapter.read())

    def test_camera_date_subfolders_and_fullscreen_fit(self):
        date = "2026-03-08"
        day_photo = self.pics / date / "092409_081702.jpg"
        day_movie = self.clips / date / "174651_114280.mp4"
        day_photo.parent.mkdir()
        day_movie.parent.mkdir()
        Image.new("RGB", (640, 360), "teal").save(day_photo)
        day_movie.write_bytes(MOVIE)
        self.assertEqual(self.media(day_photo, 640, 480, False).size, (640, 360))
        self.assertEqual(self.media(day_photo, 640, 480, True).size, (640, 480))
        self.assertIsNotNone(self.media(day_movie))
        self.assertEqual(self.outputs, [])

    def test_links(self):
        try:
            os.link(self.movie, self.clips / "alias.mp4")
        except OSError:
            self.skipTest("hard links unavailable")
        self.assertIsNone(self.adapter._item(str(self.movie)))
        if os.name == "posix":
            target = self.root / "other.mp4"
            target.write_bytes(MOVIE)
            (self.clips / "link.mp4").symlink_to(target)
            self.assertIsNone(self.adapter._item(str(self.clips / "link.mp4")))

    def test_bad_mp4(self):
        with self.movie.open("rb") as fp:
            self.assertAlmostEqual(_duration(fp, len(MOVIE)), 2)
        for data in [
            b"failure",
            MOVIE.replace(b"avc1", b"zzzz"),
            MOVIE[:70],
            b"\0\0\0\1moov" + b"\xff" * 8,
        ]:
            self.movie.write_bytes(data)
            with self.movie.open("rb") as fp, self.assertRaises(ValueError):
                _duration(fp, len(data))
        if self.adapter._ffmpeg:
            self.adapter.request("video_play", str(self.movie))
            self.wait_for("video_state", "unsupported")

    def play(self):
        self.assertIsNotNone(self.adapter._ffmpeg, "FFmpeg required")
        self.assertEqual(
            self.adapter.request("video_play", str(self.movie)), ("video_state", "starting")
        )
        self.wait_for("video_state", "playing")

    def test_preview_pause_seek_resume_end_replay_and_stop(self):
        poster = self.media(self.movie)
        self.assertIsNotNone(poster)
        self.assertEqual(poster.size, (194, 115))
        self.play()
        self.assertEqual(self.adapter.request("video_pause", ""), ("video_state", "paused"))
        frame = self.media(self.movie, 640, 480)
        self.assertEqual(frame.size, (640, 384))
        self.assertLess(frame.getpixel((0, 0))[0], 10)
        self.assertGreater(frame.getpixel((0, 0))[1], 100)
        self.assertEqual(self.adapter.request("video_seek", "500"), ("video_pos", "500"))
        self.wait_for("video_state", "paused")
        self.wait_for("video_pos", "500")
        time.sleep(0.15)
        self.assertIsNone(self.adapter.read())
        self.assertEqual(self.adapter.request("video_resume", ""), ("video_state", "playing"))
        self.wait_for("video_state", "ended")
        self.assertIsNotNone(self.media(self.movie, 608, 258))
        self.play()
        self.adapter.request("video_seek", "1000")
        self.wait_for("video_state", "ended")
        self.adapter.request("video_stop", "")
        self.assertIsNone(self.adapter._movie)
        self.assertIsNone(self.adapter._image)
        self.assertIsNone(self.adapter._proc)

    def test_immediate_stop_and_close_while_paused(self):
        for _ in range(4):
            self.adapter.request("video_play", str(self.movie))
            self.adapter.request("video_stop", "")
        self.play()
        self.adapter.request("video_pause", "")
        proc = self.adapter._proc
        self.assertIsNotNone(proc)
        self.adapter.close()
        self.adapter.close()
        self.assertIsNotNone(proc.poll())
        self.assertFalse(self.adapter._worker.is_alive())
        self.assertIsNone(self.adapter.read())
        self.assertIsNone(self.adapter.media(str(self.movie), 640, 480, False))

    def test_av_timeline_and_output_release(self):
        self.movie.write_bytes(SOUND_MOVIE)
        with self.movie.open("rb") as handle:
            self.assertEqual(_tracks(handle, len(SOUND_MOVIE)), (2.0, True))
        self.assertIsNotNone(self.media(self.movie))
        self.assertEqual(self.outputs, [])
        self.assertIsNone(self.adapter._pcm)
        self.play()
        self.wait_for("video_state", "ended")
        self.assertEqual(len(self.outputs), 1)
        out = self.outputs[0]
        self.assertTrue(out.closed and out.reaped)
        self.assertIsNone(self.adapter._speaker)
        self.assertIsNone(self.adapter._pcm)
        self.assertEqual(len(out.blocks), 30)
        self.assertTrue(all(len(data) == FRAME_BYTES for _, data in out.blocks))
        # Signal should be near the midpoint, never at startup or end.
        peaks = [max(abs(n) for n in memoryview(block).cast("h")) for _, block in out.blocks]
        self.assertLess(max(peaks[:13]), 250)
        self.assertGreater(max(peaks[15:19]), 300)
        self.assertLess(max(peaks[21:]), 250)
        self.assertGreater(out.blocks[-1][0] - out.blocks[0][0], 1.7)

    def test_paused_seek_and_mute_do_not_play(self):
        self.movie.write_bytes(SOUND_MOVIE)
        self.play()
        self.assertEqual(self.adapter.request("video_pause", ""), ("video_state", "paused"))
        self.assertTrue(self.outputs[0].closed and self.outputs[0].reaped)
        old = self.adapter._pcm
        self.adapter.request("video_seek", "500")
        self.wait_for("video_state", "paused")
        self.wait_for("video_pos", "500")
        self.assertIsNotNone(old.poll())
        self.assertEqual(len(self.outputs), 1)
        self.adapter.request("video_resume", "")
        self.wait_for("video_pos")
        out = self.outputs[-1]
        self.assertEqual(len(self.outputs), 2)
        self.assertGreater(max(abs(n) for n in memoryview(out.blocks[0][1]).cast("h")), 300)
        self.assertEqual(self.adapter.request("video_mute", "1"), ("video_audio", "muted"))
        self.assertTrue(out.closed and out.reaped)
        self.wait_for("video_pos")
        self.assertEqual(len(self.outputs), 2)
        self.assertEqual(self.adapter.request("video_mute", "0"), ("video_audio", "ready"))
        self.wait_for("video_pos")
        self.assertEqual(len(self.outputs), 3)
        active = self.adapter._pcm
        self.adapter.close()
        self.assertTrue(all(o.closed and o.reaped for o in self.outputs))
        self.assertIsNotNone(active.poll())

    def test_speaker_lease_denied_without_blocking_video(self):
        self.movie.write_bytes(SOUND_MOVIE)
        with patch.object(device, "acquire", side_effect=OSError) as grant:
            self.adapter.request("video_play", str(self.movie))
            self.wait_for("video_audio", "unavailable")
            self.wait_for("video_pos")
            grant.assert_called_once_with("speaker")
            self.assertEqual(self.outputs, [])

    def test_speaker_lease_follows_output_lifetime(self):
        lease = object()
        with (
            patch.object(device, "acquire", return_value=lease) as grant,
            patch.object(device, "release") as release,
        ):
            self.movie.write_bytes(SOUND_MOVIE)
            self.play()
            self.wait_for("video_pos")
            grant.assert_called_once_with("speaker")
            self.adapter.request("video_pause", "")
            self.adapter.request("video_stop", "")
            release.assert_called_once_with(lease)
            self.assertTrue(self.outputs[0].reaped)

    def test_speaker_open_error_releases(self):
        self.adapter._speaker_factory = Mock(side_effect=FileNotFoundError)
        with patch.object(device, "acquire") as grant, patch.object(device, "release") as release:
            self.assertRaises(FileNotFoundError, self.adapter._open_speaker)
            release.assert_called_once_with(grant.return_value)
            self.assertIsNone(self.adapter._speaker_lease)

    def test_missing_audio_device_does_not_interrupt_video(self):
        self.movie.write_bytes(SOUND_MOVIE)

        def missing():
            raise FileNotFoundError()

        self.adapter._speaker_factory = missing
        self.adapter.request("video_play", str(self.movie))
        self.wait_for("video_audio", "unavailable")
        self.wait_for("video_pos")
        self.assertIsNone(self.adapter._pcm)
        self.assertIsNotNone(self.adapter.media(str(self.movie), 640, 480, False))
        self.assertEqual(self.outputs, [])

    def test_stop_during_audio_then_silent_clip(self):
        self.movie.write_bytes(SOUND_MOVIE)
        self.play()
        proc = self.adapter._pcm
        self.adapter.request("video_stop", "")
        self.assertTrue(self.outputs[0].closed and self.outputs[0].reaped)
        self.movie = self.clips / "silent.mp4"
        self.movie.write_bytes(MOVIE)
        self.play()
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(self.adapter._pcm)
        self.assertEqual(len(self.outputs), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
