"""Three local repetitions on a public fixture only. No camera or saved references."""

from pathlib import Path
import sys, resource

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pet_samples import layout, load, canvas
from pet_peek import Engine


def run(root):
    from maix import image, key, comm

    key.rm_default_listener()
    comm.rm_default_comm_listener()
    sample = load(image, root, "astronaut").crop(110, 8, 240, 240)
    subject = layout(image, sample)
    pair = layout(image, sample, 2)
    blank = canvas(image)
    clock = [0.0]
    e = Engine("peek", clock=lambda: clock[0])

    def play(img, count):
        wins = 0
        for _ in range(count):
            clock[0] += 0.25
            info = e.step(img)
            wins += info["score"]
            assert set(info) <= {"title", "detail", "action", "score", "bbox"}
        print("sample", e.phase, wins, info["title"], flush=True)
        return wins

    try:
        assert play(pair, 6) == 0 and e.phase == "ready"
        assert play(subject, 6) == 0 and e.phase == "hide"
        for _ in range(3):
            assert play(blank, 4) == 0 and e.phase == "seek"
            assert play(subject, 3) == 1
        assert e.phase == "done" and e._reference is None
    finally:
        e.close()


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    if not __debug__ or len(sys.argv) != 2:
        raise SystemExit("pass sample folder")
    run(Path(sys.argv[1]))
