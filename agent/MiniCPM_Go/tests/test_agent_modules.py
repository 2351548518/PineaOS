"""Public-checkout regression tests. No private assets, device or network."""

import ast
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
LAYOUT = runpy.run_path(str(ROOT / "tools/layout.py"))
DEPLOY = ast.parse((ROOT / "tools/deploy.py").read_bytes())
RELEASE = next(f for f in DEPLOY.body if getattr(f, "name", None) == "release_inputs")
PATHS = {
    s.value for s in ast.walk(RELEASE) if isinstance(s, ast.Constant) and isinstance(s.value, str)
}


class AgentModules(unittest.TestCase):
    def test_paired_outcomes(self):
        runpy.run_path(str(ROOT / "tests/paired_outcomes.py"))["self_test"]()

    def test_frontend_pins_ignore_whitespace_but_require_literal_assignments(self):
        read = LAYOUT["frontend_pins"]
        digest = "a" * 64
        for sep in ("=", " = "):
            statement = f'GO53_ENTRY{sep}"{digest}"'
            self.assertEqual(read(statement), {"GO53_ENTRY": digest})
            self.assertEqual(read("# " + statement), {})
            self.assertEqual(read("def inner():\n    " + statement), {})
            with self.assertRaises(ValueError):
                read(statement + "\n" + statement)
        for value in ('"short"', 'get_pin()', '"a" * 64', 'None'):
            with self.assertRaises(ValueError):
                read("GO53_ENTRY = " + value)

    def test_matching_desktop_exports_all_frontend_pins(self):
        path = ROOT.parents[1] / "desktop/PineaDesk/app/session.py"
        if not path.is_file():
            self.skipTest("standalone agent checkout")
        pins = LAYOUT["frontend_pins"](path.read_bytes())
        for group in LAYOUT["FRONTEND_PINS"].values():
            self.assertTrue(set(group) <= pins.keys())

    def test_release_covers_agent_headers_and_local_includes(self):
        actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "native/agent").rglob("*.hpp")}
        staged = {s for s in PATHS if s.startswith("native/agent/") and s.endswith(".hpp")}
        self.assertSetEqual(actual, staged)
        seen = set()
        pending = [
            ROOT / f
            for f in ("native/main.cpp", "native/agent/main.cpp", "native/agent/sandbox/runner.cpp")
        ]
        while pending:
            file = pending.pop()
            if file in seen:
                continue
            seen.add(file)
            self.assertIn(file.relative_to(ROOT).as_posix(), PATHS)
            includes = re.findall(
                r'^\s*#include\s+"([^"]+)"', file.read_text(encoding="utf8"), re.M
            )
            pending.extend((file.parent / name).resolve(strict=True) for name in includes)

    def test_rust_test_goals_match_the_public_fixtures(self):
        cases = runpy.run_path(str(ROOT / "tests/qa_goals.py"))["CASES"]
        goals = ROOT / "native/ui/tests/goals.txt"
        self.assertEqual(
            goals.read_text(encoding="utf8").splitlines(), [case["goal"] for case in cases]
        )

    def test_remote_model_registry_matches_python_clients(self):
        catalog = runpy.run_path(str(ROOT / "app/runtime/pinea_models.py"))["REMOTE"]
        source = (ROOT / "native/agent/models/registry.hpp").read_text(encoding="utf8")
        actual = dict(re.findall(r'inline constexpr char (\w+)\[\] = "([^"]+)";', source))
        self.assertEqual(actual, catalog)

    def test_generated_clients_and_service_are_staged(self):
        for source in ("models/pinea_models.py", "hardware/clients/pinea_device.py"):
            name = Path(source).name
            self.assertIn("app/" + name, PATHS)
            path = LAYOUT["source_path"](ROOT, "app/" + name)
            self.assertEqual(path, ROOT / "app/runtime" / name)
            self.assertEqual(path.read_bytes(), (ROOT.parents[1] / source).read_bytes())
            for manifest in ("app/app.yaml", "tools/install.py", "tools/remove.py"):
                self.assertIn(name, (ROOT / manifest).read_text(encoding="utf8"))
        self.assertIn("tools/check_clients.py", PATHS)
        self.assertIn("system/services/minicpm-go.service", PATHS)
        self.assertTrue((ROOT.parents[1] / "system/services/minicpm-go.service").is_file())

    def test_grouped_and_flat_python_imports(self):
        # Use a fresh interpreter so a previous test cannot hide a missing module.
        modules = LAYOUT["inventory"](ROOT, python_only=True)
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp)
            for name, src in modules.items():
                shutil.copyfile(src, stage / name)
            subprocess.run(
                [sys.executable, "-IB", str(ROOT / "tools/check_clients.py"), str(stage)],
                cwd=stage,
                check=True,
                timeout=20,
            )
            probe = (
                "import sys,runpy; from pathlib import Path; "
                "root=Path(sys.argv[1]); runpy.run_path(str(root/'tools/layout.py'))['activate'](root); "
                "import ambient_sensor,ambient_reply,ambient_voice,pet_vision,pet_world,pet_local,pet_peek,live,bridge54; "
                "import attachments57,workspace54,agent_store,protocol,headless54; "
                "import pinea_device,pinea_models; "
                "assert Path(pinea_device.__file__).parent == root/'app/runtime'; "
                "assert Path(pinea_models.__file__).parent == root/'app/runtime'"
            )
            subprocess.run(
                [sys.executable, "-IB", "-c", probe, str(ROOT)], cwd=stage, check=True, timeout=20
            )


if __name__ == "__main__":
    unittest.main()
