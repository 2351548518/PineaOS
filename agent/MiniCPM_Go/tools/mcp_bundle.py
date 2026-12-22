"""Turn an audited npm .tgz into a local Cordis tool archive. Offline only.
This utility never runs npm, JavaScript or package lifecycle scripts."""

from pathlib import Path
import argparse, base64, hashlib, importlib.util, json, re, tempfile, zlib

spec = importlib.util.spec_from_file_location("pinea_npm", Path(__file__).with_name("node_npm.py"))
npm = importlib.util.module_from_spec(spec)
spec.loader.exec_module(npm)


def require(v, msg):
    if not v:
        raise ValueError(msg)


def encode(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def compress(raw):
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def resolve_entry(pkg, files):
    def choose(value):
        if isinstance(value, str):
            root = value.removeprefix("./")
            if root in files and root.endswith((".js", ".cjs", ".mjs")):
                return root
            return
        if isinstance(value, dict):
            for k in (".", "node", "node-addons", "import", "default", "require"):
                if k not in value or k == "node-addons":
                    continue
                candidate = choose(value[k])
                if candidate:
                    return candidate
        elif isinstance(value, list):
            for item in value:
                candidate = choose(item)
                if candidate:
                    return candidate

    for field in ("exports", "main", "module"):
        if field not in pkg:
            continue
        path = choose(pkg[field])
        if path:
            return path
        if field == "exports":
            raise ValueError("Package does not export a supported root entry")
    for candidate in ("index.js", "index.mjs", "index.cjs"):
        if candidate in files:
            return candidate
    raise ValueError("No ESM/CommonJS entry")


def pack(archive, name, version, integrity, lock=None, cache=npm.CACHE):
    require(
        re.fullmatch(npm.MODULE, name)
        and not name.startswith(("@deepseek-ai/", "@dsh-go/"))
        and len(name.split("/")[-1]) <= 64,
        "Unsupported package name",
    )
    require(re.fullmatch(r"\d+\.\d+\.\d+[\w.+-]*", version), "Expected a pinned version")
    require(archive.stat().st_size <= npm.BUDGET, "Archive too large")
    source = archive.read_bytes()
    require(
        integrity == "sha512-" + base64.b64encode(hashlib.sha512(source).digest()).decode(),
        "npm integrity mismatch",
    )
    with tempfile.TemporaryDirectory(prefix="mcp52-pack-") as tmp:
        dst = Path(tmp) / (name.replace("/", "+") + "-" + version + ".tgz")
        dst.write_bytes(source)
        files = npm.load_archive(name, dict(version=version, integrity=integrity), Path(tmp), False)
    pkg = json.loads(files["package.json"])
    pkg["main"] = resolve_entry(pkg, files)
    files["package.json"] = encode(pkg).decode()
    for key, value in files.items():
        require(
            re.fullmatch("[a-zA-Z0-9_@][a-zA-Z0-9_+@~./-]{0,159}", key)
            and all(not seg.startswith(".") for seg in key.split("/"))
            and "\0" not in value,
            "Unsupported path or text encoding",
        )
    deps = set(pkg.get("dependencies", {})) - set(npm.HOST) - {"@dsh-go/plugin-kit"}
    package = {"files": files, "format": "pineacam.node.v1"}
    if deps:
        require(
            lock is not None and lock.stat().st_size <= 4 * 1024 * 1024,
            "Provide a reviewed npm lockfile and cache",
        )
        locked = json.loads(lock.read_text("utf-8-sig"))
        root = locked["packages"][""]
        require(
            root.get("name") == name
            and root.get("version") == version
            and root.get("dependencies") == pkg.get("dependencies"),
            "Lock does not describe this plugin",
        )
        trees = npm.resolve(locked, cache, False)
        require(sum(len(f) for f in trees.values()) + len(files) <= 288, "Too many files")
        for parts in trees.values():
            dep = json.loads(parts["package.json"])
            require(
                not dep["name"].startswith(("@deepseek-ai/", "@dsh-go/")),
                "Cannot shadow platform packages",
            )
        blob = encode(trees)
        require(len(blob) <= 524288, "npm payload exceeds 512 KiB")
        package.update(format="pineacam.node.v2", npm=compress(blob))
    require(len(files) <= 128, "Too many plugin files")
    raw = encode(package)
    if len(raw) <= 48000:
        return raw
    require(len(raw) <= 1_048_576, "Reviewed plugin payload exceeds 1 MiB")
    large = encode({"format": "pineacam.mcp.v3", "packed": compress(raw)})
    require(len(large) <= 262144, "Reviewed plugin archive exceeds 256 KiB")
    return large


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("archive", type=Path)
    cli.add_argument("output", type=Path)
    cli.add_argument("--name", required=True)
    cli.add_argument("--version", required=True)
    cli.add_argument("--integrity", required=True, help="Reviewed SHA-512 npm integrity value")
    cli.add_argument("--lock", type=Path)
    cli.add_argument("--cache", type=Path, default=npm.CACHE)
    args = cli.parse_args()
    require(
        re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,64}\.node\.json", args.output.name)
        and args.output.name != "duration.node.json",
        "Choose a new package filename ending in .node.json",
    )
    raw = pack(args.archive, args.name, args.version, args.integrity, args.lock, args.cache)
    with args.output.open("xb") as f:
        f.write(raw)
    print(
        json.dumps(
            {
                "package": args.name,
                "archive": args.output.name,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "tools": [],
            },
            indent=2,
        )
    )
    print("Review the source and list the permitted read-only tools before activation.")


if __name__ == "__main__":
    main()
