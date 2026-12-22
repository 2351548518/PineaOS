"""Local synthetic plugins only. The ARM tests always use the installed chroot."""

import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
from test_node_plugins import ARM, NODE, installed, n, invoke, pack, Panel
from pet import Pet
import time
from node_ui import source

try:
    import node_npm, node_pack
except ImportError:
    node_npm = None


def encoded(trees):
    return base64.b64encode(zlib.compress(n.encode(trees).encode())).decode()


class Packages(unittest.TestCase):
    def test_example(self):
        spec = n.example("duration")
        self.assertEqual(spec["format"], n.WITH_NPM)
        self.assertEqual(set(n.modules(spec)), {"node_modules/pretty-ms", "node_modules/parse-ms"})
        display = source(spec)
        self.assertIn("node_modules/pretty-ms/index.js", display)
        self.assertIn("node_modules/parse-ms/license", display)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            with patch.object(n.background, "UI", path):
                lib = n.Store(4)
                key = lib.update("install", spec=spec)
                self.assertFalse(lib.entry(key)["on"])
                self.assertRaises(ValueError, lib.execute, key, dict(kind="list"))
                lib.update("toggle", key)
                self.assertEqual(lib.entry(key)["spec"], spec)

    def test_malformed(self):
        s = n.example("duration")
        trees = n.modules(s)
        pkg = trees["node_modules/pretty-ms"]
        for name in (
            "node_modules/../package",
            "node_modules/@deepseek-ai/cordis",
            "node_modules/x/node_modules/nope",
            "node_modules/foo",
            "node_modules/X:",
            "/node_modules/pretty-ms",
        ):
            with self.subTest(path=name):
                self.assertRaises(ValueError, n.decode, n.encode(dict(s, npm=encoded({name: pkg}))))
        for name in (
            "./file.js",
            "..\\outer.js",
            "index.node",
            "/a.js",
            "lib/../a.js",
            "node_modules/pkg/index.js",
        ):
            bad = {**pkg, name: "module.exports=1"}
            self.assertRaises(
                ValueError,
                n.decode,
                n.encode(dict(s, npm=encoded({"node_modules/pretty-ms": bad}))),
            )
        for payload in ("!", encoded(trees)[:-4], encoded({"x": "." * (n.NPM_SIZE + 1)})):
            self.assertRaises(ValueError, n.decode, n.encode(dict(s, npm=payload)))

    def test_scripts_are_not_imported(self):
        s = n.example("duration")
        trees = n.modules(s)
        entry = trees["node_modules/pretty-ms"]
        raw = json.loads(entry["package.json"])
        self.assertNotIn("scripts", raw)
        raw["scripts"] = {"postinstall": "not-executed"}
        entry["package.json"] = n.encode(raw)
        self.assertRaises(ValueError, n.decode, n.encode(dict(s, npm=encoded(trees))))

    def test_selected_file_guard_and_recheck(self):
        req = n.selected([("sample.txt", "data")])
        with self.assertRaisesRegex(ValueError, "内置"):
            n.run(n.example("quick"), req)
        self.assertRaises(ValueError, n.selected, [("huge.txt", "x" * 48001)])
        self.assertRaises(ValueError, n.selected, [("1.md", "aa")] * 5)
        self.assertRaises(ValueError, n.checked_digests, req, dict(effects=[]))

    @unittest.skipUnless(node_npm, "PC-only packer")
    def test_offline_integrity(self):
        with tempfile.TemporaryDirectory() as tmp, patch("urllib.request.urlopen") as url:
            entry = dict(version="1.2.3", integrity="sha512-" + "A" * 86 + "==")
            self.assertRaises(FileNotFoundError, node_npm.load_archive, "dummy", entry, tmp, False)
            (Path(tmp) / "dummy-1.2.3.tgz").write_bytes(b"not an npm archive")
            self.assertRaises(ValueError, node_npm.load_archive, "dummy", entry, tmp, True)
            url.assert_not_called()

    @unittest.skipUnless(node_npm, "PC-only packer")
    def test_nested_versions(self):
        package = lambda deps: {"dependencies": deps}
        records = {
            "": package({"alpha": "1", "beta": "2"}),
            "node_modules/alpha": {"version": "1"},
            "node_modules/beta": {"version": "2"},
            "node_modules/beta/node_modules/alpha": {"version": "3"},
        }

        def load(name, entry, cache, fetch):
            deps = {"alpha": "3"} if name == "beta" else {}
            return {
                "package.json": n.encode(
                    dict(name=name, version=entry["version"], dependencies=deps)
                )
            }

        with patch.object(node_npm, "load_archive", side_effect=load):
            result = node_npm.resolve(dict(lockfileVersion=3, packages=records), None)
        self.assertEqual(set(result), set(records) - {""})
        self.assertEqual(n.modules(dict(format=n.WITH_NPM, npm=encoded(result))), result)


