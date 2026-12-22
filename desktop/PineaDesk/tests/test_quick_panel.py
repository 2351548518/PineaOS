"""Pure 640x480 rendering checks, no live media or board APIs."""

import sys
import unittest
from datetime import datetime
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import desktop_ui
import quick_panel as q

APPS = [{"id": "minicpm_go", "name": "MiniCPM Go"}, {"id": "camera", "name": "相机"}]
METRICS = dict(
    available=353, total=638, celsius=52.0, ghz=1.2, hz=59.3, state="预热就绪  ·  点此刷新"
)


def sample():
    ui = desktop_ui.Desktop()
    ui.clock = lambda: datetime(2026, 6, 1, 11, 35)
    ui.metrics = METRICS.copy()
    return ui


class QuickPanel(unittest.TestCase):
    def setUp(self):
        self.ui = sample()

    def _check_targets(self, hits):
        for (l, t, r, b), action in hits:
            self.assertTrue(0 <= l < r <= 640 and 0 <= t < b <= 480, action)
            self.assertGreaterEqual(min(r - l, b - t), 48)
        for ((l, t, r, b), a), ((x, y, u, v), c) in combinations(hits, 2):
            self.assertTrue(r <= x or u <= l or b <= y or v <= t, (a, c))
        self.ui._hits = hits
        self.assertIsNone(self.ui.target_at(50, 50))
        self.assertNotIn(":settings", [a for _, a in hits])
        self.assertEqual(self.ui.target_at(96, 421), "@warm")
        self.assertEqual(self.ui.target_at(563, 260), "@metrics")
        self.assertEqual(self.ui.target_at(304, 103), "@brightness")
        self.assertEqual(self.ui.target_at(304, 182), "@volume")
        self.assertEqual(self.ui.target_at(59, 182), "@mute")
        self.assertIsNone(self.ui.target_at(320, 469))
        for i, theme in enumerate(("auto", "0", "1", "2", "3")):
            self.assertEqual(self.ui.target_at(44 + i * 123, 350), ":theme:" + theme)

    def test_application_only_exposes_in_place_actions(self):
        for src in ("相机", "MiniCPM Go", "很长的测试程序名称" * 32, "", ":settings", "@recent"):
            with self.subTest(source=src):
                im, hits = q.render(self.ui, APPS, src)
                self.assertEqual((im.mode, im.size), ("RGB", (640, 480)))
                self._check_targets(hits)
                self.assertIsNone(self.ui.target_at(320, 424))
                self.assertFalse(self.ui.target_at(294, 47))
                self.assertFalse(
                    {a for _, a in hits}
                    - {
                        "@brightness",
                        "@volume",
                        "@mute",
                        "@warm",
                        "@metrics",
                        ":theme:auto",
                        ":theme:0",
                        ":theme:1",
                        ":theme:2",
                        ":theme:3",
                    }
                )
                # Application title can never be interpreted as an action.
                self.assertEqual(len(hits), 10)

    def test_launcher_actions_stay_on_launcher(self):
        for apps in (APPS, APPS[1:], []):
            _, hits = q.render(self.ui, iter(apps))
            self._check_targets(hits)
            self.assertEqual(self.ui.target_at(242, 428), "@recent")
            self.assertEqual(self.ui.target_at(394, 428), "@refresh")
            self.assertEqual(self.ui.target_at(543, 428), "@jobs" if apps == APPS else "@refresh")
            self.assertEqual(len(hits), 13 if apps == APPS else 12)

    def test_slider_endpoints_and_unavailable(self):
        for source in ("相机", None):
            empty, hits = q.render(self.ui, APPS, source)
            self.assertIn(((143, 68, 531, 137), "@brightness"), hits)
            self.assertIn(((143, 147, 531, 216), "@volume"), hits)
            self.assertIn(((22, 147, 86, 216), "@mute"), hits)
            for key, low, y, fill in (
                ("brightness", 10, 103, (255, 218, 137)),
                ("volume", 0, 182, (154, 240, 211)),
            ):
                bad = (None, "unknown", -1, 101, float("inf"), float("nan"))
                if key == "brightness":
                    bad += (0,)
                for v in bad:
                    other, _ = q.render(self.ui, APPS, source, dict(METRICS, **{key: v}))
                    self.assertTrue(empty.tobytes() == other.tobytes(), (key, v))
                for n in (low, low + 1, 50, 67, 99, 100):
                    with self.subTest(source=source, key=key, value=n):
                        current, h = q.render(self.ui, APPS, source, dict(METRICS, **{key: n}))
                        self.assertEqual(h, hits)
                        l, t, r, b = ImageChops.difference(empty, current).getbbox()
                        self.assertTrue(18 <= l < r <= 622 and y - 35 <= t < b <= y + 35)
                        centre = 169 + round(335 * (n - low) / (100 - low))
                        self.assertEqual(current.getpixel((centre, y)), (19, 47, 59))
                        self.assertEqual(
                            current.getpixel((centre, y - 13)), fill if n else (201, 216, 224)
                        )

    def test_slider_drag_no_glyph_rebuild(self):
        list(q.idle_steps(self.ui, APPS, "相机"))
        with (
            patch.object(desktop_ui, "_font", side_effect=AssertionError("unexpected glyph")),
            patch.object(q, "_font", side_effect=AssertionError("unexpected glyph")),
            patch.object(q, "_gradient", side_effect=AssertionError("background redrawn")),
        ):
            for n in range(101):
                for key in ("brightness", "volume"):
                    q.render_rgb(
                        self.ui,
                        APPS,
                        "相机",
                        dict(METRICS, brightness=max(n, 10), volume=n, drag=key),
                    )

    def test_readings_change_only_inside_status_band(self):
        for source in (None, "跑分测试"):
            static, hits = q.warm(self.ui, APPS, source)
            a, h = q.render(self.ui, APPS, source)
            self.assertEqual(h, hits)
            raw, newhits = q.render_rgb(self.ui, APPS, source)
            self.assertEqual(raw, a.tobytes())
            self.assertEqual(newhits, hits)
            self.assertNotEqual(raw, static)
            self.assertEqual(raw[: 228 * 1920], static[: 228 * 1920])
            self.assertEqual(raw[314 * 1920 :], static[314 * 1920 :])
            alert, h = q.render(self.ui, APPS, source, dict(METRICS, available=78, celsius=85.3))
            l, t, r, b = ImageChops.difference(a, alert).getbbox()
            self.assertTrue(228 <= t < b <= 314)
            self.assertEqual(
                a.crop((163, 228, 284, 314)).tobytes(), alert.crop((163, 228, 284, 314)).tobytes()
            )

    def test_does_not_change_launcher_state_or_retain_application_content(self):
        self.ui.page = 4
        self.ui._hits = [((1, 2, 3, 4), "foo")]
        old = vars(self.ui).copy()
        preview, h = q.render(self.ui, APPS, "本地聊天")
        pixel = preview.tobytes()
        preview.paste("black", (0, 0, 640, 480))
        h.clear()
        again, h = q.render(self.ui, APPS, "本地聊天")
        self.assertEqual(again.tobytes(), pixel)
        self.assertEqual(len(h), 10)
        self.assertEqual(vars(self.ui), old)
        self.assertEqual(self.ui.metrics, METRICS)
        self.assertEqual(self.ui._hits, [((1, 2, 3, 4), "foo")])

    def test_warm_path_skips_fonts_and_full_screen_drawing(self):
        q.warm(self.ui, APPS, "相机")
        with (
            patch.object(desktop_ui, "_font", side_effect=AssertionError("unexpected glyph")),
            patch.object(q, "_font", side_effect=AssertionError("unexpected glyph")),
            patch.object(q, "_gradient", side_effect=AssertionError("background redrawn")),
        ):
            raw, _ = q.render_rgb(self.ui, APPS, "相机", dict(METRICS, available=310))
            raw2, _ = q.render_rgb(self.ui, APPS, "相机", dict(METRICS, available=299))
        self.assertNotEqual(raw, raw2)

    def test_modes_invalidate_only_relevant_strips(self):
        first, _ = q.render_rgb(self.ui, APPS, "设置")
        self.ui.light = True
        light, _ = q.render_rgb(self.ui, APPS, "设置")
        self.ui.warm = False
        cold, _ = q.render_rgb(self.ui, APPS, "设置")
        self.assertEqual(len({a[400 * 1920 :] for a in (first, light, cold)}), 3)
        self.assertEqual(first[: 400 * 1920], cold[: 400 * 1920])
        for i in range(4):
            self.ui.theme = i
            themed, _ = q.render_rgb(self.ui, APPS, "设置")
            self.assertNotEqual(cold[314 * 1920 : 400 * 1920], themed[314 * 1920 : 400 * 1920])
            self.assertEqual(cold[: 314 * 1920], themed[: 314 * 1920])
            self.assertEqual(cold[400 * 1920 :], themed[400 * 1920 :])
        self.ui.save_failed = True
        failed, _ = q.render_rgb(self.ui, APPS, "设置")
        self.assertNotEqual(failed, themed)

    def test_idle_steps_only_publish_complete_strips(self):
        for name in (None, "相机"):
            ref = q.warm(self.ui, APPS, name)
            for fn in (q._head, q._foot, q._themes, q._readings, q._readings_base):
                fn.cache_clear()
            partial = q.idle_steps(self.ui, APPS, name)
            self.assertIsNone(next(partial))
            self.assertEqual(q._head.cache_info().currsize, 0)
            partial.close()
            full = q.idle_steps(self.ui, iter(APPS), name)
            steps = 0
            while True:
                try:
                    self.assertIsNone(next(full))
                except StopIteration as end:
                    self.assertEqual(end.value, ref)
                    break
                steps += 1
            self.assertGreater(steps, 30)
            self.assertEqual(q.warm(self.ui, APPS, name), ref)

    def test_idle_does_not_clobber_synchronous_render(self):
        q._head.cache_clear()
        it = q.idle_steps(self.ui, APPS, "设置")
        next(it)
        expected = q.warm(self.ui, APPS, "设置")
        list(it)
        self.assertEqual(expected, q.warm(self.ui, APPS, "设置"))

    def test_missing_readings_and_bounded_memory(self):
        missing = dict(celsius=float("nan"), hz=float("inf"), available=None, ghz="n/a")
        self.assertEqual(
            q.render_rgb(self.ui, APPS, metrics=missing), q.render_rgb(self.ui, APPS, metrics={})
        )
        for i in range(14):
            q.render_rgb(self.ui, APPS, "应用" + str(i), dict(METRICS, state=str(i)))
        for fn, limit in (
            (q._head, 4),
            (q._foot, 4),
            (q._themes, 1),
            (q._readings, 2),
            (q._status, 8),
        ):
            self.assertLessEqual(fn.cache_info().currsize, limit)


if __name__ == "__main__":
    if sys.argv[1:] == ["--preview"]:
        result = Image.new("RGB", (1280, 480))
        for i, label in enumerate(("MiniCPM Go", None)):
            result.paste(
                q.render(
                    sample(),
                    APPS,
                    label,
                    dict(METRICS, brightness=68, volume=42, link_status=(99, False, 4)),
                )[0],
                (i * 640, 0),
            )
        result.save(ROOT / "docs/quick-panel-42.png")
    else:
        unittest.main()
