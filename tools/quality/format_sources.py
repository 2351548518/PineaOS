"""Check tracked source files, or format them in place with --write."""

import argparse
from collections import defaultdict
import hashlib
from pathlib import Path, PurePosixPath
import runpy
import shutil
import subprocess
import sys
import tomllib


HERE = Path(__file__).resolve().parent
STYLE = runpy.run_path(str(HERE / "source_style.py"))
ROOT = STYLE["ROOT"]


def protected_inputs(manifest, tracked, root):
    """Refuse to silently skip a changed file, a moved input or an entire directory."""
    protected = set()
    for kind in ("generated", "pinned"):
        for digest, paths in manifest[kind].items():
            for path in paths:
                if path not in tracked or path in protected:
                    raise ValueError(f"{path}: stale or duplicate {kind} path")
                if hashlib.sha256((root / path).read_bytes()).hexdigest() != digest:
                    raise ValueError(f"{path}: {kind} input changed, review its generator or pins")
                protected.add(path)
    return protected


def formatter(path):
    suffix = path.suffix
    if suffix in {".py", ".pyi"}:
        return "ruff"
    if suffix == ".rs":
        return "rustfmt"
    if suffix in STYLE["NATIVE"]:
        return "clang-format"
    if suffix in {".mjs", ".js", ".cjs", ".html", ".jsx", ".ts", ".tsx"}:
        return "prettier"
    if suffix in {".bash", ".sh"} or str(path) in STYLE["HOOKS"]:
        return "shfmt"
    if path.name == "Makefile" or suffix in {".cmd", ".bat", ".ps1", ".psm1", ".zsh"}:
        return "layout"
    raise ValueError(f"{path}: no source style policy")


def commands(write):
    return {
        "ruff": ["format", "--no-cache"] + ([] if write else ["--check"]),
        "rustfmt": ["--config", "skip_children=true"] + ([] if write else ["--check"]),
        "clang-format": ["--style=file"] + (["-i"] if write else ["--dry-run", "--Werror"]),
        "prettier": ["--write" if write else "--check"],
        "shfmt": ["-i", "4", "-ci", "-w" if write else "-d"],
    }


def run_batch(program, flags, paths):
    # Limit command length on Windows. Prefix filenames so none can be options.
    for start in range(0, len(paths), 60):
        batch = ["./" + name for name in paths[start : start + 60]]
        subprocess.run([program, *flags, *batch], check=True, cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Change files in place")
    args = parser.parse_args()
    index = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    sources = [
        path
        for name in index.decode("utf-8").split("\0")
        if name and STYLE["is_source"](path := PurePosixPath(name))
    ]
    groups = defaultdict(list)
    for path in sources:
        local = ROOT / path
        if (
            not STYLE["valid_filename"](path)
            or not all(STYLE["valid_directory"](parent) for parent in path.parents if parent.name)
            or local.resolve() != local
            or not local.is_file()
        ):
            raise ValueError(f"{path}: expected a regular source file with a portable name")
        groups[formatter(path)].append(str(path))

    config = tomllib.loads((HERE / "format_inputs.toml").read_text(encoding="utf-8"))
    protected = protected_inputs(config, {str(p) for p in sources}, ROOT)
    options = commands(args.write)
    programs = {}
    for tool in options:
        programs[tool] = shutil.which(tool)
        if not programs[tool]:
            raise ValueError(f"Missing {tool} on PATH. See CONTRIBUTING.md")
    for name in groups["layout"]:
        problems = list(STYLE["issues"](PurePosixPath(name), (ROOT / name).read_bytes()))
        if problems:
            raise ValueError(f"{name}: " + ", ".join(problems))
    for tool, flags in options.items():
        paths = [name for name in groups[tool] if name not in protected]
        print(f"{tool}: {len(paths)}", flush=True)
        run_batch(programs[tool], flags, paths)
    run_batch(programs["ruff"], ["check", "--no-cache", "--quiet"], groups["ruff"])
    print(
        f"{len(sources)} sources, {len(protected)} byte-checked, {len(groups['layout'])} layout-only"
    )


if __name__ == "__main__":
    try:
        main()
    except ValueError as error:
        sys.exit(str(error))
    except subprocess.CalledProcessError as error:
        sys.exit(error.returncode)
