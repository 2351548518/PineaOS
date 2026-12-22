"""Only needed while an independent application owns the display."""

import os, sys, time, signal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def main():
    from system_bar import publish
    from exclusive_flag import ExclusiveFlag
    import threading

    done = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: done.set())
    layer = ExclusiveFlag()
    try:
        while not done.is_set() and os.getppid() != 1:
            try:
                publish()
                layer.tick(True)
            except (OSError, RuntimeError, ValueError):
                layer.close()
            done.wait(0.5)
    finally:
        layer.close()


if __name__ == "__main__" and sys.argv[1:] == ["--exclusive"]:
    main()
