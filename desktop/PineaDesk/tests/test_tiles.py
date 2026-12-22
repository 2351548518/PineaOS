from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import sys
from unittest.mock import patch, Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "app"))
from tiles import sheet_data
from desktop_ui import Desktop
import session
from desktop_ui import _sheet_key


class Tiles(unittest.TestCase):
    def test_loading_cache(self):
        ui = Desktop()
        with TemporaryDirectory() as tmp:
            for key in ("minicpm_go", "benchmark", "imu_ahrs"):
                entry = dict(id=key, name="测试程序", managed=True, icon="")
                ui.sheets = None
                strip = ui.transition(entry).crop((50, 84, 590, 282))
                dest = Path(tmp) / ("open-" + _sheet_key([entry], 0, 1) + ".png")
                strip.save(dest)
                for ui.theme in range(4):
                    ui.sheets = None
                    raw = ui.transition(entry)
                    ui.sheets = Path(tmp)
                    with patch("desktop_ui._app_icon", side_effect=AssertionError("cache miss")):
                        cached = ui.transition(entry)
                    self.assertEqual(cached.tobytes(), raw.tobytes())

    def test_artwork_is_optional(self):
        apps = [
            dict(id="x" + str(i), name="应用 " + str(i), icon="", managed=False) for i in range(10)
        ]
        with TemporaryDirectory() as tmp:
            ui = Desktop()
            ui.clock = lambda: datetime(2026, 12, 18, 8, 11)
            target = Path(tmp)
            for n, data in sheet_data(apps):
                (target / n).write_bytes(data)
            for style in range(4):
                ui.theme = style
                for page in (0, 1):
                    ui.sheets = None
                    reference = ui.draw(apps, page)
                    hits = ui._hits.copy()
                    ui.sheets = target
                    with patch("desktop_ui._app_icon", side_effect=AssertionError("Missed sheet")):
                        actual = ui.draw(apps, page)
                    self.assertEqual(reference.tobytes(), actual.tobytes())
                    self.assertEqual(ui._hits, hits)
            before = ui.draw(apps)
            ui.clock = lambda: datetime(2026, 12, 18, 8, 12)
            updated = ui.draw(apps)
            self.assertNotEqual(before.tobytes(), updated.tobytes())
            key = _sheet_key(apps[:8], 0, ui.pages)
            apps[0]["managed"] = True
            self.assertNotEqual(key, _sheet_key(apps[:8], 0, ui.pages))
            changed = ui.draw(apps)
            # A change of host should invalidate the old sheet without
            # adding implementation badges to the user's home screen.
            self.assertEqual(updated.tobytes(), changed.tobytes())
            apps[0]["managed"] = False
            (target / "0.rgbz").write_bytes(b"broken image")
            self.assertEqual(ui.draw(apps).tobytes(), updated.tobytes())
            apps.reverse()
            ui.draw(apps)
            self.assertEqual(ui.tap(90, 190), "x9")

    def test_under_memory_pressure(self):
        standby = session.Standby()
        standby.after = 0
        with (
            patch.object(session, "Session") as create,
            patch.object(standby, "memory", return_value=192) as available,
        ):
            standby.maintain()
            create.assert_not_called()
            standby.after = 0
            available.return_value = 193
            standby.maintain()
            worker = standby.spare
            self.assertIsNotNone(worker)
            worker.proc.poll.return_value = None
            standby.after = 0
            available.return_value = 124
            standby.maintain()
            worker.close.assert_not_called()
            standby.after = 0
            available.return_value = 123
            standby.maintain()
            worker.close.assert_called_once()
            self.assertIsNone(standby.spare)
            standby.maintain()
            create.assert_called_once()


if __name__ == "__main__":
    unittest.main()
