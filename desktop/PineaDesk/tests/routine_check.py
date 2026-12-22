"""Board-only, explicit cooperative test. Runs only the verified benchmark menu."""

from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from session import Session
from overlay import Overlay
from lens import Lens
from routine import BACK, MODE, ZERO, menu_signature, trusted_benchmark


class OfflineLens(Lens):
    def request(self):
        raise AssertionError("This check must stay offline")


class MenuTest:
    def __init__(self):
        self.pet = Overlay({}, lens_factory=OfflineLens)
        self.pet.enter("benchmark")
        self.frame = None
        self.began = None
        self.states = []
        self.events = []

    def present(self, op, data):
        self.frame = op, data
        if self.began is None:
            self.began = time.monotonic()
            print("menu", op, "recognized", bool(menu_signature(self.frame)), flush=True)
        self.pet.present(op, data)

    def available(self):
        return True

    def read(self):
        if not self.frame:
            return ZERO
        elapsed = time.monotonic() - self.began
        contact = ZERO
        assistant = self.pet.lens
        if 0.18 < elapsed < 1.03:
            contact = (self.pet.x, self.pet.y, 1)
        elif assistant and assistant.active:
            state = assistant.local.phase if assistant.local else assistant.mode
            if not self.states or self.states[-1] != state:
                self.states.append(state)
                print("phase", state, flush=True)
            if state == "halt":
                raise RuntimeError(assistant.local.reason)
            if state == "preview" and 1.22 < elapsed < 1.43:
                contact = (400, 31, 1)
            if state == "confirm" and 1.7 < elapsed < 1.93:
                contact = (480, 414, 1)
        event = self.pet.touch(*contact, *self.frame)
        if self.pet.poll():
            self.pet.present(*self.frame)
        if event != ZERO:
            assert event[:2] in (MODE, BACK), "Control outside the approved menu"
            if not self.events or self.events[-1] != event:
                self.events.append(event)
        return event


def exercise():
    if not trusted_benchmark():
        raise RuntimeError("Unexpected benchmark or widget version/permissions")
    test = MenuTest()
    with Session("benchmark") as client:
        while client.step(test.present, test):
            if time.monotonic() - client.started > 12:
                raise TimeoutError("No completed menu action")
        if not client.finished or client.stopping:
            raise RuntimeError("Unexpected client exit")
    assert test.events == [(*MODE, 1), (*MODE, 0), (*BACK, 1), (*BACK, 0)]
    assert "observe" in test.states and "checked" in test.states
    print("PASS mode observed and back, no Start or upload")


if __name__ == "__main__":
    if sys.argv[1:] != ["--benchmark"]:
        raise SystemExit("Specify --benchmark to start and exit only the audited menu")
    exercise()
