"""Run the C++17 sample through the actual Session without showing a frame."""

import hashlib, sys, time, subprocess, tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import session


class SyntheticTouch:
    def read(self):
        return (123, 234, 0)


def smoke(stop=False):
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        app = "native_smoke"
        binary = base / app / app
        binary.parent.mkdir(mode=0o755)
        subprocess.run(
            [
                "g++",
                "-std=c++17",
                "-Wall",
                "-Wextra",
                "-Werror",
                "-O2",
                str(ROOT / "tests/native_smoke.cpp"),
                "-o",
                str(binary),
            ],
            check=True,
        )
        binary.chmod(0o755)
        digest = hashlib.sha256(binary.read_bytes()).hexdigest()
        with patch.object(session, "APPS", base), patch.dict(session.NATIVE, {app: digest}):
            assert session.verified(app)
            captures = []
            start = time.monotonic()

            def emit(op, data):
                captures.append((round(1000 * (time.monotonic() - start), 1), data))
                if stop:
                    client.request_stop()

            with session.Session(app) as client:
                proc = client.proc
                while client.step(emit, SyntheticTouch()):
                    if time.monotonic() - start > 6:
                        raise TimeoutError("C++ client timed out")
                assert client.ready and client.finished
            assert proc.wait(2) == 0
            assert len(captures) == (1 if stop else 3)
            colors = [bytes((255, 0, 0)), bytes((0, 255, 0)), bytes((0, 0, 255))]
            for (_, frame), color in zip(captures, colors):
                assert frame == color * (640 * 480)
            binary.chmod(0o775)
            assert not session.verified(app)
            print("native stop", stop, "RGB receive times ms", [x for x, _ in captures], flush=True)


if __name__ == "__main__":
    smoke()
    smoke(True)
