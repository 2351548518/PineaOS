"""Isolated draft/preview/send acceptance. Never touches chat, logs, gallery or workspace.

No API requests unless explicitly invoked with --paid-synthetic. That mode sends
only the three fixtures below in stand-alone requests, without user history.
"""

import argparse
import base64
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
VIDEO_HASH = "ab3b33262d0ee05782f5ed2d71803a6a4f1d03a9325e3f8759a48773d6087cab"
KEY = Path("/var/lib/minicpm-go/map.key")
QUESTIONS = {
    "image": ("这张图是什么颜色？只回答一个中文颜色词。", ("绿",)),
    "video": ("视频开始和结束分别是什么颜色？按先后顺序用两个中文颜色词回答。", ("红", "蓝")),
    "file": ("附件中的货号是几？只回答数字。", ("738",)),
}


def prepare(mod, root):
    from PIL import Image

    mod.PICTURES, mod.VIDEOS, mod.FILES = root / "pictures", root / "video", root / "files"
    pic = mod.PICTURES / "day"
    files = mod.FILES / "27"
    for path in (pic, mod.VIDEOS, files):
        path.mkdir(parents=True)
    if os.name == "nt":
        mod.GALLERY = HERE.parents[2] / "apps/photos" / "app" / "gallery_adapter.py"
        mod.FFMPEG = shutil.which("ffmpeg")
        if not mod.FFMPEG:
            raise RuntimeError("Local tests need ffmpeg")
    Image.new("RGB", (320, 240), (0, 196, 0)).save(pic / "green.png")
    (files / "stock.txt").write_text("测试货号 738\n", encoding="utf8")
    # 3 s of generated 160x96 RGB video: 15 red and 15 blue frames at 10 fps.
    # Pin the file so a replaced fixture cannot reach a real model.
    src = HERE / "colors57.mp4"
    if not src.exists():
        src = HERE / "fixtures" / src.name
    video = src.read_bytes()
    if sha256(video).hexdigest() != VIDEO_HASH:
        raise ValueError("unexpected video fixture")
    (mod.VIDEOS / "colors.mp4").write_bytes(video)


def samples(mod):
    from PIL import Image

    jobs = []

    def call(route, **body):
        assert route == "tasks" and body["_sid"] == "27"
        assert body["kind"] == "chat" and body["op"] == "add"
        jobs.append(body)
        return dict(id="101", state="queued")

    for index, (kind, (q, _)) in enumerate(QUESTIONS.items()):
        page = mod.handle("27", "attach." + kind, "", "", False, call)
        (row,) = page["rows"]
        assert row["op"] == "attach.pick" and page["refresh"] == "attach." + kind
        token = row["arg"]
        assert token.startswith(kind + ":")
        local = mod.handle("27", "attach.preview", token, "", False, call)
        assert local["refresh"] == "attach.preview" and local["rows"][0]["arg"] == token
        if kind != "file":
            assert len(local["_pixels"]) == 320 * 240 * 3
        else:
            assert "738" in local["body"]
        try:
            mod.handle("27", "attach.send", token, q, False, call)
        except ValueError:
            pass
        else:
            raise AssertionError("sent without confirmation")
        assert len(jobs) == index
        receipt = mod.handle("27", "attach.send", token, q, True, call)
        assert receipt["home"] and receipt["notice"] and len(jobs) == index + 1
        job = jobs[-1]
        assert q in job["text"]
        if kind == "file":
            assert "738" in job["text"] and "image" not in job and job["model"] == mod.TEXT
        else:
            assert job["model"] == mod.VISION
            im = Image.open(BytesIO(base64.b64decode(job["image"], validate=True)))
            if kind == "image":
                assert im.getpixel((160, 120))[1] > 170
            else:
                assert im.size == (1440, 600)
                assert im.getpixel((240, 150))[0] > 210 and im.getpixel((1200, 450))[2] > 210
        print("PASS", kind, "list, preview, confirmation, model payload", flush=True)
    return jobs


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def paid(jobs):
    # Intentionally no access to the production worker, memory or timeline.
    key = KEY.read_text(encoding="utf-8-sig").strip()
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    passed = 0
    for (kind, (_, expected)), job in zip(QUESTIONS.items(), jobs):
        content = job["text"]
        if "image" in job:
            content = [
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/jpeg;base64," + job["image"]},
                },
                {"type": "text", "text": content},
            ]
        body = dict(
            model=job["model"],
            messages=[dict(role="user", content=content)],
            stream=False,
            max_tokens=1600 if kind == "file" else 100,
        )
        request = urllib.request.Request(
            "https://api.modelbest.cn/v1/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode(),
            headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        )
        with client.open(request, timeout=45) as response:
            answer = json.loads(response.read(1024 * 1024))["choices"][0]["message"]["content"]
        ok = all(v in answer for v in expected) and (
            kind != "video" or answer.index("红") < answer.index("蓝")
        )
        print("MAP", kind, job["model"], "PASS" if ok else "unexpected response", flush=True)
        passed += int(ok)
    assert passed == len(jobs) == len(QUESTIONS), "check synthetic answers"


def main():
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--module-dir", type=Path, default=HERE.parent / "app/runtime")
    parser.add_argument("--paid-synthetic", action="store_true")
    args = parser.parse_args()
    sys.path.insert(0, str(args.module_dir.resolve(strict=True)))
    import attachments57 as mod

    with tempfile.TemporaryDirectory(prefix="attach57-") as tmp:
        prepare(mod, Path(tmp))
        jobs = samples(mod)
    if args.paid_synthetic:
        paid(jobs)


if __name__ == "__main__":
    main()
