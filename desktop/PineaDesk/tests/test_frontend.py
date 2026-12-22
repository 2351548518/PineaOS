"""Desktop-side source and AArch64 ELF checks. No Maix, device or UI I/O."""

from pathlib import Path
import ast
import json
import re
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "native"))
import compile_frontend as front
import desk_sources


class Sources(unittest.TestCase):
    def test_stable_operator_abi(self):
        payload = front.inputs()
        self.assertEqual(payload["operator51"], (ROOT / "app/screen_operator.py").read_bytes())
        self.assertNotIn("screen_operator", payload)
        for name in ("session", "agent_bridge"):
            self.assertIn(b"from operator51 import", payload[name])
            self.assertNotIn(b"from screen_operator import", payload[name])
        self.assertEqual(desk_sources.app_source("operator51.py"), ROOT / "app/screen_operator.py")

    def test_lookup_locations_and_future_import(self):
        code = front.prepare(
            "example", b'"""intro"""\nfrom __future__ import annotations\nresult=__file__\n'
        )
        ns = {}
        exec(compile(code, "example.py", "exec"), ns)
        self.assertEqual(ns["result"], "/maixapp/apps/pinea_desk/example.py")
        self.assertEqual(ns["__doc__"], "intro")

    def test_build_uses_syntax_not_literal_substitutions(self):
        for line in ("a,b=offsets[i:i+2]", "a, b = offsets[i : i + 2]"):
            source = f'notice = "{line}"\n{line}\nfor x in (1,) if ok else (1,2): pass\n'
            result = front.prepare("sample", source.encode())
            self.assertIn(f'notice = "{line}"', result)
            self.assertIn("tuple(offsets[", result)
            self.assertIn("if ok else [", result)
            compile(result, "sample.py", "exec")

    def test_multiline_slice_with_utf8_offsets(self):
        sample = "左, 右 = span[\n    i:i + 2\n]\n"
        compiled = front.prepare("example", sample.encode())
        self.assertIn("tuple(span[", compiled)
        env = {"i": 1, "span": b"abc"}
        exec(compiled, env)
        self.assertEqual((env["左"], env["右"]), (98, 99))

    def test_scope(self):
        inputs = front.inputs()
        expected = {
            Path(desk_sources.published_name(p.name)).stem for p in (ROOT / "app").glob("*.py")
        }
        self.assertEqual(set(inputs), expected | {"native_blit"})
        for name, data in inputs.items():
            with self.subTest(module=name):
                text = front.prepare(name, data)
                self.assertIn(f"__file__ = '{front.TARGET}/{name}.py'", text)
                compile(text, name + ".py", "exec")

    def test_source_bridge_and_flat_overlay(self):
        expected = (ROOT / "status_bar/system_bar.py").read_bytes()
        self.assertEqual(front.inputs()["system_bar"], expected)
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder).resolve() / "export"
            desk_sources.export_overlay(output)
            self.assertEqual(
                desk_sources.app_source("system_bar.py", output).read_bytes(), expected
            )
            self.assertNotIn(desk_sources.BRIDGE, expected)
            for name, directory in desk_sources.NATIVE.items():
                with self.subTest(name=name):
                    flat = (output / "native" / name).read_bytes()
                    self.assertIn((ROOT / directory / name).read_bytes(), flat)
                    self.assertNotIn(f'"../{directory}/{name}"'.encode(), flat)
            with self.assertRaises(FileExistsError):
                desk_sources.export_overlay(output)
            ambiguous = output / "status_bar/system_bar.py"
            ambiguous.parent.mkdir()
            ambiguous.write_bytes(b"stale")
            with self.assertRaises(ValueError):
                desk_sources.app_source("system_bar.py", output)
            ambiguous.unlink()
            (output / "app/system_bar.py").write_bytes(desk_sources.BRIDGE)
            with self.assertRaises(FileNotFoundError):
                desk_sources.app_source("system_bar.py", output)
        for name in ("", "../session.py", "..", r"..\session.py", "sample:alternate"):
            with self.assertRaises(ValueError):
                desk_sources.app_source(name)

    def test_slice_and_sequence_workarounds(self):
        data = b'''run=bytes(range(8))
i=2
r, g, b, _ = run[i:i + 4]
dance=False
out=[]
for pose in ("wave","joy"):
    for side in ((-1,1) if dance or pose=="joy" else (1,)):out.append(side)
'''
        old, new = {}, {}
        exec(data, old)
        exec(front.prepare("example", data), new)
        for key in ("r", "g", "b", "_", "out"):
            self.assertEqual(old[key], new[key])

    def test_inputs_are_not_runtime_commands(self):
        raw = (ROOT / "native/frontend.c").read_text("utf-8")
        # Only --check may run the hard-coded synthetic renderer self-test.
        # A variable, argv, macro or formatted input as the argument must fail.
        diagnostic = raw.split("static int check(void) {", 1)[1].split(
            "static int desktop(void)", 1
        )[0]
        self.assertEqual(raw.count("PyRun_"), 1)
        match = re.search(r'\bPyRun_SimpleString\(\s*((?:"(?:[^"\\\n]|\\.)*"\s*)+)\)', diagnostic)
        self.assertIsNotNone(match)
        program = ast.literal_eval("(" + match.group(1) + ")")
        compile(program, "frontend21 renderer self-test", "exec")
        self.assertIn("import buddy_ui", program)
        self.assertIn("u.detail(", program)
        # Accept C layout differences while keeping string contents significant.
        tokens = re.findall(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|[^\s"/]+|/', raw, re.S)
        code = "".join(t for t in tokens if not t.startswith(("//", "/*")))
        self.assertEqual(code.count("check()"), 1)
        self.assertIn('checking=argc==2&&strcmp(argv[1],"--check")==0', code)
        self.assertIn("checking?check():desktop()", code)
        self.assertIn("c.parse_argv=0", code)
        self.assertNotIn("execv(", code)
        self.assertIn("PyConfig_InitIsolatedConfig", code)
        self.assertIn("PyImport_ExtendInittab", code)
        self.assertIn("install_signal_handlers=1", code)
        self.assertIn("write_bytecode=0", code)
        self.assertIn('strcmp(argv[1],ENTRY)', code)

    @unittest.skipUnless(front.PRODUCT.is_file(), "Build native/frontend21 first")
    def test_release(self):
        data = front.PRODUCT.read_bytes()
        meta = json.loads(front.PRODUCT.with_suffix(".json").read_text("utf8"))
        self.assertEqual(front.sha(data), meta["elf"])
        self.assertEqual(
            meta["modules"], {k + ".py": front.sha(v) for k, v in front.inputs().items()}
        )
        self.assertEqual(data[:6], b"\x7fELF\x02\x01")
        self.assertEqual(data[18:20], b"\xb7\x00")
        self.assertIn(b"/lib/ld-linux-aarch64.so.1\0", data)
        self.assertIn(b"libpython3.13.so.1.0\0", data)
        self.assertIn(b"/usr/local/bin/python3.13\0", data)
        self.assertIn(b"/maixapp/apps/pinea_desk/main.py\0", data)
        for major, minor in re.findall(rb"GLIBC_(\d+)\.(\d+)", data):
            self.assertLessEqual((int(major), int(minor)), (2, 35))
        start = struct.unpack_from("<Q", data, 32)[0]
        size, count = struct.unpack_from("<HH", data, 54)
        rows = [struct.unpack_from("<II", data, start + i * size) for i in range(count)]
        self.assertTrue(any(kind == 0x6474E551 and not flags & 1 for kind, flags in rows))
        self.assertFalse(any(kind == 1 and flags & 3 == 3 for kind, flags in rows))


if __name__ == "__main__":
    unittest.main()
