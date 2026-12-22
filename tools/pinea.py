"""Offline repository tasks. No device access or installation."""
from pathlib import Path
import argparse
import hashlib
import os
import re
import subprocess
import sys
import tomllib
import zipfile

ROOT = Path(__file__).resolve().parents[1]
GO = ROOT / "agent/MiniCPM_Go"
SDK = ROOT / "frameworks/PineaSDK"
BOARD = tomllib.loads((ROOT / "hardware/pineacam.toml").read_text("utf8"))["board"]
LOCAL = [line.strip() for line in (ROOT / "assets/local.txt").read_text("utf8").splitlines()
         if line.strip() and not line.startswith("#")]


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
    run(sys.executable, "-IB", "-X", "utf8", "-m", "unittest", "discover",
        "-s", "tests/integration", "-v")
    print(f"Checked {len(files)} tracked paths and Python syntax.")


def test():
    run(sys.executable, '-IB', '-X', 'utf8', GO / 'tests/fresh68.py')
    for name in ("holdout70", "transfer70"):
        run(sys.executable, "-IB", "-X", "utf8", GO / "tests" / (name + ".py"), "--self-test")
    run(sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover",
        "-s", "services/o5-board-status")


def host():
    run(sys.executable, "-IB", "-X", "utf8", SDK / "tools/check_apps.py")
    run(sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover",
        "-s", "desktop/PineaDesk/tests")
    run(sys.executable, "-B", "-X", "utf8", "services/PineaNetwork/tests/retry_loopback.py")


def arm64():
    toolchain = Path(os.getenv("PINEA_TOOLCHAIN", SDK / "build/toolchain"))
    local = toolchain / "bin"
    if (local / "rustc.exe").is_file() or (local / "rustc").is_file():
        os.environ["PATH"] = str(local.resolve()) + os.pathsep + os.environ["PATH"]
    args = ["cargo", "check", "--locked", "--offline", "--target", BOARD["target"]]
    run(*args, "--workspace", "--all-targets")
    run(*args, "--manifest-path", GO / "native/crates/harness-core/Cargo.toml", "--all-targets")


def assets(source):
    # A local-only import from a previous flat projects tree. No overwrites.
    if source:
        source = source.resolve(strict=True)
    for name in LOCAL:
        path = ROOT / name
        if (path.resolve() != path or not path.resolve().is_relative_to(ROOT)
                or Path(name).is_absolute() or ".." in Path(name).parts):
            raise SystemExit(f"Unsafe local path: {name}")
        if not git("check-ignore", "--no-index", "--", name).strip() or git("ls-files", "--", name):
            raise SystemExit(f"Local file is not excluded: {name}")
        if source:
            old = source.joinpath(*Path(name).parts[1:])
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


def package():
    # Always use the committed tree, never the working directory.
    if git("status", "--porcelain"):
        raise SystemExit("Commit source changes before packaging.")
    check()
    version = git("show", "HEAD:VERSION").decode().strip()
    if not re.fullmatch(r"\d+\.\d+\.\d+(-[a-z0-9.]+)?", version):
        raise SystemExit("Invalid VERSION")
    name = f"PineaOS-{version}-{git('rev-parse', '--short=12', 'HEAD').decode().strip()}"
    directory = ROOT / "output"
    directory.mkdir(exist_ok=True)
    path = directory / (name + ".zip")
    run("git", "archive", "--format=zip", f"--prefix={name}/", "-o", path, "HEAD")
    with zipfile.ZipFile(path) as archive:
        paths = {n.removeprefix(name + "/") for n in archive.namelist() if not n.endswith("/")}
        if paths != set(git("ls-files", "-z").decode().split("\0")[:-1]) or archive.testzip():
            raise SystemExit("Invalid archive")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".zip.sha256").write_text(f"{digest}  {path.name}\n", encoding="ascii")
    print(path.name, digest)


if __name__ == "__main__":
    commands = {"check": check, "test": test, "host": host, "arm64": arm64, "package": package}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=[*commands, "assets"])
    parser.add_argument("--from-projects", type=Path, help="Only for assets, original flat directory")
    args = parser.parse_args()
    if args.command == "assets":
        assets(args.from_projects)
    elif args.from_projects:
        parser.error("--from-projects requires assets")
    else:
        commands[args.command]()
