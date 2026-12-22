"""Known MIT fixtures only on development PCs. ARM execution always uses isolation."""

from pathlib import Path
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
if os.name == "nt":
    os.environ.setdefault("GO_FONT", r"C:\Windows\Fonts\msyh.ttc")
import background
import node_plugins as n
from node_ui import presentation, usage_events
from panel import Panel

ARM = sys.platform == "linux" and platform.machine() == "aarch64"
NODE = shutil.which("node")
installed = (
    ARM and os.getuid() == 0 and (n.BIN / "node").is_file() and (n.BIN / "node-guard").is_file()
)

TOOL = """import {defineTool} from '@deepseek-ai/dsh-tools'
export function apply(ctx) {
    let calls=0
    ctx.on('session/event',()=>calls++)
    ctx.tools.register(defineTool({name:'summation',parameters:{},execute:({a,b})=>({total:a+b,calls}),
      output:{render:(_,v)=>[{type:"text",text:"Total "+v.total}]}}))
}
"""


def pack(code=TOOL):
    files = {
        "package.json": '{"name":"test-plugin","type":"module","main":"index.js"}',
        "index.js": code,
    }
    return n.decode(n.encode(dict(format=n.FORM, files=files)))


def invoke(spec, request):
    if ARM:
        return n.run(spec, request)
    with tempfile.TemporaryDirectory() as tmp:
        n.stage(Path(tmp), spec, request)
        proc = subprocess.run(
            [NODE, "node_host.mjs"], cwd=tmp, check=True, capture_output=True, timeout=7
        )
        return n.parse(proc.stdout.decode())


class Packages(unittest.TestCase):
    def test_package_permissions(self):
        spec = pack()
        with tempfile.TemporaryDirectory() as temp, patch.object(background, "UI", Path(temp)):
            store = n.Store("3")
            key = store.update("install", spec=spec)
            self.assertFalse(store.entry(key)["on"])
            self.assertRaises(ValueError, store.execute, key, {"kind": "list"})
            self.assertRaises(ValueError, n.Store("2").entry, key)
            store.update("toggle", key)
            self.assertTrue(store.entry(key)["on"])
            store.update("delete", key)
            self.assertRaises(ValueError, store.entry, key)

    def test_reject_paths_and_large_input(self):
        for bad in (
            "../file.js",
            "js/../../test.js",
            "a/../proc.js",
            "node_modules/plugin.js",
            "native.node",
            "a\\test.js",
            "a/.hidden.js",
        ):
            spec = pack()
            spec["files"][bad] = "x"
            self.assertRaises(ValueError, n.decode, n.encode(spec))
        self.assertRaises(ValueError, pack, "x" * 49000)

    def test_examples(self):
        for name in n.TITLES:
            fs = n.example(name)["files"]
            if name != "duration":
                self.assertTrue(fs["LICENSE"].startswith("MIT License"))
            self.assertIn("lib/index.js", fs)