@unittest.skipUnless(installed or (not ARM and NODE), "Requires board guard or local Node")
class Cordis(unittest.TestCase):
    def test_actual_modules(self):
        s = n.example("duration")
        r = invoke(s, dict(kind="tool", id="duration", text="3723000"))
        self.assertIn("1h 2m 3s", r["result"])
        self.assertEqual(r["rendered"][0]["text"], r["result"])

    def test_input_and_output_contract(self):
        invalid = pack("""import {defineTool} from '@deepseek-ai/dsh-tools'
export const inject=['tools']
export function apply(ctx) {
  ctx.tools.register(defineTool({name:'wrong',parameters:{},
    output:{schema:{type:'string'},render:()=>[]},execute:()=>23}))
}""")
        for fixture, action, reason in (
            (n.example("duration"), dict(kind="tool", id="duration", text="1.5"), "bad-input"),
            (invalid, dict(kind="tool", id="wrong"), "invalid-output"),
        ):
            if ARM:
                self.assertRaises(ValueError, invoke, fixture, action)
            else:
                self.assertEqual(invoke(fixture, action)["error"], reason)

    def test_cordis_lifecycle(self):
        s = pack("""import {Context,Service} from '@deepseek-ai/cordis'
import {ToolsService} from '@deepseek-ai/dsh-tools'
export const inject=['tools']
export async function apply(ctx,config) {
  if (!Context.is(ctx) || !(ctx.tools instanceof ToolsService))throw Error("need real runtime")
  const log=[]
  const waiting=ctx.inject(['counter'],child=>{log.push('counter:'+child.counter())})
  const server=ctx.plugin({name:'counter',apply(child){child.provide('counter',()=>config.base)}})
  await server.await()
  await waiting.await()
  ctx.on('session/event',async (session,event)=>{await Promise.resolve();log.push(event.type)})
  ctx.on('session/disposed',()=>log.push('end'))
  ctx.effect(()=>()=>{log.push('dispose')})
  ctx.tools.register({name:'trace',execute:()=>log})
}""")
        r = invoke(s, dict(kind="tool", id="trace", config={"base": 7}, events=[{"type": "start"}]))
        self.assertEqual(r["result"], ["counter:7", "start", "end", "dispose"])

    def test_files_callback_and_workspace_output(self):
        files = {"a.txt": "松果", "b.txt": "test", "unused.txt": "not selected"}
        reads = []

        def call(route, **args):
            if route == "home":
                return {"session": {"id": "8"}}
            if route != "files":
                raise AssertionError(route)
            if args["op"] == "list":
                return dict(files=[dict(name=k, size=len(v.encode())) for k, v in files.items()])
            name = args["name"]
            if args["op"] == "read":
                reads.append(name)
                return dict(text=files[name], size=len(files[name].encode()))
            if args["op"] == "create":
                self.assertNotIn(name, files)
                files[name] = args["text"]
                return {}
            raise AssertionError(args)

        with tempfile.TemporaryDirectory(dir=ROOT if ARM else None) as temp:
            with (
                patch.object(n.background, "UI", Path(temp)),
                patch.object(n, "run", invoke if not ARM else n.run),
            ):
                p = Panel(call)
                p.pet = Pet(Path(temp) / "pet.json")

                def act(key, expected):
                    p.handle(key)
                    if p.sync:
                        p.sync.join(9)
                        self.assertFalse(p.sync.is_alive())
                        p.studio_poll(time.monotonic())
                        self.assertTrue(p.lab_outcome[0], p.lab_outcome[1])
                    self.assertEqual(p.page, expected)
                    self.assertEqual(p.render().size, (640, 480))

                act("node:home", "Node.js 插件")
                act(("node", "open", "files"), "Node 管理")
                act("node:start", "插件操作")
                act(("node", "choose", 0), "选择摘要文件")
                act(("node", "pick", 0), "选择摘要文件")
                act(("node", "pick", 1), "选择摘要文件")
                act("node:verify", "详情")
                act("back", "选择摘要文件")
                act("node:verify", "详情")
                self.assertFalse(reads)
                act("node:digest", "详情")
                self.assertEqual(reads, ["a.txt", "b.txt"])
                self.assertNotIn("req", p.item)
                act("node:options", "处理结果")
                act("node:save", "处理结果")
                self.assertEqual(len(files), 4)
                output = list(files.values())[-1]
                self.assertIn(
                    "6a43a18448314d5232e855ece32ae3f5fd076418ed2885681eeeda05ff6576d1", output
                )
                self.assertIn(
                    "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08", output
                )
                self.assertNotIn("unused.txt", output)

    def test_denied_service(self):
        s = pack(
            """export const inject=['privateService'];export function apply(ctx){throw Error('unexpected')}"""
        )
        if ARM:
            self.assertRaises(ValueError, invoke, s, dict(kind="list"))
        else:
            self.assertEqual(invoke(s, dict(kind="list"))["error"], "missing-service")


if __name__ == "__main__":
    unittest.main()
