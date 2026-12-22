"""Synthetic page and system-bar events only. No device, network or files."""

from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pinea_runtime as rt


class Presentation(unittest.TestCase):
    def run_page(self, name, *, borrowed=False, flow=None, replace=False, dirty=()):
        calls = []
        submitted = []
        pulses = iter(range(20))
        page = NS(dirty=False, press=None, result=None, window=None, touch=Mock())
        outer = Mock()
        outer.__enter__ = Mock(return_value=page)
        outer.__exit__ = Mock(return_value=False)

        def frame():
            page.dirty = False
            calls.append(1)
            rgb = bytes([len(calls)]) * (640 * 480 * 3)
            return memoryview(rgb) if borrowed else rgb

        def poll():
            tick = next(pulses, None)
            if tick is None:
                page.result = "home"
                host.ending = True
            else:
                page.dirty = tick in dirty
                if replace and tick == 10:
                    host.buffer = bytes(640 * 480 * 3)

        def output(op, data):
            self.assertEqual(op, b"R")
            host.buffer = data
            submitted.append(data[0])

        page.poll, page.frame = poll, frame
        host = NS(
            screen=None,
            ending=False,
            controls=None,
            flow=flow,
            bar=NS(poll=lambda: not host.ending),
            buffer=bytes(640 * 480 * 3),
            app=NS(need_exit=lambda: False),
            touch=NS(read=lambda: (0, 0, False)),
            activity_tick=Mock(),
            standby=NS(maintain=Mock()),
            output=output,
            ui=NS(),
            tile_center=Mock(),
            wait_desktop=Mock(),
            reveal_page=Mock(),
        )
        stubs = {
            "native_return": NS(NEXT=NS(exists=lambda: False)),
            "navigation": NS(edge=None),
            "PIL": NS(Image=NS(frombytes=Mock())),
        }
        with patch.dict(sys.modules, stubs), patch.object(rt, "Application", return_value=outer):
            rt.visit(host, Mock(), {"id": name})
        self.assertEqual(len(submitted), 20)
        return len(calls), submitted

    def test_idle_bar_pulses_reuse_only_after_first_full_submission(self):
        for page in ("settings", "photos"):
            self.assertEqual(self.run_page(page), (2, [2] * 20))

    def test_new_media_and_host_buffer_replacement_invalidate_clean_frame(self):
        self.assertEqual(
            self.run_page("photos", dirty=(5, 15), replace=True),
            (5, [2] * 5 + [3] * 5 + [4] * 5 + [5] * 5),
        )
        self.assertEqual(self.run_page("photos", dirty=range(20)), (21, list(range(2, 22))))

    def test_borrowed_and_operator_frames_always_render(self):
        self.assertEqual(self.run_page("settings", borrowed=True), (21, list(range(2, 22))))
        flow = NS(
            interactive51=True,
            alive=lambda: True,
            shown=Mock(),
            tick=Mock(),
            enter=lambda page: page.frame(),
            rendered=Mock(),
        )
        self.assertEqual(self.run_page("settings", flow=flow), (21, list(range(2, 22))))
        self.assertEqual(flow.rendered.call_count, 20)


if __name__ == "__main__":
    unittest.main()
