"""Release invariants checked without importing the binary or contacting a board."""

import ast
import hashlib
import re
import subprocess
import sys
from pathlib import Path

from tools import layout

ROOT = Path(__file__).resolve().parents[1]
OLD = set(
    (
        "panel chat_ui tools_center terminal_ui studio agents_ui community_ui "
        "plugins node_ui pet pet_lab pet_icons"
    ).split()
)


def test_production_tree_has_no_python_view():
    files = layout.inventory()
    manifest = set(re.findall(r"^  - (.+)$", files["app.yaml"].read_text("utf8"), re.M))
    assert "go-ui53" in manifest
    for source in ("app/main.py", "app/app.yaml", "tools/install.py", "tools/deploy.py"):
        text = (ROOT / source).read_text("utf8")
        for name in OLD:
            assert not re.search(r'(?<![a-zA-Z_])' + name + r'\.py\b', text)
    assert not OLD & {p.stem for p in files.values()}
    entry = ast.parse(files["main.py"].read_text("utf8"))
    assert not any(
        isinstance(x, (ast.FunctionDef, ast.ImportFrom, ast.Import, ast.ClassDef))
        for x in ast.walk(entry)
    )
    rust = "\n".join(p.read_text("utf8") for p in (ROOT / "native/ui").rglob("*.rs"))
    for forbidden in (
        "GO_ENTER53",
        "GO_DRAFT53",
        "client.py",
        "完整聊天",
        "Key::Legacy",
        "Effect::Legacy",
        ".exec()",
    ):
        assert forbidden not in rust


def test_fresh_imports_cannot_resolve_archived_ui():
    code = """
import sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from tools.layout import activate
activate()
import bridge54, workspace54, addons54, companion54, lab54, productivity54, agent_tools54, extension_tools54
import importlib.util
for name in ('panel','chat_ui','pet_lab','terminal_ui'):
    spec=importlib.util.find_spec(name)
    assert not spec or not str(spec.origin).startswith(str(Path.cwd()))
assert not set(('PIL','maix','panel','chat_ui')) & sys.modules.keys()
assert len(lab54.catalog('pet.lab','')['rows'])==22
"""
    subprocess.run([sys.executable, "-IB", "-c", code], cwd=ROOT, check=True, timeout=15)


def test_bridge_rejects_stale_session_and_unconfirmed_photo():
    import bridge54

    calls = []

    def api(route, **kwargs):
        calls.append(route)
        return {"session": {"id": "1"}}

    for sid, op in (("2", "ws.new"), ("1", "send.deep")):
        try:
            bridge54.handle(dict(sid=sid, op=op, arg="", text="", confirmed=False, photo=""), api)
        except ValueError:
            pass
        else:
            raise AssertionError("unconfirmed or stale action")
    assert calls == ["timeline", "timeline"]


def test_matching_desktop_checks_both_pins():
    session = ROOT.parents[1] / "desktop/PineaDesk/app/session.py"
    if not session.is_file():
        return
    code = session.read_text("utf8")
    functions = {
        node.name: node for node in ast.parse(code).body if isinstance(node, ast.FunctionDef)
    }
    for name, check in (
        ("verified", 'if app_id == "minicpm_go": return go_native53(APPS / app_id)'),
        ("warmable", 'if name == "minicpm_go": return False'),
    ):
        expected = ast.dump(ast.parse(check).body[0])
        assert any(ast.dump(stmt) == expected for stmt in functions[name].body)
    pins = layout.frontend_pins(code)
    for f, keys in layout.FRONTEND_PINS.items():
        if (ROOT / f).is_file():
            h = hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
            assert any(pins.get(key) == h for key in keys)
