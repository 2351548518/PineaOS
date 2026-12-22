"""Repository path and whitespace policy. Standard library only, no board access."""

import argparse
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[2]
NAMES = Path(__file__).with_name("source_names.toml")
EXTENSIONS = {
    ".bat", ".c", ".cc", ".cjs", ".cmd", ".cpp", ".cxx", ".h", ".hpp", ".js",
    ".mjs", ".ps1", ".py", ".rs", ".sh", ".ts", ".tsx",
}
# Add a name here only if the number identifies a chip, API, algorithm or format.
TERMS = {
    "aarch64", "arm64", "ax630c", "crc32", "h264", "h265", "i2c", "i2s", "ipv4",
    "ipv6", "mp3", "mp4", "o5", "sha256", "utf8", "v4l2", "yolo11",
}
# Package-manager hooks run in priority order. Keep their published names.
HOOKS = {"services/PineaNetwork/system/61-pinea-dns", "services/PineaNetwork/system/pinea-idle"}


def is_source(path):
    return path.suffix.lower() in EXTENSIONS or path.name == "Makefile" or str(path) in HOOKS


def valid_filename(path):
    if not path.as_posix().isascii():
        return False
    if path.name == "Makefile" or str(path) in HOOKS:
        return True
    if path.suffix not in EXTENSIONS:
        return False
    stem = path.stem
    if path.suffix in {".js", ".mjs", ".cjs", ".ts", ".tsx"}:
        stem = stem.removesuffix(".test")
    if path.suffix == ".py" and stem in {"__init__", "__main__"}:
        return True
    return all(re.fullmatch("[a-z]+", word) or word in TERMS for word in stem.split("_"))


def issues(path, data):
    if not valid_filename(path):
        yield "use ASCII lower_snake_case without iteration numbers"
    if data.startswith(b"\xef\xbb\xbf"):
        yield "UTF-8 BOM"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        yield "invalid UTF-8"
        return
    if path.suffix in {".cmd", ".bat"}:
        data = data.replace(b"\r\n", b"\n")
    if b"\r" in data:
        yield "unexpected carriage return"
    if data and not data.endswith(b"\n"):
        yield "missing final newline"
    if re.search(rb"[ \t]+$", data, re.MULTILINE):
        yield "trailing whitespace"
    if path.name != "Makefile" and re.search(rb"^ *\t", data, re.MULTILINE):
        yield "tab indentation"


def validate_names(names, tracked):
    """Each historical path identifies one current tracked file, never a board destination."""
    current = set()
    for old, new in names.items():
        for name in (old, new):
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts or "\\" in name or ":" in name:
                yield f"not a repository-relative path: {name!r}"
        if old in tracked or new not in tracked or new.casefold() in current:
            yield f"stale or ambiguous migration: {old} -> {new}"
        current.add(new.casefold())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lookup", metavar="OLD_PATH", help="look up a former repository path")
    args = parser.parse_args()
    names = tomllib.loads(NAMES.read_text(encoding="utf-8"))["renamed"]
    if args.lookup:
        key = PurePosixPath(args.lookup.replace("\\", "/")).as_posix()
        if key not in names:
            parser.error("no migration recorded for this exact repository path")
        print(names[key])
        return 0
    tracked = set(subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=ROOT
    ).decode("utf-8").split("\0")[:-1])
    errors = list(validate_names(names, tracked))
    seen = set()
    for name in sorted(tracked):
        path = PurePosixPath(name)
        if not is_source(path):
            continue
        if name.casefold() in seen:
            errors.append(f"case-insensitive collision: {name}")
        seen.add(name.casefold())
        data = ROOT.joinpath(path).read_bytes()
        errors.extend(f"{name}: {problem}" for problem in issues(path, data))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Style: {len(seen)} sources, {len(names)} unambiguous historical paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
