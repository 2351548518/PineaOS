"""Offline repository tasks. No device access or installation."""

from pathlib import Path
import argparse
import os
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
GO = ROOT / "agent/MiniCPM_Go"
SDK = ROOT / "frameworks/PineaSDK"
BOARD = tomllib.loads((ROOT / "hardware/pineacam.toml").read_text("utf8"))["board"]
LOCAL = [
    line.strip()
    for line in (ROOT / "assets/local.txt").read_text("utf8").splitlines()
    if line.strip() and not line.startswith("#")
]


def run(*args, cwd=ROOT):
    subprocess.run(args, check=True, cwd=cwd)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def check():
    files = git("ls-files", "-z").decode().split("\0")[:-1]
    if not files or "Cargo.toml" not in files:
        raise SystemExit("Run inside a Git checkout with the workspace tracked.")
    for name in files:
        path = ROOT / name
        if path.is_symlink() or not path.is_file():
            raise SystemExit(f"Unavailable source file: {name}")
        if path.suffix == ".py":
            compile(path.read_bytes(), name, "exec")
    run(
        sys.executable,
        "-IB",
        "-X",
        "utf8",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests/integration",
        "-v",
    )
    task("tools/quality/source_style.py")
    task("tools/build/models.py", "--check")
    task("tools/build/assets.py", "--check")
    task("third_party/check.py")
    print(f"Checked {len(files)} tracked paths and Python syntax.")


def test():
    task("tests/agent/run.py")
    task("third_party/test_manifest.py")
    run(
        sys.executable,
        "-IB",
        "-X",
        "utf8",
        "-m",
        "unittest",
        "discover",
        "-s",
        "tests/regression",
        "-v",
    )
    run(
        sys.executable,
        "-B",
        "-X",
        "utf8",
        "-m",
        "unittest",
        "discover",
        "-s",
        "services/o5-board-status",
    )


def host():
    task("tests/regression/host.py")


def task(name, *args):
    run(sys.executable, "-IB", "-X", "utf8", ROOT / name, *args)


def package():
    task("tools/packaging/source.py")


def bindings():
    task("tools/build/models.py")
    task("tools/build/assets.py")


def arm64():
    toolchain = Path(os.getenv("PINEA_TOOLCHAIN", SDK / "build/toolchain"))
    local = toolchain / "bin"
    if (local / "rustc.exe").is_file() or (local / "rustc").is_file():
        os.environ["PATH"] = str(local.resolve()) + os.pathsep + os.environ["PATH"]
    args = ["cargo", "check", "--locked", "--offline", "--target", BOARD["target"]]
    run(*args, "--workspace", "--all-targets")
    for workspace in (GO, ROOT / "services"):
        run(*args, "--manifest-path", workspace / "Cargo.toml", "--workspace", "--all-targets")


def assets(source):
    # A local-only import from a previous flat projects tree. No overwrites.
    if source:
        source = source.resolve(strict=True)
    for name in LOCAL:
        path = ROOT / name
        if (
            path.resolve() != path
            or not path.resolve().is_relative_to(ROOT)
            or Path(name).is_absolute()
            or ".." in Path(name).parts
        ):
            raise SystemExit(f"Unsafe local path: {name}")
        if not git("check-ignore", "--no-index", "--", name).strip() or git("ls-files", "--", name):
            raise SystemExit(f"Local file is not excluded: {name}")
        if source:
            # Flat project backups predate the UI fixture directory migration.
            legacy = name.replace("/tests/fixtures/legacy_ui/", "/tests/fixtures/v53_ui/")
            old = source.joinpath(*Path(legacy).parts[1:])
            if old.resolve() != old or not old.is_file():
                raise SystemExit(f"Missing or linked input for {name}")
            if path.exists():
                if old.read_bytes() != path.read_bytes():
                    raise SystemExit(f"Refusing to overwrite {name}")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as out:
                    out.write(old.read_bytes())
                if old.read_bytes() != path.read_bytes():
                    raise SystemExit(f"Copy failed: {name}")
        print("local" if path.is_file() else "absent", name)


if __name__ == "__main__":
    commands = {
        "check": check,
        "test": test,
        "host": host,
        "arm64": arm64,
        "package": package,
        "bindings": bindings,
        "devices": lambda: task("tools/cross_compile/services.py"),
        "profile": lambda: task("tools/profiling/footprint.py"),
    }
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=[*commands, "assets", "format"])
    parser.add_argument(
        "--write", action="store_true", help="Apply formatters to tracked source files"
    )
    parser.add_argument(
        "--from-projects", type=Path, help="Only for assets, original flat directory"
    )
    args = parser.parse_args()
    if args.write and args.command != "format":
        parser.error("--write requires format")
    if args.command == "format":
        task("tools/quality/format_sources.py", *(["--write"] if args.write else []))
    elif args.command == "assets":
        assets(args.from_projects)
        task("tools/build/assets.py", "--check", "--local-audio")
    elif args.from_projects:
        parser.error("--from-projects requires assets")
    else:
        commands[args.command]()
