"""Local UI fixtures. Runs the shipped MIT toolbox and quick examples only."""

from pathlib import Path
import time
import tempfile
import sys
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_node_plugins import n, ARM, invoke, background, Panel
from pet import Pet


def demo():
    with tempfile.TemporaryDirectory(dir=ROOT if ARM else None) as folder:
        with (
            patch.object(background, "UI", Path(folder)),
            patch.object(n, "run", invoke if not ARM else n.run),
        ):

            def call(route, **k):
                if route == "home":
                    return {"session": {"id": "3"}}
                if route == "files":
                    samples = {"demo.md": "松果", "board.txt": "test", "log.txt": "example"}
                    if k["op"] == "list":
                        return dict(
                            files=[
                                dict(name=name, size=len(body.encode()))
                                for name, body in samples.items()
                            ]
                        )
                    if k["op"] == "read":
                        body = samples[k["name"]]
                        return dict(text=body, size=len(body.encode()))
                raise AssertionError(route)

            p = Panel(call)
            p.pet = Pet(Path(folder) / "pet.json")

            def snap(name):
                if p.sync:
                    p.sync.join(9)
                    p.studio_poll(time.monotonic())
                p.render().save(ROOT / "docs" / ("node-" + name + ".png"))

            p.handle("plugin:home")
            snap("entry")
            p.handle("node:home")
            snap("catalog")
            p.handle(("node", "open", "duration"))
            snap("duration-entry")
            p.handle("node:start")
            p.sync.join(9)
            p.studio_poll(time.monotonic())
            p.handle(("node", "choose", 0))
            p.input_text = "3723000"
            p.handle("send")
            p.handle("node:run")
            snap("duration")
            assert "1h 2m 3s" in p.item["body"]
            p.handle(("node", "open", "toolbox"))
            p.handle("node:start")
            snap("tools")
            idx = next(i for i, m in enumerate(p.item["menu"]) if m["id"] == "picker")
            p.handle(("node", "choose", idx))
            p.handle("node:run")
            snap("picker")
            p.handle("node:options")
            snap("options")
            p.handle(("node", "review", p.item["choices"][1][1]))
            p.handle("node:run")
            snap("review")
            p.handle(("node", "open", "quick"))
            p.handle("node:start")
            p.sync.join(9)
            p.studio_poll(time.monotonic())
            idx = next(i for i, m in enumerate(p.item["menu"]) if m["id"] == "save-note")
            p.handle(("node", "choose", idx))
            p.input_text = "松果 CAM 实验记录\n\n- 校准温度计\n- 封装传感器"
            p.handle("send")
            p.handle("node:run")
            snap("note")
            p.handle(("node", "open", "files"))
            p.handle("node:start")
            p.sync.join(9)
            p.studio_poll(time.monotonic())
            p.handle(("node", "choose", 0))
            p.sync.join(9)
            p.studio_poll(time.monotonic())
            p.handle(("node", "pick", 0))
            p.handle(("node", "pick", 1))
            snap("files")
            p.handle("node:verify")
            p.handle("node:digest")
            snap("digest")
            assert "SHA-256" in p.item["body"]


if __name__ == "__main__":
    demo()
