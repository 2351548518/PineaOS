"""Offline contract and screenshot tests. Never open audio, cameras or real profiles."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
from panel import Panel
from pet import Pet, sprite


class Clock:
    def __init__(self):
        self.t = 1800000000

    def __call__(self):
        return self.t


class Desk(Panel):
    def __init__(self, companion):
        super().__init__(self.fetch)
        self.pet = companion
        self.events = []
        self.jobs = []

    def fetch(self, route):
        assert route == "timeline"
        return dict(
            key="yes", session=dict(id="1", name="日常"), events=self.events, jobs=self.jobs
        )

    def content(self):
        if self.page == "宠物":
            return self.pet.page(self)
        self.toolbar(self.fetch("timeline"))
        self.pet.badge(self, self.fetch("timeline"))
        self.suggestions()
        self.composer(False, None)

    def handle(self, key):
        if isinstance(key, str) and key.startswith("pet:"):
            return self.pet.handle(self, key)
        return super().handle(key)


class PetTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.file = Path(self.temp.name) / "pet.json"
        self.clock = Clock()
        self.pet = Pet(self.file, self.clock)
        self.ui = Desk(self.pet)

    def press(self, x, y):
        self.ui.render()
        return self.ui.tap(x, y)

    def test_desktop_gains_survive_resume_and_cannot_be_claimed_twice(self):
        path = self.file.with_name("buddy-points.json")
        timeline = self.ui.fetch("timeline")
        path.write_text('{"total":2}')
        self.pet.observe(timeline)
        self.pet.observe(timeline)
        self.assertEqual(self.pet.data["xp"], 2)
        reloaded = Pet(self.file, self.clock)
        for text in ('{"total":1}', '[]', '{"total":true}', '{"total":2}'):
            path.write_text(text)
            reloaded.observe(timeline)
            self.assertEqual(reloaded.data["xp"], 2)
        path.write_text('{"total":5}')
        reloaded.observe(timeline)
        self.assertEqual(reloaded.data["xp"], 5)
        self.assertEqual(Pet(self.file, self.clock).data["desk_total"], 5)

    def test_storage(self):
        self.press(278, 40)
        self.assertEqual(self.ui.page, "宠物")
        self.press(62, 368)
        self.assertEqual(self.pet.data["treats"], 1)
        self.press(62, 368)
        self.assertEqual(self.pet.data["treats"], 1)
        self.press(315, 170)
        self.press(315, 170)
        self.assertEqual(self.pet.data["xp"], 6)
        self.press(67, 117)
        self.press(561, 375)
        self.press(351, 197)
        self.press(82, 197)
        self.press(489, 107)
        self.assertFalse(self.pet.visible())
        reloaded = Pet(self.file, self.clock)
        self.assertEqual(self.pet.data, reloaded.data)
        self.assertTrue(reloaded.data["quiet"])
        self.assertEqual(reloaded.data["skin"], 1)
        self.assertEqual(reloaded.data["size"], 2)
        self.clock.t += 3601
        self.assertTrue(reloaded.visible())
        self.clock.t += 400000
        reloaded.observe(self.ui.fetch("timeline"))
        self.assertEqual(reloaded.data["food"], 0)
        self.assertEqual(reloaded.data["energy"], 0)
        reloaded.handle(self.ui, "pet:rest")
        self.clock.t += 601
        reloaded = Pet(self.file, self.clock)
        reloaded.observe(self.ui.fetch("timeline"))
        self.assertEqual(reloaded.data["energy"], 50)

    def test_game(self):
        self.press(280, 40)
        self.press(210, 366)
        self.assertEqual(self.pet.page_mode, "game")
        self.press(125, 181)
        self.press(125, 181)
        self.assertEqual(self.pet.score, 1)
        self.clock.t += 2
        self.press(492, 280)
        self.clock.t += 19
        self.ui.render()
        self.assertEqual(self.pet.page_mode, "home")
        reloaded = Pet(self.file, self.clock)
        self.assertEqual(reloaded.data["record"], 2)
        self.assertEqual(reloaded.data["rounds"], 1)
        self.assertEqual(reloaded.data["energy"], 75)
        self.assertEqual(reloaded.data["xp"], 4)

    def test_job_signal(self):
        self.ui.events = [dict(id="4", kind="assistant", text="sensitive")]
        self.ui.render()
        self.ui.events.insert(0, dict(id="7", kind="result", text="sensitive"))
        self.ui.render()
        self.ui.render()
        self.assertEqual(self.pet.data["tasks"], 1)
        self.assertEqual(self.pet.mood()[0], "done")
        self.assertNotIn("sensitive", self.file.read_text())
        self.ui.jobs = [dict(id="2", state="review")]
        self.ui.render()
        self.assertEqual(self.pet.mood()[0], "review")
        self.press(376, 39)
        self.assertEqual(self.ui.page, "任务")
        self.pet = Pet(self.file, self.clock)
        self.ui.jobs = []
        self.pet.observe(self.ui.fetch("timeline"))
        self.assertEqual(self.pet.data["tasks"], 1)
        self.ui.events = [dict(id="9", kind="error")]
        self.pet.observe(self.ui.fetch("timeline"))
        self.assertEqual(self.pet.mood()[0], "error")
        self.clock.t += 9
        self.assertEqual(self.pet.mood()[0], "idle")
        self.ui.jobs = [dict(state="queued", due=self.clock.t + 90)]
        self.pet.observe(self.ui.fetch("timeline"))
        self.assertEqual(self.pet.mood()[0], "idle")
        self.ui.jobs = [dict(state="running")]
        self.pet.observe(self.ui.fetch("timeline"))
        self.assertEqual(self.pet.mood()[0], "busy")

    def test_bad_state(self):
        self.file.write_text("!!")
        self.assertEqual(Pet(self.file, self.clock).data["skin"], 0)
        self.file.write_text('{"quiet":"false","skin":-5,"energy":800,"size":7}')
        reloaded = Pet(self.file, self.clock)
        self.assertFalse(reloaded.data["quiet"])
        self.assertEqual(reloaded.data["skin"], 0)
        self.assertEqual(reloaded.data["size"], 1)
        self.assertEqual(reloaded.data["energy"], 85)

    def test_focus(self):
        job = {}

        def rpc(route, **args):
            if route == "timeline":
                return self.ui.fetch(route)
            self.assertEqual(route, "tasks")
            self.assertEqual(args["_sid"], "1")
            if args["op"] == "add":
                self.assertEqual(args["delay"], 300)
                self.assertEqual(args["kind"], "reminder")
                job.update(id="7", due=str(self.clock.t + 300), state="queued", kind="reminder")
            else:
                self.assertEqual(args["id"], 7)
                self.assertEqual(args["op"], "get")
            return job

        self.ui.call = rpc
        self.press(277, 40)
        self.press(513, 442)
        self.press(91, 366)
        self.assertEqual(self.pet.data["focus_id"], 7)
        self.ui.render()
        self.clock.t += 301
        job["state"] = "done"
        self.ui.pet = Pet(self.file, self.clock)
        self.ui.pet.handle(self.ui, "pet:focus")
        for _ in range(3):
            self.ui.render()
        self.assertEqual(self.ui.pet.data["focus_id"], 0)
        self.assertEqual(Pet(self.file, self.clock).data["focus_runs"], 1)

    def test_frames(self):
        for animal in range(3):
            for state in (
                "idle",
                "play",
                "error",
                "busy",
                "review",
                "talk",
                "sleep",
                "eat",
                "done",
                "joy",
                "wake",
            ):
                for frame in range(8):
                    self.assertEqual(sprite(animal, state, frame, 4).size, (40, 38))


def preview():
    output = ROOT / "build"
    output.mkdir(exist_ok=True)
    clock = Clock()
    pet = Pet(clock=clock)
    ui = Desk(pet)
    ui.render().save(output / "pet-badge.png")
    ui.tap(278, 40)
    pet.data.update(theme=1, xp=33)
    ui.render().save(output / "pet-home.png")
    pet.data.update(theme=2, skin=1, xp=186)
    pet.handle(ui, "pet:rest")
    ui.render().save(output / "pet-night.png")
    pet.handle(ui, "pet:settings")
    ui.render().save(output / "pet-settings.png")
    pet.handle(ui, "pet:focus")
    ui.render().save(output / "pet-focus.png")
    pet.handle(ui, "pet:home")
    pet.handle(ui, "pet:rest")
    pet.data["skin"] = 2
    pet.handle(ui, "pet:game")
    ui.render().save(output / "pet-game.png")


if __name__ == "__main__":
    if "--preview" in sys.argv:
        sys.argv.remove("--preview")
        preview()
    unittest.main()
