"""Board-side staged extension acceptance without touching the desktop or API.

python3 -IBu qa_extensions.py /path/to/extensions [--app /path/to/flat/app]
"""

import argparse
import base64
import hashlib
import importlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import sysconfig
import tempfile
import time
from unittest.mock import patch


NAMES = ("harness", "live", "protocol", "panel", "chat_ui")
SUFFIX = ".cpython-313-aarch64-linux-gnu.so"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def check(directory, app, kind):
    sys.path[:0] = [str(directory), str(app)]
    start = time.perf_counter()
    for name in NAMES:
        module = importlib.import_module(name)
        wanted = directory / (name + (SUFFIX if kind == "ext" else ".py"))
        assert Path(module.__file__).resolve() == wanted, name
    import harness, live, panel, protocol

    load = time.perf_counter() - start
    assert harness.voice52().lib.g52_version() == 5202
    frame = struct.pack("<hh", 2300, -2300) * 800
    data = live.encode_pcm(frame)
    assert len(live.decode_audio(base64.b64encode(data))) == len(frame)
    assert protocol.casual_init("")["payload"]["voice"]["ref_audio_base64"]
    agent = harness.VoiceAgent("4")
    updates = []

    def local(route, **fields):
        assert route == "agent"
        updates.append(fields)
        return {"id": "37"}

    with (
        patch.object(harness, "execution_mode", return_value="full"),
        patch.object(harness, "call", local),
        patch.object(panel, "Pet", return_value=None),
        patch.object(panel.background, "remaining", return_value=0),
    ):
        query = "授权远程 MCP example 写代码"
        receipt = agent.accept("c", "go_agent", query, 1, True)
        assert receipt["state"] == "review" and agent.handoff == (query, "full", True, True)
        assert not updates
        ui = panel.Panel(local)
        ui.sid = "4"
        ui.handle("compose")
        ui.pinyin = "wo"
        image = ui.render()
        assert image.size == (640, 480) and any(a == "send" for _, a in ui.actions)
        assert any(isinstance(a, tuple) and a[0] == "choose" for _, a in ui.actions)
        keyboard = sha(image.tobytes())
        ui.native_plan(query, kind="goal", prefilled=True)
        image = ui.render()
        assert any(a == "confirm-native" for _, a in ui.actions) and not updates
        review = sha(image.tobytes())
        ui.handle("confirm-native")
        assert updates == [dict(op="local", text="agent-goal " + query, _sid="4")]
    print(
        json.dumps(
            dict(import_ms=round(load * 1000, 2), keyboard=keyboard, review=review, pcm=sha(data))
        )
    )


def compare(artifacts, app):
    if sysconfig.get_config_var("EXT_SUFFIX") != SUFFIX:
        raise RuntimeError("Python ABI mismatch")
    listed = json.loads((artifacts / "manifest.json").read_bytes())
    if sorted(row["name"] for row in listed) != sorted(NAMES):
        raise ValueError("Unexpected module list")
    with tempfile.TemporaryDirectory(prefix="go52-") as tmp:
        stage = Path(tmp)
        for asset in ("voice.wav", "pinyin.txt", "libgo_voice52.so"):
            (stage / asset).write_bytes((app / asset).read_bytes())
        for row in listed:
            filename = row["name"] + ".py"
            raw = (app / filename).read_bytes()
            if sha(raw) != row["source_sha256"]:
                raise RuntimeError("Stale module " + filename)
            (stage / filename).write_bytes(raw)

        def run(kind):
            cmd = [sys.executable, "-IBu", __file__, str(stage), "--app", str(app), "--child", kind]
            report = json.loads(subprocess.check_output(cmd, timeout=35))
            print(kind, "import_ms", report.pop("import_ms"), flush=True)
            return report

        before = run("py")
        for row in listed:
            filename = row["name"] + SUFFIX
            raw = (artifacts / filename).read_bytes()
            if sha(raw) != row["sha256"]:
                raise RuntimeError("Binary mismatch " + filename)
            (stage / filename).write_bytes(raw)
        after = run("ext")
        if before != after:
            raise RuntimeError("UI or PCM mismatch")
        print("PASS 5 modules, PCM, synthetic keyboard and approval pixels, MCP confirmation")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Assertions are required")
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path)
    cli.add_argument("--app", type=Path, default=Path("/maixapp/apps/minicpm_go"))
    cli.add_argument("--child", choices=("py", "ext"), help=argparse.SUPPRESS)
    args = cli.parse_args()
    if args.child:
        check(args.directory.resolve(), args.app.resolve(), args.child)
    else:
        compare(args.directory.resolve(), args.app.resolve())
