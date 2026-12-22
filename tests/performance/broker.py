"""Linux IPC round trips under an isolated test directory, never a production endpoint."""

from pathlib import Path
import argparse
import socket
import statistics
import subprocess
import tempfile
import time


def sample(binary, count):
    with tempfile.TemporaryDirectory() as temp:
        path = str(Path(temp) / "broker.sock")
        with subprocess.Popen([binary, "--listen", path]) as proc:
            try:
                for _ in range(200):
                    if Path(path).exists() or proc.poll() is not None:
                        break
                    time.sleep(0.01)
                values = []
                for _ in range(count + 5):
                    start = time.perf_counter_ns()
                    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                        s.settimeout(2)
                        s.connect(path)
                        s.sendall(b"STATUS\n")
                        with s.makefile("rb") as stream:
                            if stream.readline(32) != b"S1 0\n":
                                raise RuntimeError("Unexpected response")
                    values.append((time.perf_counter_ns() - start) / 1000)
                values = sorted(values[5:])
                print(
                    binary.name,
                    f"n={count} median={statistics.median(values):.0f}us",
                    f"p95={values[(95 * count - 1) // 100]:.0f}us",
                )
            finally:
                proc.terminate()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bin", type=Path, required=True)
    cli.add_argument("-n", type=int, default=100)
    args = cli.parse_args()
    if not 20 <= args.n <= 10000:
        cli.error("choose 20..10000 samples")
    for role in ["camera", "audio", "power"]:
        sample(args.bin.resolve() / ("pinea-" + role), args.n)
