"""Synthetic captions only. No device, microphone, recordings or network."""

from pathlib import Path
import random
import sys
import unittest
from unittest.mock import patch
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import buddy_ui as ui

PIXELS = random.Random(36).randbytes(192 * 144 * 3)
WORDS = "这个红杯子笑得好开心呀！它是不是也听懂了刚才的笑话？"


def page(
    text=WORDS,
    speaker="pet",
    state="speaking",
    sheet="live",
    skin=4,
    packed=False,
    pixels=PIXELS,
    seconds=290,
    frame=3,
):
    return ui.detail(
        skin,
        sheet,
        "",
        state,
        {},
        False,
        "",
        pixels,
        remaining=seconds,
        packed=packed,
        pose="talk",
        frame=frame,
        caption=text,
        speaker=speaker,
    )


class LiveCaptionUI(unittest.TestCase):
    def setUp(self):
        ui._clear_call()
        self.addCleanup(ui._clear_call)

    def test_speaker_chip_and_subtitle_only_change_white_card(self):
        with patch.object(ui, "_center", wraps=ui._center) as center:
            for skin, name in enumerate(ui._NAMES):
                blank = page("", skin=skin)
                pet = page(skin=skin)
                self.assertEqual(center.call_args.args[3], name)
                user = page(speaker="user", skin=skin)
                self.assertEqual(center.call_args.args[3], "我")
                diff = ImageChops.difference(blank, pet).getbbox()
                self.assertIsNotNone(diff)
                x, y, r, b = diff
                self.assertTrue(x >= 24 and r <= 616 and y >= 259 and b <= 360)
                self.assertLessEqual(ImageChops.difference(pet, user).getbbox()[2], 112)
                self.assertEqual(
                    pet.crop((35, 91, 227, 235)).tobytes(), user.crop((35, 91, 227, 235)).tobytes()
                )
        self.assertTrue(page().tobytes() == page(WORDS, "pet", frame=3).tobytes())

    def test_no_subtitles_before_connection_or_after_interruption(self):
        for sheet, state in (
            ("talk", "speaking"),
            ("live", "connecting"),
            ("live", "preparing"),
            ("live", "interrupted"),
            ("live", "unknown"),
        ):
            page()
            actual = page(sheet=sheet, state=state)
            self.assertFalse(ui._caption_band.pixels)
            self.assertTrue(actual.tobytes() == page("", sheet=sheet, state=state).tobytes())
        self.assertTrue(page(speaker="unknown").tobytes() == page("").tobytes())
        self.assertTrue(page(None).tobytes() == page("").tobytes())
        self.assertTrue(page("\n\0 \u202e\ud800").tobytes() == page("").tobytes())

    def test_long_text_and_sample_font_bounds(self):
        font = ui._font(ui._SUBTITLE_FONT)
        for text in (
            WORDS,
            "我" * 21 + "！看看下一句。",
            "想吃点什么？小鱼干，还是饼干？" * 8,
            "A good day for MiniCPM Go 36 and multilingual captions. " * 3,
            "WebSocket_" * 14 + "最新",
            "天气真好！ let's play. " * 8,
            "W" * 160,
        ):
            rows = ui._caption_rows(text, 0)
            self.assertIn(len(rows), (1, 2))
            for i, line in rows:
                self.assertTrue(text.startswith(line, i))
                self.assertTrue(line and line[0] not in "。，、！？")
                self.assertLessEqual(font.getlength(line), ui._SUBTITLE_WIDTH)
            self.assertTrue(text.rstrip().endswith(rows[-1][1]))
            self.assertEqual(
                "".join(row[1] for row in rows).replace(" ", ""),
                text[rows[0][0] :].replace(" ", ""),
            )

    def test_sliding_window_keeps_line_starts_stable(self):
        text = "".join(chr(0x4E00 + i) for i in range(225))
        starts = []

        def draw(skin, speaker, lines):
            starts.append(text.index(lines[0][1]))
            return b"synthetic"

        with patch.object(ui, "_draw_subtitle", side_effect=draw):
            for i in range(148, len(text)):
                ui._caption_band.get(4, "pet", text[max(0, i - 160) : i])
        self.assertEqual(starts, sorted(starts))
        self.assertGreater(len(set(starts)), 1)
        self.assertLess(len(set(starts)), 10)

    def test_bounded_volatile_buffer_and_no_template_or_text_leak(self):
        blank = page("")
        with patch.object(ui, "_draw_subtitle", wraps=ui._draw_subtitle) as draw:
            for f in range(8):
                page(frame=f, seconds=290 - f)
            self.assertEqual(draw.call_count, 1)
            self.assertEqual(ui._call_surface.cache_info().misses, 1)
            self.assertEqual(len(ui._caption_band.pixels), 640 * 101 * 3)
            self.assertNotIn(WORDS, repr(ui._caption_band.key))
            self.assertNotIn(WORDS, repr(ui._caption_band.anchor))
            template = ui._call_surface(4, True, "speaking", True, False)
            self.assertTrue(
                template.surface.crop(ui._SHARE).tobytes() == blank.crop(ui._SHARE).tobytes()
            )
            page(speaker="user")
            self.assertEqual(draw.call_count, 2)
        self.assertTrue(page("").tobytes() == blank.tobytes())
        self.assertFalse(ui._caption_band.pixels)
        page()
        ui.detail(4, "note", "已结束", "", {}, False, "", None)
        self.assertFalse(ui._caption_band.pixels)
        self.assertIsNone(ui._caption_band.key)
        self.assertIsNone(ui._caption_band.anchor)

    def test_native_and_fallback_match_pixel_for_pixel(self):
        def compositor(base, preview, mask, pet, band):
            pic = Image.frombytes("RGB", (640, 480), base)
            if preview:
                pic.paste(
                    Image.frombytes("RGB", (192, 144), preview),
                    (35, 91),
                    Image.frombytes("L", (192, 144), mask),
                )
            pic.paste(Image.frombytes("RGB", (140, 144), pet), (237, 91))
            if band:
                self.assertEqual(len(band), 640 * 101 * 3)
                pic.paste(Image.frombytes("RGB", (640, 101), band), (0, 259))
            return pic.tobytes()

        for pixels in (PIXELS, None):
            states = (("", 300), ("你", 299), (WORDS, 20), (WORDS * 4, 10), (WORDS, 8), ("", 1))
            samples = [page(text, seconds=s, pixels=pixels).tobytes() for text, s in states]
            for kernel in (None, compositor):
                ui._clear_call()
                with patch.object(ui, "_panel36", kernel):
                    for (text, s), expected in zip(states, samples):
                        self.assertTrue(
                            page(text, seconds=s, pixels=pixels, packed=True) == expected
                        )
                    self.assertEqual(ui._call_surface.cache_info().misses, 1)


if __name__ == "__main__":
    unittest.main()
