"""Repository path and whitespace policy. Standard library only, no board access."""

import argparse
import json
from pathlib import Path, PurePosixPath
import posixpath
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


# Grandfather only exact pre-existing module roots referenced by manifests,
# board staging scripts or frozen captures. No wildcard for new numbered paths.
COMPATIBILITY_DIRS = {
    "agent/MiniCPM_Go/docs/prototype63",
    "agent/MiniCPM_Go/docs/qa53",
    "agent/MiniCPM_Go/native/agent/mcp51",
    "agent/MiniCPM_Go/native/ui53",
    "agent/MiniCPM_Go/native/voice52",
    "agent/MiniCPM_Go/tests/fixtures/v53_ui",
    "agent/MiniCPM_Go/tools/offline70",
    "desktop/PineaDesk/docs/control42",
    "desktop/PineaDesk/tools/pets32",
    "frameworks/PineaSDK/native59",
}
# Deployed application/service names are public IDs, not release counters.
PRODUCT_DIRS = {
    "apps/map_ocr_cam2", "apps/map_omni_cam2", "apps/map_vision_cam2",
    "apps/map_voxcpm_cam2", "apps/thermal160_camera", "apps/thermal256_camera",
    "apps/thermal256_night_vision", "apps/yolo11_seg", "hardware/ax630c",
    "services/o5-board-status",
}
NATIVE = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".rs"}
INCLUDE = re.compile(r'^[ \t]*(?:#[ \t]*include[ \t]*|#\[path\s*=\s*|'
                     r'include(?:_bytes|_str)?!\(\s*)"([^"\n]+)"', re.MULTILINE)
INCLUDE_ROOTS = {
    "services/PineaBluetooth/tests": "services/PineaBluetooth/src",
    "services/PineaNetwork/tests": "agent/MiniCPM_Go/native/agent/models",
}
EXTERNAL_HEADERS = {
    ("agent/MiniCPM_Go/native/observe.c", "ax_vo_api.h"),
    ("hardware/display/camera_vo.cpp", "ax_sys_api.h"),
    ("hardware/display/settings_vo.cpp", "ax_ivps_api.h"),
}


def valid_directory(path):
    if not path.name.isascii():
        return False
    if not re.search("[0-9]", path.name):
        return True
    name = path.as_posix()
    if name in PRODUCT_DIRS or name in COMPATIBILITY_DIRS:
        return True
    if re.fullmatch(r"system/kernel/config/linux-\d+\.\d+\.\d+", name):
        return True
    return all(not re.search("[0-9]", word) or word in TERMS
               for word in re.split("[-_]", path.name))


def native_includes(path, data, tracked):
    """Check local includes against the Git tree with Linux case sensitivity."""
    for name in INCLUDE.findall(data.decode("utf-8", errors="replace")):
        if (path.as_posix(), name) in EXTERNAL_HEADERS:
            continue
        roots = [path.parent.as_posix()]
        alternate = INCLUDE_ROOTS.get(roots[0])
        if alternate:
            roots.append(alternate)
        if not any(posixpath.normpath(posixpath.join(base, name)) in tracked for base in roots):
            yield f"{path}: untracked or incorrectly cased include {name!r}"


def unique_keys(items):
    output = {}
    for key, value in items:
        if key in output:
            raise ValueError(f"duplicate JSON key {key!r}")
        output[key] = value
    return output


def invalid_constant(value):
    raise ValueError(f"invalid JSON number {value}")


def validate_config(path, raw):
    text = raw.decode("utf-8")
    if path.suffix == ".toml":
        tomllib.loads(text)
    elif path.suffix == ".json":
        json.loads(text, object_pairs_hook=unique_keys, parse_constant=invalid_constant)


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
    if path.suffix == ".py" and path.stem in sys.stdlib_module_names:
        yield "module shadows Python standard library"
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
    directories = {parent for name in tracked for parent in PurePosixPath(name).parents
                   if parent != PurePosixPath(".")}
    for directory in sorted(directories):
        if not valid_directory(directory):
            errors.append(f"{directory}: use ASCII directory names without release counters")
    if len({p.as_posix().casefold() for p in directories}) != len(directories):
        errors.append("case-insensitive directory collision")
    configs = 0
    for name in sorted(tracked):
        path = PurePosixPath(name)
        if path.suffix in {".toml", ".json"}:
            try:
                validate_config(path, ROOT.joinpath(path).read_bytes())
            except ValueError as error:
                errors.append(f"{path}: {error}")
            configs += 1
        if not is_source(path):
            continue
        if name.casefold() in seen:
            errors.append(f"case-insensitive collision: {name}")
        seen.add(name.casefold())
        data = ROOT.joinpath(path).read_bytes()
        errors.extend(f"{name}: {problem}" for problem in issues(path, data))
        if path.suffix in NATIVE:
            errors.extend(native_includes(path, data, tracked))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"Style: {len(seen)} sources, {len(directories)} directories, "
          f"{configs} configurations, {len(names)} historical paths")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
