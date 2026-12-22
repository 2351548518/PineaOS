"""Offline request/response contracts. Pass --map to explicitly test synthetic inputs on MAP."""

import io
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import base64

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import worker
import harness
from PIL import Image, ImageDraw, ImageFont


def synthetic():
    im = Image.new("RGB", (520, 130), "white")
    font = ImageFont.truetype(
        (
            r"C:\Windows\Fonts\arial.ttf"
            if os.name == "nt"
            else "/maixapp/share/font/SourceHanSansCN-Regular.otf"
        ),
        44,
    )
    ImageDraw.Draw(im).text((40, 25), "MODEL TEST 12345", fill="black", font=font)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test():
    db = sqlite3.connect(":memory:")
    db.execute("create table events(id INTEGER PRIMARY KEY, sid INT,kind TEXT,text TEXT)")
    dry = "--map" not in sys.argv
    image = synthetic()
    Path("image-1").write_text(image, "ascii")
    if not dry:
        # Only load the key when constructing a request. No copy of credentials in tmp.
        real = worker.send

        def actual(url, data):
            cwd = Path.cwd()
            try:
                os.chdir(harness.DATA)
                return real(url, data)
            finally:
                os.chdir(cwd)

        worker.send = actual
    messages = []

    def stub(url, data):
        messages.append(data)
        if data["model"] == "MiniCPM-OCR-1.0":
            assert url.endswith("/document-parse") and data["image"].endswith(image)
        if data["model"] == "MiniCPM-OCR-Jev":
            assert data["minicpm_ocr_jev"]["mode"] == "score" and "max_tokens" not in data
            result = json.dumps({"results": [{"verdict": "scored", "prob_yes": 0.99}]})
        else:
            result = "MODEL TEST 12345"
        if "tools" in data and data["messages"][-1]["role"] == "user":
            msg = {
                "tool_calls": [{"id": "fake", "function": {"name": "go_info", "arguments": "{}"}}]
            }
        else:
            if "tools" in data:
                assert data["messages"][-1]["role"] == "tool"
            msg = {"content": result}
        return io.BytesIO(json.dumps({"choices": [{"message": msg}]}).encode())

    if dry:
        worker.send = stub

    def fake(route, body, limited=False):
        if route == "record":
            assert body["role"] == "tool" and body["_parent"] == "1"
            return {}
        assert route == "info" and limited
        return dict(available_mib="12345", disk_free_mib="8000", uptime_s="22660")

    harness.request = fake
    models = {
        "MiniCPM5-2B": "调用工具查询可用内存，答案只写可用内存的数字。",
        "MiniCPM5-1B": "只回复数字 12345",
        "MiniCPM-V-4.7-1B": "只写图上的文字",
        "MiniCPM-V-4.7-35B-A3B": "读出图片中的数字",
        "MiniCPM-OCR-1.0": "提取文字",
        "MiniCPM-OCR-Jev": "MODEL TEST 12345",
    }
    failed = []
    for model, prompt in models.items():
        job = dict(id=1, sid=1, text=prompt, model=model, period=0)
        data = worker.request_body(db, job)
        assert ("tools" in data) == (model == "MiniCPM5-2B")
        try:
            response, _ = worker.complete(data, job)
            valid = "12345" in response or ("Jev" in model and "一致性评分" in response)
            print(model, "OK" if valid else "Unexpected result", len(response), flush=True)
            if not valid:
                failed.append(model)
        except Exception as e:
            print(model, type(e).__name__, getattr(e, "code", None), flush=True)
            failed.append(model)
    print("mode", "fixture" if dry else "synthetic MAP", "failed", failed)
    assert not failed


if __name__ == "__main__":
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory() as temp:
        try:
            os.chdir(temp)
            test()
        finally:
            os.chdir(cwd)
