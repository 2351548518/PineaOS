"""Explicit paid smoke test. No sensors, profile files, or saved images.

Run from /var/lib/minicpm-go as a non-root user with -IBu and --synthetic-map.
Add --staged for a separate copy arranged as tests/../app/. Without that flag
only the installed application is used. Pass --text or --scene for one call.
"""

import base64
from io import BytesIO
import os
from pathlib import Path
import signal
import sys
import time


def still():
    # A blue mug to the left of a red apple. No text, profiles or camera input.
    from PIL import Image, ImageDraw

    im = Image.new("RGB", (192, 144), "#fff6e1")
    draw = ImageDraw.Draw(im)
    draw.rectangle((0, 85, 191, 143), "#dbb68a")
    draw.ellipse((16, 93, 113, 114), "#c69c6b")
    draw.ellipse((112, 97, 177, 113), "#c69c6b")
    draw.ellipse((61, 49, 104, 90), outline="#1672d9", width=8)
    draw.rounded_rectangle((17, 36, 84, 106), 11, fill="#2187e6")
    draw.ellipse((17, 27, 84, 45), fill="#004f9a", outline="#82c8ff", width=3)
    draw.ellipse((23, 33, 78, 43), fill="#4f3023")
    draw.line((26, 51, 26, 88), fill="#7dc2fb", width=4)
    draw.ellipse((110, 55, 151, 106), fill="#d81e29")
    draw.ellipse((130, 54, 174, 106), fill="#e4282d")
    draw.line((141, 59, 144, 42), fill="#643016", width=4)
    draw.ellipse((143, 37, 163, 48), fill="#419840")
    draw.ellipse((118, 64, 126, 73), fill="#ff9d91")
    buf = BytesIO()
    im.save(buf, "JPEG", quality=86)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def run(staged, text, scene):
    app = (
        Path(__file__).resolve().parents[1] / "app"
        if staged
        else Path("/opt/pineacam/minicpm-go/app")
    )
    sys.path.insert(0, str(app))
    import ambient_reply as brain
    import ambient_persona

    for module in (brain, ambient_persona):
        if Path(module.__file__).resolve() != app / (module.__name__ + ".py"):
            raise ValueError()
    fixtures = []
    if text:
        fixtures.append(
            dict(skin=4, event="keyboard", memory=dict(mood=1, bond=2, period=3, favorite=4))
        )
    if scene:
        fixtures.append(dict(skin=5, event="scene", image=still()))
    passed = True
    for packet in fixtures:
        stage = "build"
        try:
            request = brain.packet_body(packet)
            expected = "MiniCPM-V-4.7-35B-A3B" if packet["event"] == "scene" else "MiniCPM5-2B"
            if request["model"] != expected or "tools" in request:
                raise ValueError()
            stage = "request"
            started = time.monotonic()
            raw = brain.complete(request)
            stage = "validate"
            output = brain.animation(raw)
            if (
                set(output) != {"pose", "text"}
                or output["pose"] not in brain.POSES
                or not 6 <= len(output["text"]) <= 20
            ):
                raise ValueError()
            print(
                expected,
                "OK",
                round((time.monotonic() - started) * 1000),
                "ms",
                output["pose"],
                output["text"],
                flush=True,
            )
        except Exception as error:
            # Never print raw API data, the request, or exception detail.
            print(packet["event"], "FAILED", stage, type(error).__name__, flush=True)
            passed = False
    return 0 if passed else 1


if __name__ == "__main__":
    opts = set(sys.argv[1:])
    if (
        sys.platform != "linux"
        or os.geteuid() == 0
        or Path.cwd() != Path("/var/lib/minicpm-go")
        or "--synthetic-map" not in opts
        or {"--text", "--scene"} <= opts
        or opts - {"--synthetic-map", "--text", "--scene", "--staged"}
    ):
        raise SystemExit(2)
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    signal.alarm(40)
    try:
        raise SystemExit(run("--staged" in opts, "--scene" not in opts, "--text" not in opts))
    except Exception as error:
        print("FAILED", type(error).__name__, flush=True)
        raise SystemExit(1)
