"""Use all installed Rust renderers, with no real app adapters or saved images."""

import os, sys, time, statistics
from pathlib import Path


class Neutral:
    def media(self, *args):
        return None

    def request(self, key, value):
        raise AssertionError("Unexpected device request")


def main():
    assert __debug__ and sys.platform == "linux" and os.getuid() == 0
    root = Path("/opt/pineacam/apps16").resolve(strict=True)
    sys.path[:0] = [str(root / "sdk"), "/maixapp/apps/pinea_desk"]
    import pinea_runtime as rt
    import session

    rt.ROOT = root
    assert Path(rt.__file__).resolve().parent == root / "sdk"
    names = {p.parent.name for p in root.glob("*/libapp.so")}
    assert len(names) == 51 and names == session.SDK_PAGES
    starts = []
    frames = 0
    for name in sorted(names):
        for turn in range(2):
            started = time.monotonic()
            with rt.Application(name, adapter=Neutral()) as page:
                if name in ("app_store", "modelbest_update", "maixhub", "picoclaw"):
                    page.event(5, data=b"sheet\nroot\tDemo\tOffline")
                raw = page.frame()
                starts.append((time.monotonic() - started) * 1000)
                assert len(raw) == 921600 and page.labels and not page.errors, name
                assert len(set(raw[::97])) > 2, name
                borrowed = page.frame(borrowed=True)
                try:
                    assert bytes(borrowed) == raw and not page.errors, name
                finally:
                    borrowed.release()
                frames += 2
            assert not page.handle
    assert root == Path("/opt/pineacam/apps16").resolve(strict=True)
    print(
        "PASS",
        len(names),
        "installed libraries, opens",
        len(starts),
        "offscreen frames",
        frames,
        "median open+draw ms",
        round(statistics.median(starts), 1),
    )


if __name__ == "__main__":
    main()
