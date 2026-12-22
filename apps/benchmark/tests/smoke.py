"""Opt-in short probes on the target. No desktop, camera, mic or history."""

import argparse
import importlib.util
from pathlib import Path
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-short", action="store_true", required=True)
    parser.add_argument(
        "--adapter",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "app/benchmark_adapter.py",
    )
    parser.add_argument("modes", nargs="+", choices=("cpu", "cv", "npu", "stress"))
    args = parser.parse_args()
    spec = importlib.util.spec_from_file_location("pinea_benchmark", args.adapter)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    failed = False
    for mode in dict.fromkeys(args.modes):
        adapter = driver.BenchmarkAdapter(short=True)
        try:
            start = time.monotonic()
            key, value = adapter.request("benchmark_run", mode)
            while True:
                print(mode, key, value, flush=True)
                if key in ("bench_done", "bench_stopped", "bench_error"):
                    failed |= key != "bench_done"
                    break
                event = None
                while event is None:
                    if time.monotonic() - start > 20:
                        event = ("bench_error", "watchdog")
                        break
                    time.sleep(0.015)
                    event = adapter.read()
                key, value = event
        finally:
            adapter.close()
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