@unittest.skipUnless(installed or (not ARM and NODE), "Requires board's guarded host or local Node")
class Engine(unittest.TestCase):
    def test_registered_tool_and_hook(self):
        spec = pack()
        out = invoke(
            spec,
            dict(kind="tool", id="summation", text='{"a":8,"b":13}', events=[{"type": "event"}]),
        )
        self.assertEqual(out["result"], dict(total=21, calls=1))
        self.assertEqual(out["rendered"][0]["text"], "Total 21")

    def test_toolbox_panel_and_actions(self):
        s = n.example("toolbox")
        out = invoke(s, dict(kind="composer.tools", id="count", text="华夏🍇"))
        self.assertIn("3 个字", out["effects"][0]["text"])
        req = dict(kind="panels", id="picker")
        body, options = presentation(invoke(s, req), req)
        self.assertIn("代码评审", body)
        self.assertEqual(len(options), 2)
        self.assertIn("评审", invoke(s, options[1][1])["effects"][0]["text"])
        out = invoke(s, dict(kind="session.actions", id="mark"))
        self.assertEqual(out["view"]["children"][0]["value"], "1")

    def test_usage_and_panel_views(self):
        events = usage_events(
            [dict(kind="usage", text="MiniCPM5-2B · 132 tokens", ts=int(time.time()))]
        )
        out = invoke(n.example("usage"), dict(kind="composer.strip", id="today", events=events))
        self.assertIn("132", out["data"]["text"])
        for k, p in (("styles", "focus"), ("album", "album"), ("workbench", "workbench")):
            req = dict(kind="panels", id=p)
            self.assertTrue(presentation(invoke(n.example(k), req), req)[0])

    def test_quick_effects(self):
        s = n.example("quick")
        out = invoke(s, dict(kind="composer.actions", id="summarize"))
        self.assertEqual(out["effects"][0]["type"], "insert")
        out = invoke(s, dict(kind="message.actions", id="save-note", text="笔记样本"))
        self.assertIn("笔记样本", out["notes"][0])
        out = invoke(
            s,
            dict(
                kind="message.actions",
                id="copy-md",
                text="正文\n" + chr(96) * 3 + "dsh-ui\n{}\n" + chr(96) * 3,
            ),
        )
        self.assertEqual(out["effects"][0]["text"], "正文")

    def test_page_to_markdown(self):
        from pet import Pet

        files = {}

        def call(route, **args):
            if route == "home":
                return {"session": {"id": "7"}}
            if route == "files" and args["op"] == "create":
                files[args["name"]] = args["text"]
                return {}
            raise AssertionError(route)

        with tempfile.TemporaryDirectory(dir=ROOT if ARM else None) as folder:
            with (
                patch.object(background, "UI", Path(folder)),
                patch.object(n, "run", invoke if not ARM else n.run),
            ):
                p = Panel(call)
                p.pet = Pet(Path(folder) / "pet.json")

                def show(page):
                    self.assertEqual(p.page, page)
                    self.assertEqual(p.render().size, (640, 480))

                def flush():
                    p.sync.join(9)
                    self.assertFalse(p.sync.is_alive())
                    p.studio_poll(time.monotonic())
                    self.assertTrue(p.lab_outcome[0], p.lab_outcome[1])

                p.handle("plugin:home")
                show("代码插件")
                p.tap(241, 34)
                show("Node.js 插件")
                p.handle(("node", "open", "quick"))
                show("Node 管理")
                p.handle("node:start")
                flush()
                show("插件操作")
                idx = next(i for i, m in enumerate(p.item["menu"]) if m["id"] == "save-note")
                p.handle(("node", "choose", idx))
                p.input_text = "导出板端笔记"
                p.handle("send")
                show("详情")
                p.handle("node:run")
                flush()
                show("详情")
                self.assertFalse(files)
                p.handle("node:options")
                show("处理结果")
                p.handle("node:save")
                self.assertEqual(len(files), 1)
                name, body = next(iter(files.items()))
                self.assertTrue(name.endswith(".md"))
                self.assertIn("导出板端笔记", body)
                p.handle("back")
                show("详情")
                p.handle("back")
                show("Node 管理")

    @unittest.skipUnless(installed, "ARM isolation")
    def test_guard(self):
        spec = pack("""import fs from 'node:fs'
import cp from 'node:child_process'
export function apply(ctx) {
 ctx.tools.register({name:'probe',execute:()=>{
   function blocked(fn){try{fn();return false}catch{return true}}
   return [process.getuid(),blocked(()=>fs.readFileSync('/etc/passwd')),blocked(()=>cp.execFileSync('/node',['-v'])),
      blocked(()=>fs.writeFileSync('/invalid','x')),process.env.HOME,fs.existsSync('/proc'),fs.existsSync('/dev')]
 }})
}""")
        self.assertEqual(
            invoke(spec, dict(kind="tool", id="probe"))["result"],
            [65534, True, True, True, "/data", False, False],
        )


if __name__ == "__main__":
    unittest.main()
