"""Generated synthetic stills and touch data. Never uses live hardware or a real gallery."""

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
import os, sys, unittest

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import native_return
import system_pages as p
import settings_surface as surface


class SettingsTests(unittest.TestCase):
    def host(self, sequence):
        return SimpleNamespace(
            ui=SimpleNamespace(settings=False),
            app=Mock(need_exit=Mock(return_value=False)),
            bar=None,
            activity_tick=Mock(),
            standby=Mock(),
            touch=SimpleNamespace(read=Mock(side_effect=sequence)),
            wait_desktop=Mock(),
            warning=Mock(),
            home=Mock(),
            paint=Mock(),
            choose=Mock(),
            ending=False,
        )

    def run_settings(self, sequence):
        host = self.host([(0, 0, False)] + sequence + [(0, 0, False)])
        update = Mock()
        with (
            patch.object(native_return, "NEXT", Mock(exists=Mock(return_value=False))),
            patch.object(
                p,
                "metrics",
                return_value=dict(
                    total=447,
                    available=242,
                    uptime="2 时 15 分",
                    ghz=1.2,
                    celsius=49,
                    free=43.8,
                    size=58,
                ),
            ),
            patch.object(p, "photos", side_effect=AssertionError("never read photos in settings")),
        ):
            p.visit(host, update, dict(id="settings"))
        update.assert_called_once_with("system settings")
        host.warning.assert_not_called()
        self.assertTrue(host.wait_lift)
        self.assertEqual(host.paint.call_args.args[0].size, (640, 480))
        return host

    def test_commands_and_edges(self):
        for start, end, destination in [
            ((2, 321), (190, 320), False),
            ((630, 318), (405, 316), False),
            ((317, 470), (321, 350), False),
            ((441, 17), (440, 140), True),
            ((302, 395), (303, 396), True),
            ((49, 46), (49, 46), False),
        ]:
            with self.subTest(at=start):
                h = self.run_settings([(*start, True), (*end, True)])
                self.assertEqual(h.ui.settings, destination)
                h.home.assert_called_once()
                h.choose.assert_not_called()

    def test_fallback_returns_without_recursion(self):
        host = self.run_settings([(521, 44, True)])
        host.choose.assert_not_called()
        host.home.assert_called_once()

    def test_empty_diagnostics(self):
        h = self.host([])
        with patch.object(p, "metrics", return_value={}):
            self.assertEqual(p.Settings(h).draw().size, (640, 480))

    def test_no_click_on_cancelled_drag(self):
        page = p.Settings(self.host([]))
        self.assertIsNone(p.release(page, 512, 48, 0, 0, 130))
        self.assertIsNone(p.release(page, 620, 42, -16, 0, 16))
        self.assertIsNone(p.release(page, 18, 344, 0, 1, 18))
        self.assertEqual(p.release(page, 620, 42, -8, 1, 9), "home")

    def test_func(self):
        h = self.host([])
        h.app.need_exit.return_value = True
        self.assertEqual(p.interact(h, p.Settings(h)), "home")
        h.app.set_exit_flag.assert_called_once_with(False)
        h.touch.read.assert_not_called()


class GalleryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def stills(self, n):
        sub = self.root / "20261221"
        sub.mkdir()
        for i in range(n):
            f = sub / (str(i) + ".jpg")
            Image.new("RGB", (640, 480), (30 + 10 * i, 160, 140)).save(f)
            os.utime(f, (1000 + i, 1000 + i))

    def test_empty(self):
        folder = self.root / "does-not-exist"
        page = p.Gallery(folder)
        self.assertFalse(page.advance())
        self.assertEqual(page.draw().size, (640, 480))
        self.assertFalse(folder.exists())
        self.assertEqual(p.release(page, 480, 51, 0, 0, 0), "home")
        self.assertEqual(page.back(), "home")

    def test_short_edge_swipe_neither_opens_nor_pages(self):
        self.stills(8)
        page = p.Gallery(self.root)
        self.assertIsNone(p.release(page, 619, 431, -16, 0, 16))
        self.assertEqual(page.page, 0)
        self.assertIsNone(p.release(page, 20, 161, 6, 0, 23))
        self.assertIsNone(page.index)

    def test_six_per_page_and_back(self):
        self.stills(8)
        page = p.Gallery(self.root)
        self.assertEqual(page.items[0][0].name, "7.jpg")
        self.assertEqual(page.thumbs, {})
        while page.advance():
            pass
        self.assertEqual(len(page.thumbs), 6)
        self.assertEqual(page.draw().mode, "RGB")
        self.assertIsNone(p.release(page, 231, 118, 0, 0, 0))
        self.assertEqual(page.index, 1)
        self.assertEqual(page.draw().size, (640, 480))
        self.assertIsNone(p.release(page, 160, 231, 0, 0, 0))
        self.assertTrue(page.zoom)
        self.assertEqual(page.draw().size, (640, 480))
        self.assertIsNone(p.release(page, 8, 212, 115, 0, 115))
        self.assertFalse(page.zoom)
        self.assertIsNone(p.release(page, 621, 254, -96, -3, 101))
        self.assertIsNone(page.index)
        self.assertIsNone(p.release(page, 445, 243, -138, 0, 138))
        self.assertEqual(page.page, 1)
        self.assertFalse(page.thumbs)
        self.assertEqual(len(page.pending), 2)
        self.assertEqual(p.release(page, 310, 475, 0, -115, 115), "home")
        self.assertEqual(p.release(page, 620, 9, 0, 144, 144), "settings")

    def test_verify_changed_file_and_corrupt_media(self):
        self.stills(1)
        (self.root / "not-a-photo.png").write_bytes(b"not an image")
        (self.root / "video.mp4").write_bytes(b"")
        (self.root / ".hidden.jpg").write_bytes(b"ignored")
        page = p.Gallery(self.root)
        self.assertEqual(len(page.items), 2)
        page.items[-1][0].write_bytes(b"a changed file")
        with patch.object(p.Image, "open", wraps=p.Image.open) as op:
            self.assertIsNone(p.decode(page.items[-1], (320, 240)))
            op.assert_not_called()
        while page.advance():
            pass
        self.assertEqual(page.thumbs, {0: None, 1: None})
        self.assertEqual(page.draw().size, (640, 480))

    def test_no_follow_hardlinks(self):
        self.stills(1)
        entry = self.root / "20261221/0.jpg"
        os.link(entry, self.root / "alternate.jpg")
        self.assertFalse(p.photos(self.root)[0])


class BarTests(unittest.TestCase):
    def test_static_native_pages_refresh_only_when_bar_changes(self):
        maix = SimpleNamespace(comm=Mock(), key=Mock(), touchscreen=Mock())
        host = SimpleNamespace(
            screen=object(),
            touch=Mock(),
            ui=SimpleNamespace(settings=False),
            switch_card=None,
            standby=Mock(),
            app=Mock(),
            bar=Mock(poll=Mock(side_effect=[False, True, False])),
            activity_tick=Mock(),
            buffer=b"native",
            format=b"R",
            output=Mock(),
            confirm=None,
            home=Mock(),
        )

        def stream(mode, show, **kw):
            show(b"native", 0)
            show.idle()
            show.idle()
            return dict(frames=1)

        with (
            patch.dict(sys.modules, {"maix": maix}),
            patch.object(surface, "pump", side_effect=stream),
            patch.object(surface, "available", return_value=True),
            patch.object(Path, "iterdir", return_value=[]),
            patch.object(surface, "NEXT", Mock(exists=Mock(return_value=False))),
            patch.object(
                surface,
                "STATE",
                Mock(__truediv__=Mock(return_value=Mock(exists=Mock(return_value=True)))),
            ),
        ):
            surface.visit(host, Mock(), "app_store")
        self.assertEqual(host.output.call_count, 2)
        self.assertEqual(host.activity_tick.call_count, 3)
        host.output.assert_called_with(b"R", b"native")


if __name__ == "__main__":
    unittest.main()
