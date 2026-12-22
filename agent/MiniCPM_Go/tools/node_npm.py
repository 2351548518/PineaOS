"""Script-free npm lockfile loader. Never runs npm or any extracted JavaScript."""

import base64
import hashlib
import io
import json
from pathlib import Path
import re
import tarfile
import urllib.request
import zlib

CACHE = Path(__file__).resolve().parents[1] / "build" / "npm"
LOCK = Path("runtime/locks/dsh-0.3.0-rc.2/package-lock.json")
CORE = (
    "cordis",
    "cosmokit",
    "dsh-tools",
    "dsh-error",
    "dsh-scope",
    "dsh-util-values",
    "dsh-llm",
    "dsh-typert-protocol",
    "dsh-util-crypto",
    "dsh-timeout",
    "dsh-brand",
    "schemastery",
)
HOST = ["@deepseek-ai/" + p for p in CORE] + ["@standard-schema/spec"]
MODULE = r"(?:@[a-z0-9][a-z0-9._-]*/)?[a-z0-9][a-z0-9._-]*"
BUDGET = 8 * 1024 * 1024


def load_archive(name, entry, cache, fetch):
    version = entry["version"]
    if not (re.fullmatch(MODULE, name) and re.fullmatch(r"\d+\.\d+\.\d+[\w.+-]*", version)):
        raise ValueError("Expected a pinned npm package")
    filename = f"{name.split('/')[-1]}-{version}.tgz"
    sri = entry["integrity"]
    if not re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", sri):
        raise ValueError("Only SHA-512 npm locks are accepted")
    cache = Path(cache)
    target = cache / (name.replace("/", "+") + "-" + version + ".tgz")
    legacy = cache / filename
    if not target.exists() and legacy.exists():
        target = legacy
    if target.is_file():
        if target.stat().st_size > BUDGET:
            raise ValueError("Archive too large")
        raw = target.read_bytes()
    elif fetch:
        # Compute the registry URL rather than visiting a URL from an unknown package.
        url = f"https://registry.npmjs.org/{name}/-/{filename}"
        with urllib.request.urlopen(url, timeout=30) as remote:
            raw = remote.read(BUDGET + 1)
    else:
        raise FileNotFoundError(f"{target} not cached; --fetch downloads from registry.npmjs.org")
    if (
        len(raw) > BUDGET
        or "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode() != sri
    ):
        raise ValueError(f"npm archive integrity check failed for {name}")
    if not target.exists():
        cache.mkdir(exist_ok=True, parents=True)
        with target.open("xb") as f:
            f.write(raw)
    stream = zlib.decompressobj(31)
    content = stream.decompress(raw, BUDGET + 1)
    if not stream.eof or stream.unused_data or len(content) > BUDGET:
        raise ValueError("Invalid or oversized npm tarball")
    files = {}
    with tarfile.open(fileobj=io.BytesIO(content), mode="r:") as t:
        for member in t:
            if member.isdir():
                continue
            path = member.name.removeprefix("package/")
            if (
                not member.isfile()
                or path == member.name
                or "\\" in path
                or any(x in ("", ".", "..", "node_modules") for x in path.split("/"))
            ):
                raise ValueError("Unsupported archive member or link")
            if path.endswith((".node", ".dll", ".wasm", ".so")) or path == "binding.gyp":
                raise ValueError("Native npm artifacts are not supported")
            if path.lower() in (
                "license",
                "license.md",
                "license.txt",
                "licence",
                "notice",
                "notice.md",
            ) or path.endswith((".js", ".mjs", ".cjs", ".json")):
                if path in files:
                    raise ValueError("Duplicate file")
                files[path] = t.extractfile(member).read().decode("utf-8-sig")
    manifest = json.loads(files["package.json"])
    if manifest.get("name") != name or manifest.get("version") != version:
        raise ValueError("Tarball and lock disagree")
    for key in ("scripts", "bin", "devDependencies", "publishConfig", "workspaces"):
        manifest.pop(key, None)
    files["package.json"] = json.dumps(manifest, separators=(",", ":"))
    return files


def core(repo, fetch):
    """Runtime entry points from the dsh-Go lock. No remote-agent RPC code."""
    packages = json.loads((repo / LOCK).read_text("utf8"))["packages"]
    for name in HOST:
        target = "node_modules/" + name
        entry = packages[target]
        if entry["license"] != "MIT":
            raise ValueError("Check license for " + name)
        src = load_archive(name, entry, CACHE, fetch)
        if "LICENSE" not in src:
            raise ValueError("No license for " + name)
        for path, content in src.items():
            if path in (
                "LICENSE",
                "package.json",
                "lib/index.js",
                "lib/index.cjs",
                "lib/index.mjs",
                "lib/pipeline.js",
                "dist/index.js",
                "dist/index.cjs",
            ) or path.startswith("lib/shared-"):
                if name == "@deepseek-ai/dsh-tools" and path == "package.json":
                    # Keep 0.7 untyped tools usable without touching the upstream SDK.
                    pkg = json.loads(content)
                    pkg["exports"]["."]["default"] = "./pineacam.mjs"
                    content = json.dumps(pkg)
                    yield (
                        target + "/pineacam.mjs",
                        (
                            'export * from "./lib/index.js";\n'
                            'import {defineTool as typed} from "./lib/index.js";\n'
                            'export const defineTool = spec => spec.output?.schema ? typed(spec) : spec;\n'
                        ),
                    )
                yield target + "/" + path, content


def resolve(lock, cache, fetch=False):
    """Walk only production dependencies, including package-local duplicate versions."""
    if lock.get("lockfileVersion") not in (2, 3):
        raise ValueError("package-lock.json v2 or v3 required")
    records = lock["packages"]
    result = {}

    def visit(parent, package):
        for dep in package.get("dependencies", {}):
            if dep in HOST or dep == "@dsh-go/plugin-kit":
                continue
            if not re.fullmatch(MODULE, dep):
                raise ValueError("Invalid package name")
            prefix = parent
            while True:
                key = (prefix + "/" if prefix else "") + "node_modules/" + dep
                if key in records:
                    break
                if not prefix:
                    raise ValueError("Missing locked dependency " + dep)
                prefix = prefix.rsplit("/node_modules/", 1)[0] if "/node_modules/" in prefix else ""
            if key in result:
                continue
            rec = records[key]
            if rec.get("link") or rec.get("inBundle"):
                raise ValueError("Need a published pure JS package")
            if len(result) >= 24:
                raise ValueError("Too many npm packages")
            files = load_archive(dep, rec, cache, fetch)
            result[key] = files
            if sum(len(f.encode()) for d in result.values() for f in d.values()) > 512 * 1024:
                raise ValueError("npm payload exceeds 512 KiB")
            visit(key, json.loads(files["package.json"]))

    visit("", records[""])
    return result
