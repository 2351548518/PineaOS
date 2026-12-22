"""Render fixtures with the installed typeface and no real workspace or screenshots."""

import os, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from preview import Panel, demo
import background
import extensions
from PIL import Image, ImageDraw


def test():
    with tempfile.TemporaryDirectory() as tmp:
        background.UI = extensions.STATE = Path(tmp)
        p = Panel(demo)
        p.render()

        def save(name):
            picture = p.render()
            assert not any(xy == (20, 250, 310, 332) for xy, k in p.actions), p.page
            (ROOT / "build").mkdir(exist_ok=True)
            picture.save(ROOT / "build" / (name + ".png"))

        for op in ("home", "teams", "community", "market", "exchange", "lens", "hosts", "devices"):
            p.handle("lab:" + op)
            save("studio-" + op)
        p.lab_action("connect", "operator@lab.local:22")
        save("studio-connect")
        p.handle("lab:teams")
        p.render()
        p.tap(75, 104)
        save("studio-team")
        p.handle("lab:task")
        p.input_text = "比较按秒采样和按需采样的功耗，设计一次实验。"
        p.handle("send")
        save("studio-approval")
        p.handle("功能")
        save("features")

        class MockShell:
            fd = 3
            remote = ""

            def lines(self):
                return [
                    "go:~$ pwd",
                    "/var/lib/minicpm-go-console",
                    "go:~$ seq 1 8 | wc -l",
                    "8",
                    "go:~$ python3 -c 'print(6*7)'",
                    "42",
                    "go:~$ ",
                ]

        p.sh = MockShell()
        p.handle("lab:local")
        save("studio-shell")
        if len(sys.argv) > 1:
            sys.path.insert(0, str(Path(sys.argv[1]).resolve()))
            import overlay, lens

            im = Image.new("RGB", (640, 480), "#ECF2F8")
            d = ImageDraw.Draw(im)
            from panel import font

            d.text((30, 52), "示例面板", font=font(30), fill="#102B36")
            for x0, label, col in [(40, "上一页", "#5F7286"), (360, "下一页", "#007F71")]:
                d.rounded_rectangle((x0, 300, x0 + 240, 410), radius=24, fill=col)
                d.text((x0 + 120, 355), label, fill="white", font=font(30), anchor="mm")
            pet = overlay.Overlay({"overlay": True})
            pet.enter("demo")
            Image.frombytes("RGB", im.size, pet.present(b"R", im.tobytes())[1]).save(
                ROOT / "build" / "studio-pet.png"
            )
            lens.PREF = Path(tmp) / "empty"
            view = lens.Lens()
            view.start("demo", b"R", im.tobytes())
            view.goal = "绿色的下一页按钮在哪里？"
            view.mode = "review"
            view.point = (472, 364)
            view.message = "绿色按钮文字为“下一页”，位于屏幕右下方。"
            view.draw().save(ROOT / "build" / "studio-preview.png")


if __name__ == "__main__":
    test()
