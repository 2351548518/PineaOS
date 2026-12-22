"""PC-only offline npm pack, stage and Cordis execution using trusted fixtures."""

import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "native/agent/mcp"
BUNDLE = ROOT / "app/addons/node/node_bundle.zip"
NODE = shutil.which("node")


def module(path):
    spec = importlib.util.spec_from_file_location("pc_" + path.stem, path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def archive(folder, files):
    src = folder / "fixture.tgz"
    with tarfile.open(src, "w:gz") as output:
        for name, text in files.items():
            info = tarfile.TarInfo("package/" + name)
            info.size = len(text.encode())
            output.addfile(info, io.BytesIO(text.encode()))
    return src, "sha512-" + base64.b64encode(hashlib.sha512(src.read_bytes()).digest()).decode()


@unittest.skipUnless(
    BUNDLE.exists() and NODE and (ROOT / "tools/mcp_bundle.py").exists(), "PC package fixtures"
)
class Pack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.pkg = module(ROOT / "tools/mcp_bundle.py")
        self.stage = module(MODULE / "setup.py")
        self.stage.HERE = self.work
        shutil.copyfile(MODULE / "server.mjs", self.work / "server.mjs")
        self.meta = {
            "name": "@example/safe",
            "version": "1.0.0",
            "exports": {".": {"require": "./lib/application.cjs"}},
            "scripts": {"postinstall": "not executed"},
        }
        self.source = """module.exports={name:'test-clock',inject:['tools'],apply(ctx){
          ctx.tools.register({name:'double',description:'Double a number',
            parameters:{count:{type:'integer',required:true}},
            execute:({count})=>String(count*2)})
        }}"""

    def package(self, extras={}, sri=None):
        src, digest = archive(
            self.work,
            {"package.json": json.dumps(self.meta), "lib/application.cjs": self.source, **extras},
        )
        return self.pkg.pack(src, self.meta["name"], self.meta["version"], sri or digest)

    def stage_and_run(self, raw, pkg, tool, args):
        policy = {
            "enabled": True,
            "sessions": ["1"],
            "packages": [
                dict(
                    package=pkg,
                    archive="fixture.node.json",
                    sha256=hashlib.sha256(raw).hexdigest(),
                    tools=[dict(name=tool, description="本机验证", keywords=[tool])],
                )
            ],
        }
        (self.work / "registry.json").write_text(json.dumps(policy), "utf8")
        (self.work / "fixture.node.json").write_bytes(raw)
        bundle = self.work / "release"
        self.stage.stage(bundle, BUNDLE, self.work)
        messages = [
            dict(
                method="initialize",
                id=1,
                params=dict(
                    protocolVersion="2025-11-25",
                    capabilities={},
                    clientInfo=dict(name="test", version="1"),
                ),
            ),
            dict(method="notifications/initialized"),
            dict(method="tools/list", id=2),
            dict(method="tools/call", id=3, params=dict(name=tool, arguments=args)),
        ]
        data = "".join(json.dumps(dict(jsonrpc="2.0", **v)) + "\n" for v in messages)
        p = subprocess.run(
            [
                NODE,
                "--permission",
                "--allow-fs-read=" + str(bundle),
                "--no-addons",
                "--jitless",
                "--no-warnings",
                "node_host.mjs",
            ],
            cwd=bundle,
            input=data.encode(),
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(p.returncode, 0, p.stderr[:320])
        replies = [json.loads(line) for line in p.stdout.splitlines()]
        self.assertIn("result", replies[-1], replies)
        self.assertFalse(replies[2]["result"]["isError"])
        return replies[2]["result"]["content"][0]["text"]

    def test_commonjs_conditional_export(self):
        raw = self.package()
        pkg = json.loads(json.loads(raw)["files"]["package.json"])
        self.assertNotIn("scripts", pkg)
        self.assertEqual(pkg["main"], "lib/application.cjs")
        self.assertEqual(self.stage_and_run(raw, self.meta["name"], "double", {"count": 8}), "16")

    def test_v3_compressed(self):
        raw = self.package({"lib/helper.js": "//" + "a" * 66000})
        self.assertEqual(json.loads(raw)["format"], "pineacam.mcp.v3")
        self.assertEqual(self.stage_and_run(raw, self.meta["name"], "double", {"count": 23}), "46")

    def test_reject_invalid(self):
        with self.assertRaises(ValueError):
            self.package(sri="sha512-untrusted")
        with self.assertRaises(ValueError):
            self.package({"../unsafe.js": ""})
        with self.assertRaises(ValueError):
            self.package({"addon.node": "ignored"})
        bomb = json.dumps(
            dict(format="pineacam.mcp.v3", packed=self.pkg.compress(b"x" * 1048600))
        ).encode()
        with self.assertRaises(ValueError):
            self.stage_and_run(bomb, self.meta["name"], "double", {})

    def test_esm_pinned_dependency(self):
        d = ROOT / "examples/duration"
        src, sri = archive(
            self.work, {f: (d / f).read_text("utf8") for f in ["lib/index.js", "package.json"]}
        )
        raw = self.pkg.pack(src, "pineacam-duration", "1.0.0", sri, d / "package-lock.json")
        self.assertEqual(json.loads(raw)["format"], "pineacam.node.v2")
        self.assertIn(
            "1h 2m 3s",
            self.stage_and_run(raw, "pineacam-duration", "duration", {"milliseconds": 3723000}),
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
