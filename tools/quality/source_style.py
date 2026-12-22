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
    ".bash",
    ".hh",
    ".hxx",
    ".html",
    ".jsx",
    ".psm1",
    ".pyi",
    ".zsh",
    ".bat",
    ".c",
    ".cc",
    ".cjs",
    ".cmd",
    ".cpp",
    ".cxx",
    ".h",
    ".hpp",
    ".js",
    ".mjs",
    ".ps1",
    ".py",
    ".rs",
    ".sh",
    ".ts",
    ".tsx",
}
# Add a name here only if the number identifies a chip, API, algorithm or format.
TERMS = {
    "aarch64",
    "arm64",
    "ax630c",
    "crc32",
    "h264",
    "h265",
    "i2c",
    "i2s",
    "ipv4",
    "ipv6",
    "mp3",
    "mp4",
    "o5",
    "sha256",
    "utf8",
    "v4l2",
    "yolo11",
}
# Package-manager hooks run in priority order. Keep their published names.
HOOKS = {"services/PineaNetwork/system/61-pinea-dns", "services/PineaNetwork/system/pinea-idle"}


# Deployed application/service names are public IDs, not release counters.
PRODUCT_DIRS = {
    "apps/map_ocr_cam2",
    "apps/map_omni_cam2",
    "apps/map_vision_cam2",
    "apps/map_voxcpm_cam2",
    "apps/thermal160_camera",
    "apps/thermal256_camera",
    "apps/thermal256_night_vision",
    "apps/yolo11_seg",
    "hardware/ax630c",
    "services/o5-board-status",
}
# The filename is part of the firmware identity or the system loading order.
DEPLOYED_FILES = HOOKS | {
    "desktop/PineaDesk/tests/fixtures/firmware_1_1_12.json",
    "system/config/62-pinea.conf",
    "system/config/95-pinea-speaker.conf",
    "system/config/98-pinea-bt.conf",
}
NATIVE = {".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".hh", ".hxx", ".rs"}
INCLUDE = re.compile(
    r'^[ \t]*(?:#[ \t]*include[ \t]*|#\[path\s*=\s*|'
    r'include(?:_bytes|_str)?!\(\s*)"([^"\n]+)"',
    re.MULTILINE,
)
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
    if not path.as_posix().isascii() or not re.fullmatch(r"[A-Za-z_.-][A-Za-z0-9_.-]*", path.name):
        return False
    if not re.search("[0-9]", path.name):
        return True
    name = path.as_posix()
    if name in PRODUCT_DIRS:
        return True
    if re.fullmatch(r"system/kernel/config/linux-\d+\.\d+\.\d+", name):
        return True
    return all(
        not re.search("[0-9]", word) or word in TERMS for word in re.split("[-_]", path.name)
    )


def valid_path(path):
    """Cover docs, manifests and assets as well as executable source names."""
    if not path.as_posix().isascii() or not re.fullmatch(r"[A-Za-z0-9_.-]+", path.name):
        return False
    if is_source(path):
        return valid_filename(path)
    if path.as_posix() in DEPLOYED_FILES:
        return True
    return all(
        not re.search("[0-9]", word) or word in TERMS for word in re.split("[-_.]", path.name)
    )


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


DOC_LINK = re.compile(r"\]\(([^#)\s]+)(?:#[^)]*)?\)")


def documentation_links(path, text, tracked):
    """Check repository-relative source links. Logs and adjacent reference repos are external."""
    for href in DOC_LINK.findall(text):
        if ":" in href or href.startswith("/"):
            continue
        target = posixpath.normpath(posixpath.join(path.parent.as_posix(), href))
        if target.startswith("../"):
            continue
        suffix = PurePosixPath(target).suffix.lower()
        if suffix in EXTENSIONS | {".md", ".toml"} and target not in tracked:
            yield f"{path}: missing or incorrectly cased source link {href!r}"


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
    if path.suffix in (".py", ".pyi") and stem in {"__init__", "__main__"}:
        return True
    return all(re.fullmatch("[a-z]+", word) or word in TERMS for word in stem.split("_"))


def issues(path, data):
    if not valid_filename(path):
        yield "use ASCII lower_snake_case without iteration numbers"
    if path.suffix in (".py", ".pyi") and path.stem in sys.stdlib_module_names:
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


def lookup_path(key, names, directories, tracked):
    """Resolve direct and intermediate paths without inventing missing files."""
    if key in names:
        return names[key]
    for old, new in directories.items():
        if key == old:
            return new
        if key.startswith(old + "/"):
            updated = new + key[len(old) :]
            if updated in tracked:
                return updated
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lookup", metavar="OLD_PATH", help="look up a former repository path")
    args = parser.parse_args()
    index = tomllib.loads(NAMES.read_text(encoding="utf-8"))
    names, moved = index["renamed"], index["directories"]
    tracked = set(
        subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        .decode("utf-8")
        .split("\0")[:-1]
    )
    if args.lookup:
        key = PurePosixPath(args.lookup.replace("\\", "/")).as_posix()
        result = lookup_path(key, names, moved, tracked)
        if not result:
            parser.error("no migration recorded for this exact repository path")
        print(result)
        return 0
    errors = list(validate_names(names, tracked))
    seen = set()
    directories = {
        parent
        for name in tracked
        for parent in PurePosixPath(name).parents
        if parent != PurePosixPath(".")
    }
    errors.extend(validate_names(moved, {p.as_posix() for p in directories}))
    for directory in sorted(directories):
        if not valid_directory(directory):
            errors.append(f"{directory}: use ASCII directory names without release counters")
    if len({p.as_posix().casefold() for p in directories}) != len(directories):
        errors.append("case-insensitive directory collision")
    all_paths = {p.as_posix().casefold() for p in directories}
    configs = 0
    for name in sorted(tracked):
        path = PurePosixPath(name)
        if path.suffix == ".md":
            errors.extend(documentation_links(path, (ROOT / path).read_text("utf-8"), tracked))
        if path.suffix in {".toml", ".json"}:
            try:
                validate_config(path, ROOT.joinpath(path).read_bytes())
            except ValueError as error:
                errors.append(f"{path}: {error}")
            configs += 1
        if name.casefold() in all_paths:
            errors.append(f"case-insensitive path collision: {name}")
        all_paths.add(name.casefold())
        if not is_source(path):
            if not valid_path(path):
                errors.append(
                    f"{path}: use portable descriptive filenames without release counters"
                )
            continue
        seen.add(name.casefold())
        data = ROOT.joinpath(path).read_bytes()
        errors.extend(f"{name}: {problem}" for problem in issues(path, data))
        if path.suffix in NATIVE:
            errors.extend(native_includes(path, data, tracked))
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(
        f"Style: {len(seen)} sources, {len(directories)} directories, "
        f"{configs} configurations, {len(names)} historical paths"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
