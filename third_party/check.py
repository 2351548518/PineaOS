"""Offline consistency checks for the public dependency and local input index."""

import hashlib
from pathlib import Path, PurePosixPath
import re
import sys
import tomllib
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
LOCKS = {"Cargo.lock", "agent/MiniCPM_Go/Cargo.lock", "services/Cargo.lock"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def relative(value):
    require(
        isinstance(value, str) and value and not any(c in value for c in ":\\\\"),
        f"invalid repository path {value!r}",
    )
    p = PurePosixPath(value)
    require(
        not p.is_absolute() and p.parts and ".." not in p.parts and value == str(p),
        f"invalid repository path {value!r}",
    )
    return p


def public(root, value):
    path = root / relative(value)
    require(path.resolve() == path and path.is_file(), f"missing or linked public input {value}")
    return path


def lines(path):
    return [
        v.strip()
        for v in path.read_text("utf8").splitlines()
        if v.strip() and not v.lstrip().startswith("#")
    ]


def check(root, data):
    require(data["schema"] == 1, "unexpected schema")
    require(
        len(data["lockfiles"]) == len(LOCKS) and set(data["lockfiles"]) == LOCKS,
        "check all three workspaces",
    )
    crates = 0
    for name in data["lockfiles"]:
        packages = tomllib.loads(public(root, name).read_text("utf8"))["package"]
        require(packages, f"{name} has no packages")
        for package in packages:
            require(
                "source" not in package and "checksum" not in package,
                f"{name} contains an external crate {package['name']}, review the manifest",
            )
            crates += 1

    pins = []
    for group in ("python", "component"):
        require(data[group], f"empty {group}")
        for name, info in data[group].items():
            url = urlsplit(info["source"])
            require(
                url.scheme == "https" and url.hostname and not (url.username or url.password),
                f"invalid upstream for {name}",
            )
            require(info["usage"].strip(), f"missing usage for {name}")
            path, marker = info["evidence"]
            require(
                marker and marker in public(root, path).read_text("utf8"),
                f"review use of {name} in {path}",
            )
            if group == "python":
                require(
                    url.hostname == "pypi.org" and url.path == f"/project/{name}/",
                    f"invalid Python project URL for {name}",
                )
                if "ci" in info:
                    pins.append(f"{name}=={info['ci']}")
    require(
        sorted(pins) == sorted(lines(public(root, "tools/requirements-ci.txt"))),
        "Python CI pins differ from tools/requirements-ci.txt",
    )

    require(data["generated"], "missing generated resources")
    for name, info in data["generated"].items():
        public(root, info["generator"])
        actual = hashlib.sha256(public(root, name).read_bytes()).hexdigest()
        require(info["sha256"] == actual, f"{name} changed, review generator and digest")

    # Validate names only. Never stat, read or try to fetch the optional assets.
    listed = []
    for group, names in data["local"].items():
        require(names and re.fullmatch("[a-z_]+", group), f"invalid local group {group}")
        listed.extend(str(relative(n)) for n in names)
    require(len(listed) == len(set(listed)), "duplicate local resource")
    require(
        sorted(listed) == sorted(lines(public(root, "assets/local.txt"))),
        "local resource index differs from assets/local.txt",
    )
    return (
        f"third_party: {len(data['python'])} Python packages, {len(pins)} CI pins, "
        f"{len(data['component'])} components, {crates} local Rust packages, "
        f"{len(data['generated'])} generated resources, {len(listed)} local inputs"
    )


if __name__ == "__main__":
    try:
        print(
            check(ROOT, tomllib.loads(public(ROOT, "third_party/manifest.toml").read_text("utf8")))
        )
    except (ValueError, KeyError, AttributeError, TypeError, OSError) as exc:
        sys.exit(f"third_party: {exc}")
