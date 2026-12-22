"""Build the MIT kit bundle from local dsh-Go or export a plugin to workspace JSON."""

import argparse
import base64
import json
import zlib
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import node_npm

APP = Path(__file__).resolve().parents[1] / "app"
DEFAULT = APP.parents[3] / "reference" / "dsh-Go"
EXAMPLES = ("toolbox", "quick", "usage", "styles", "album", "workbench", "files")


def files(path):
    for f in sorted(path.rglob("*")):
        name = f.relative_to(path).as_posix()
        if name == "package-lock.json" or "node_modules" in name.split("/"):
            continue
        if f.is_symlink():
            raise ValueError("Supply ordinary data and source files only")
        if f.is_file() and (
            name in {"LICENSE", "package.json", "cordis.patch.yml"}
            or f.suffix in (".js", ".mjs", ".cjs", ".json")
            and not {".git", "test", "tests", "scripts"}.intersection(name.split("/"))
        ):
            yield name, f


def bundle(repo, fetch=False):
    core = list(node_npm.core(repo, fetch))
    dst = APP / "addons/node" if (APP / "addons/node/node_plugins.py").is_file() else APP
    with zipfile.ZipFile(dst / "node_bundle.zip", "w") as archive:

        def add(key, value):
            archive.writestr(zipfile.ZipInfo(key), value, compress_type=zipfile.ZIP_DEFLATED)

        for folder, dst in [(repo / "sdk/plugin-kit", "node_modules/@dsh-go/plugin-kit")] + [
            (repo / "examples/plugins" / ("dsh-go-example-" + name), "builtins/" + name)
            for name in EXAMPLES
        ]:
            if not (folder / "LICENSE").read_text("utf8").startswith("MIT License"):
                raise ValueError("Missing MIT license")
            for name, f in files(folder):
                if name in ("LICENSE", "package.json", "cordis.patch.yml") or name.startswith(
                    ("lib/", "schema/")
                ):
                    add(dst + "/" + name, f.read_bytes())
        for key, content in core:
            add(key, content)
        demo = APP.parent / "examples" / "duration.node.json"
        if demo.is_file():
            add("builtins/duration.node.json", demo.read_bytes())


def pack(source, cache=node_npm.CACHE, fetch=False):
    sys.path.insert(0, str(APP))
    from node_plugins import encode, decode

    raw = {
        "format": "pineacam.node.v1",
        "files": {k: f.read_text("utf8") for k, f in files(source)},
    }
    pkg = json.loads(raw["files"]["package.json"])
    deps = set(pkg.get("dependencies", {})) - set(node_npm.HOST) - {"@dsh-go/plugin-kit"}
    if deps:
        lock = json.loads((source / "package-lock.json").read_text("utf8"))
        if pkg["dependencies"] != lock["packages"][""].get("dependencies"):
            raise ValueError("package.json dependencies differ from package-lock.json")
        modules = node_npm.resolve(lock, cache, fetch)
        raw["format"] = "pineacam.node.v2"
        raw["npm"] = base64.b64encode(zlib.compress(encode(modules).encode(), 9)).decode()
    value = encode(raw)
    decode(value)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, nargs="?", const=DEFAULT)
    parser.add_argument("--cache", type=Path, default=node_npm.CACHE)
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Fetch missing lockfile tarballs from registry.npmjs.org",
    )
    parser.add_argument("source", type=Path, nargs="?")
    parser.add_argument("dest", type=Path, nargs="?")
    args = parser.parse_args()
    if args.bundle:
        bundle(args.bundle, args.fetch)
    elif args.source and args.dest:
        raw = pack(args.source, args.cache, args.fetch)
        with args.dest.open("x", encoding="utf8") as out:
            out.write(raw)
    else:
        parser.error("supply --bundle or source and dest")
