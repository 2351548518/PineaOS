"""Validate frame order and lazy voice without starting the actual Maix runtime."""

import os, sys, tempfile, runpy, unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

APP = Path(__file__).resolve().parents[1] / "tests/fixtures/legacy_ui"
sys.path.insert(0, str(APP))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import harness, background


class Startup(unittest.TestCase):
    def exercise(self, fail=False, voice=False):
        seen = []

        class Screen:
            def __init__(self, width, height):
                seen.append((width, height))

            def show(self, frame):
                seen.append(frame)

        def load(path, fmt):
            if fail:
                raise OSError("no optional picture")
            with Image.open(path) as im:
                self.assertEqual(im.size, (640, 480))
                self.assertEqual(im.mode, "RGB")
            return "startup"

        def action(k, **kw):
            seen.append(k)
            if k == "timeline":
                return dict(key="yes", session=dict(id="1", name="test"), jobs=[], events=[])
            if k == "apps":
                return {"apps": [{"id": "benchmark", "name": "benchmark"}]}
            raise ValueError(k)

        class Audio:
            active = False
            error = status = draft = ""
            muted = False

            def __init__(self):
                seen.append("audio created")

            def start(self, kind):
                seen.append(kind)

        clicks = iter([(0, 0, 0), (256, 432, 1), (256, 432, 0)])
        frames = iter([False] * (3 if voice else 1) + [True])
        maix = SimpleNamespace(
            display=SimpleNamespace(Display=Screen),
            image=SimpleNamespace(
                load=load, Format=SimpleNamespace(FMT_RGB888=0), from_bytes=lambda *a, **kw: "ui"
            ),
            app=SimpleNamespace(need_exit=lambda: next(frames)),
            touchscreen=SimpleNamespace(
                TouchScreen=lambda: SimpleNamespace(read=lambda: next(clicks))
            ),
        )
        with (
            tempfile.TemporaryDirectory() as temp,
            patch.dict(sys.modules, {"maix": maix, "live": SimpleNamespace(Live=Audio)}),
            patch.object(background, "UI", Path(temp)),
            patch.object(background, "TALK", Path(temp) / "talk.json"),
            patch.object(harness, "call", action),
        ):
            runpy.run_path(str(APP / "main.py"), run_name="__main__")
        self.assertEqual(
            seen,
            [(640, 480)]
            + ([] if fail else ["startup"])
            + ["timeline", "ui", "apps"]
            + (["audio created", "voice", "timeline", "ui"] if voice else []),
        )

    def test_first_frame_before_api(self):
        self.exercise()

    def test_missing_picture_falls_back_to_chat(self):
        self.exercise(fail=True)

    def test_voice_created_on_tap(self):
        self.exercise(voice=True)


if __name__ == "__main__":
    unittest.main()
