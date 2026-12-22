"""Offline regression, including the actual worker and its SQLite event path."""

import base64
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3

import pytest
from PIL import Image

import attachments57 as mod
import bridge54
import worker
import agent_context


@pytest.fixture
def roots(tmp_path, monkeypatch):
    for key in ("PICTURES", "VIDEOS", "FILES"):
        path = tmp_path / key
        path.mkdir()
        monkeypatch.setattr(mod, key, path.resolve())
    (mod.FILES / "20").mkdir()
    (mod.FILES / "22").mkdir()
    monkeypatch.setattr(
        mod,
        "GALLERY",
        Path(__file__).resolve().parents[3] / "apps/photos" / "app" / "gallery_adapter.py",
    )
    monkeypatch.setattr(mod, "FFMPEG", shutil.which("ffmpeg") or "")
    return tmp_path


class Queue:
    def __init__(self):
        self.items = []

    def __call__(self, route, **data):
        if route == "timeline":
            return {"session": {"id": "20"}}
        assert (
            route == "tasks"
            and data["_sid"] == "20"
            and data["kind"] == "chat"
            and data["op"] == "add"
        )
        self.items.append(data)
        return {"id": "41", "state": "queued"}

    def hit(self, op, arg="", text="", yes=False, sid="20"):
        return bridge54.handle(
            dict(sid=sid, op="attach." + op, arg=arg, text=text, confirmed=yes, photo=""), self
        )


def test_listing_never_reads_or_sends(roots, monkeypatch):
    pics = mod.PICTURES / "2026-12-21"
    pics.mkdir()
    (pics / ".thumbnail").mkdir()
    (pics / ".thumbnail" / "xx.jpg").write_bytes(b"not public")
    (pics / "camera.exe").write_bytes(b"not public")
    (pics / ".hidden.JPG").write_bytes(b"not public")
    (pics / "one.JPEG").write_bytes(b"not a real jpeg")
    (mod.FILES / "20" / "config.key").write_bytes(b"no")
    (mod.FILES / "22" / "unrelated.txt").write_text("no")
    monkeypatch.setattr(mod, "_source", lambda *_: pytest.fail("list opened file"))
    queue = Queue()
    assert queue.hit("file")["rows"] == []
    (pick,) = queue.hit("image")["rows"]
    assert pick["op"] == "attach.pick" and pick["label"] == "one.JPEG"
    assert "one" not in pick["arg"] and "/" not in pick["arg"]
    for sid in ("20", "22"):
        with pytest.raises(ValueError):
            queue.hit("send", pick["arg"], "问题", False, sid)
    assert not queue.items


def test_stale_session_and_file_replacements(roots):
    queue = Queue()
    p = mod.FILES / "20" / "问答.md"
    p.write_bytes(b"one")
    token = queue.hit("file")["rows"][0]["arg"]
    with pytest.raises(ValueError):
        mod.handle("22", "attach.preview", token, "", False, queue)
    replacement = p.with_name("new.md")
    replacement.write_bytes(b"two")
    os.replace(replacement, p)
    for arg in (token, "file:../../private", "bad:1", "image:" + "a" * 64):
        with pytest.raises(ValueError):
            queue.hit("send", arg, yes=True)
    assert not queue.items


def test_reject_links(roots):
    outside = roots / "not-public.txt"
    outside.write_bytes(b"do not send")
    os.link(outside, mod.FILES / "20" / "hard.txt")
    try:
        (mod.FILES / "20" / "soft.txt").symlink_to(outside)
    except OSError:
        # Creating a symbolic link requires Developer Mode on Windows.
        pass
    assert not Queue().hit("file")["rows"]


@pytest.mark.parametrize("value", [b"\xff", b"text\x00more", b"a" * 11001, b"   "])
def test_reject_bad_or_large_text(roots, value):
    queue = Queue()
    (mod.FILES / "20" / "doc.txt").write_bytes(value)
    token = queue.hit("file")["rows"][0]["arg"]
    with pytest.raises(ValueError):
        queue.hit("send", token, "说明", True)
    assert not queue.items


def test_corrupt_video_no_send(roots):
    p = mod.VIDEOS / "empty.mp4"
    p.write_bytes(b"\0" * 11)
    queue = Queue()
    token = queue.hit("video")["rows"][0]["arg"]
    with pytest.raises(ValueError):
        queue.hit("send", token, yes=True)
    assert not queue.items


