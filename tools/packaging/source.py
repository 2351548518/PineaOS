"""Archive the clean committed public source and verify every member."""

from pathlib import Path
import hashlib
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def run(*args, cwd=ROOT):
    subprocess.run(args, check=True, cwd=cwd)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def package():
    # Always use the committed tree, never the working directory.
    if git("status", "--porcelain"):
        raise SystemExit("Commit source changes before packaging.")
    run(sys.executable, "-IB", "-X", "utf8", ROOT / "tools/pinea.py", "check")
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
    package()
