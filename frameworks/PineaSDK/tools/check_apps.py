"""Run the host suites in separate interpreters. Never start board scripts."""

from pathlib import Path
import argparse
import subprocess
import sys

SDK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SDK))
from build import APPS, ROOT, project_path


def offline(event, args):
    # Allow only the synthetic HTTP endpoints and Windows asyncio socketpair.
    if event == "socket.connect" and args[1] in ("/run/pinea-camera.sock", "/run/pinea-audio.sock"):
        # Mocked Maix tests run without access to any actual device broker.
        raise FileNotFoundError("isolated test")
    if event in ("socket.connect", "socket.bind", "socket.sendto"):
        if args[1][0] not in ("127.0.0.1", "::1"):
            raise PermissionError("This suite is limited to loopback")
    elif event == "socket.getaddrinfo" and args[0] not in ("localhost", "127.0.0.1", "::1"):
        raise PermissionError("External resolution disabled")


def suites(names):
    for name in names:
        root = ROOT / project_path(name)
        yield from sorted((root / "tests").glob("test_*.py"))
        if name == "PineaSDK":
            yield SDK / "tools" / "test_original_projects.py"


def child(path):
    import unittest

    sys.addaudithook(offline)
    suite = unittest.defaultTestLoader.discover(str(path.parent), pattern=path.name)
    result = unittest.TextTestRunner().run(suite)
    print("APP_TESTS", result.testsRun, len(result.skipped))
    return 0 if result.testsRun and result.wasSuccessful() else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("projects", nargs="*", help="PineaSDK and app IDs. Default is all.")
    parser.add_argument("--suite", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    names = list(dict.fromkeys(args.projects or ["PineaSDK", *APPS]))
    if not set(names) <= {"PineaSDK", *APPS}:
        parser.error("Unknown project")
    files = list(suites(names))
    if args.suite:
        if args.suite not in files:
            parser.error("Unknown host test suite")
        return child(args.suite)
    if not files:
        parser.error("No host test suites for the requested projects")
    count = skipped = 0
    failed = []
    for path in files:
        label = path.relative_to(ROOT)
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(Path(__file__).resolve()),
            "--suite",
            str(path),
        ]
        try:
            proc = subprocess.run(
                cmd, cwd=ROOT, capture_output=True, encoding="utf8", errors="replace", timeout=90
            )
        except subprocess.TimeoutExpired:
            print("TIMEOUT", label, flush=True)
            failed.append(label)
            continue
        line = proc.stdout.splitlines()[-1:] or [""]
        fields = line[0].split()
        if len(fields) != 3 or fields[0] != "APP_TESTS" or not all(v.isdigit() for v in fields[1:]):
            failed.append(label)
            print("INVALID", label, proc.stdout, proc.stderr, flush=True)
            continue
        count += int(fields[1])
        skipped += int(fields[2])
        print(label, "ran", fields[1], "skipped", fields[2], flush=True)
        if proc.returncode:
            failed.append(label)
            print(proc.stdout, proc.stderr, flush=True)
    print(f"{len(files)} suites, {count} tests, {skipped} skipped, {len(failed)} failed suites")
    return int(bool(failed))


if __name__ == "__main__":
    raise SystemExit(main())