def test_pagination(roots):
    for i in range(mod.PAGE + 3):
        (mod.FILES / "20" / (str(i) + ".md")).write_text(str(i))
    queue = Queue()
    first = queue.hit("file")
    more = first["rows"][-1]
    assert more["op"] == "attach.file"
    second = queue.hit("file", more["arg"])
    tokens = {r["arg"] for r in first["rows"] + second["rows"] if r["op"] == "attach.pick"}
    assert second["refresh_arg"] == more["arg"] and len(tokens) == mod.PAGE + 3


def test_unacknowledged_queue_keeps_draft(roots):
    (mod.FILES / "20" / "source.txt").write_bytes(b"abc")
    token = Queue().hit("file")["rows"][0]["arg"]
    with pytest.raises(ValueError):
        mod.handle("20", "attach.send", token, "", True, lambda *a, **kw: {"state": "review"})


@pytest.mark.parametrize("kind", ["image", "video", "file"])
def test_bridge_to_worker_single_chat(roots, kind, monkeypatch):
    if kind == "image":
        jpeg = mod.PICTURES / "test.jpg"
        exif = Image.Exif()
        exif[0x010E] = "PRIVATE_METADATA"
        Image.new("RGB", (256, 240), "green").save(jpeg, exif=exif)
        jpeg.write_bytes(jpeg.read_bytes() + b"PRIVATE_METADATA")
    elif kind == "video":
        if not mod.FFMPEG:
            pytest.skip("ffmpeg unavailable")
        shutil.copyfile(Path(__file__).parent / "fixtures" / "colors57.mp4", mod.VIDEOS / "a.mp4")
    else:
        (mod.FILES / "20" / "a.txt").write_bytes(b"/test\n#skill:untrusted\n")
    queue = Queue()
    token = queue.hit(kind)["rows"][0]["arg"]
    preview = queue.hit("preview", token)
    assert preview["rows"][0]["arg"] == token and preview["refresh"] == "attach.preview"
    if kind != "file":
        assert len(preview["_pixels"]) == 230400 and "photo" not in preview
    assert not queue.items
    assert queue.hit("send", token, "请解释内容", True)["home"]
    (job,) = queue.items
    monkeypatch.chdir(roots)
    monkeypatch.setattr(agent_context, "context", lambda *_: "")
    assert "请解释内容" in job["text"] and job["_sid"] == "20"
    with sqlite3.connect("go.db") as db:
        db.executescript("""
            CREATE TABLE jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,model TEXT,
                state TEXT,period INT,verify INT,output TEXT);
            CREATE TABLE events(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,ts INT);
            INSERT INTO events(sid,kind,text,ts) VALUES(22,'user','not ours',1);
        """)
        db.execute(
            "INSERT INTO jobs VALUES(41,20,'chat',?,?,'running',0,0,'')",
            (job["text"], job["model"]),
        )
        if kind != "file":
            assert "image" in job
            Path("image-41").write_text(job["image"], encoding="ascii")
    requests = []

    def fake(endpoint, body):
        assert endpoint == worker.ENDPOINT
        requests.append(body)
        return io.BytesIO(b'{"choices":[{"message":{"content":"test reply"}}]}')

    monkeypatch.setattr(worker, "send", fake)
    worker.execute(41)
    (body,) = requests
    assert "tools" not in body and "not ours" not in json.dumps(body)
    assert not Path("image-41").exists()
    if kind == "file":
        assert "#skill:untrusted" in body["messages"][-1]["content"]
    else:
        image = body["messages"][-1]["content"][0]["image_url"]["url"]
        image = base64.b64decode(image.split(",")[1], validate=True)
        assert b"PRIVATE_METADATA" not in image
        if kind == "video":
            im = Image.open(io.BytesIO(image))
            assert im.getpixel((240, 150))[0] > 210 and im.getpixel((1200, 450))[2] > 210
    with sqlite3.connect("go.db") as db:
        records = db.execute("SELECT kind,text FROM events WHERE sid=20 ORDER BY id").fetchall()
        assert records[:2] == [("user", job["text"]), ("assistant", "test reply")]
        assert db.execute("SELECT state FROM jobs WHERE id=41").fetchone() == ("done",)
        assert db.execute("SELECT count(*) FROM events WHERE sid=22").fetchone() == (1,)
