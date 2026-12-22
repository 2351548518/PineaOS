"""Test the activity capsule entirely with synthetic service records and pixels."""

from contextlib import nullcontext
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
import system_bar as sb
import exclusive_flag as ef


class SystemBarTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.clock = 101.0
        self.path = self.base / "activity.json"
        for attr, value in (
            ("UI", self.base),
            ("PROC", self.base / "proc"),
            ("DB", self.base / "go.db"),
            ("CG", self.base / "cgroup"),
        ):
            p = patch.object(sb, attr, value)
            p.start()
            self.addCleanup(p.stop)
        timer = patch.object(sb.time, "monotonic", side_effect=lambda: self.clock)
        timer.start()
        self.addCleanup(timer.stop)
        self.bar = sb.SystemBar(self.path, clock=lambda: self.clock)
        self.addCleanup(sb._job_rows.cache_clear)

    def put(self, state):
        self.clock += 0.25
        sb.publish(state, path=self.path)
        return self.bar.poll()

    def member(self, unit, pid):
        path = sb.CG / (unit + ".service") / "cgroup.procs"
        path.parent.mkdir(parents=True)
        path.write_text(str(pid) + "\n")

    def proc(self, pid, start, state="S"):
        file = sb.PROC / str(pid) / "stat"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(f"{pid} (foo) bar) {state} " + "0 " * 18 + str(start))

    def test_idle_no_work_or_frame_copy(self):
        self.assertFalse(self.bar.poll())
        self.assertFalse(self.bar.active)
        self.assertEqual(self.bar.pixels(), {})
        self.assertFalse(self.bar.hit(320, 10))
        data = bytes(640 * 480 * 3)
        self.assertIs(self.bar.paint(b"R", data), data)
        self.assertEqual(sb.publish(path=self.path), {})
        self.assertFalse(self.path.exists())

    def test_expiration_and_no_unnecessary_redraw(self):
        self.assertTrue(self.put({"running": 1}))
        self.assertFalse(self.put({"running": 1}))
        self.assertFalse(self.bar.poll())
        self.clock += sb.TTL
        self.assertTrue(self.bar.poll())
        self.assertFalse(self.bar.active)
        self.assertFalse(self.bar.poll())
        self.assertTrue(self.put({"voice": 147}))
        self.clock += 1
        self.assertTrue(self.bar.poll())
        self.assertEqual(self.bar.state["voice"], 146)
        self.assertTrue(self.put({}))
        self.assertFalse(self.path.exists())

    def test_untrusted_content_not_displayed(self):
        self.assertTrue(
            self.put(
                {
                    "running": 1,
                    "text": "private",
                    "token": "secret",
                    "ssid": "wifi",
                    "queued": "5",
                    "review": True,
                    "voice": -1,
                }
            )
        )
        self.assertEqual(self.bar.state, {"running": 1})
        self.assertNotIn(b"private", self.path.read_bytes())
        for malformed in (
            "{}",
            "[101, null]",
            "[true, {}]",
            "[999, {\"running\": 9}]",
            "[NaN, {\"ai\": 1}]",
            "x" * 2500,
            "[",
        ):
            self.path.write_text(malformed)
            self.clock += 0.25
            self.bar.poll()
            self.assertFalse(self.bar.active)

    def test_voice_requires_live_owner_and_valid_lifetime(self):
        self.proc(45, 7)
        (self.base / "talk.json").write_text(json.dumps(dict(pid=45, start="7", until=180.1)))
        self.assertEqual(sb.sample(), {"voice": 80})
        self.proc(45, 7, "Z")
        self.assertFalse(sb.sample())
        self.proc(45, 8)
        self.assertFalse(sb.sample())
        self.proc(45, 7)
        self.clock = 181
        self.assertFalse(sb.sample())

    def test_gesture_report_is_not_liveness(self):
        report = self.base / "gesture-status.json"
        report.write_text(json.dumps({"operator": True, "done": 1, "steps": ["secret"]}))
        self.assertFalse(sb.sample())
        self.member("minicpm-go-gesture", 53)
        self.proc(53, 600)
        with (
            patch.object(sb.time, "CLOCK_BOOTTIME", 1, create=True),
            patch.object(sb.time, "clock_gettime", return_value=15.0, create=True),
            patch.object(sb.os, "sysconf", return_value=100, create=True),
        ):
            self.assertEqual(sb.publish(path=self.path), {"ai": 2})
            self.assertNotIn("secret", self.path.read_text())
            os.utime(report, (time.time() - 120,) * 2)
            self.assertEqual(sb.sample(), {"gesture": 1})
            self.proc(53, 600, "Z")
            self.assertEqual(sb.sample(), {})

    def test_read_only_projection_and_service_guard(self):
        db = sqlite3.connect(sb.DB)
        try:
            db.execute("CREATE TABLE jobs (state TEXT, due INT, text TEXT)")
            db.execute("CREATE INDEX job_due ON jobs(state,due)")
            db.executemany(
                "INSERT INTO jobs VALUES (?,?,'never publish')",
                [
                    ("running", 1),
                    ("queued", 1),
                    ("queued", int(time.time()) + 30),
                    ("pc_wait", 1),
                    ("review", 2),
                    ("review", 3),
                    ("paused", 5),
                    ("done", 6),
                ],
            )
            db.commit()
        finally:
            db.close()
        self.assertFalse(sb.sample())
        self.member("minicpm-go", 19)
        self.assertEqual(
            sb.publish(path=self.path), dict(running=1, queued=1, scheduled=1, review=2, pc_wait=1)
        )
        self.assertNotIn("never publish", self.path.read_text())
        sb.DB.unlink()
        self.assertFalse(sb.sample())
        self.assertFalse(sb.DB.exists())

    def jobs(self):
        self.member("minicpm-go", 19)
        self.clock = 300.0
        writer = sqlite3.connect(sb.DB)
        self.addCleanup(writer.close)
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE jobs (state TEXT, due INT)")
        writer.execute("CREATE INDEX job_due ON jobs(state,due)")
        writer.commit()
        return writer

    def test_idle_cache_closes_reader_and_rechecks_after_ttl(self):
        writer = self.jobs()
        readers = []
        connect = sqlite3.connect

        def open_reader(*args, **kwargs):
            db = connect(*args, **kwargs)
            readers.append(db)
            return db

        with patch.object(sqlite3, "connect", side_effect=open_reader):
            for tick in range(6):
                self.clock = 300.0 + tick * 0.5
                self.assertEqual(sb.sample(), {})
            self.assertEqual(len(readers), 1)
            with self.assertRaises(sqlite3.ProgrammingError):
                readers[0].execute("SELECT 1")
            self.clock = 300.0 + sb.TTL
            self.assertEqual(sb.sample(), {})
            self.assertEqual(len(readers), 2)
            self.assertEqual(writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0], 0)

    def test_wal_commit_and_due_change_without_reopening(self):
        writer = self.jobs()
        with (
            patch.object(sqlite3, "connect", wraps=sqlite3.connect) as opened,
            patch.object(sb.time, "time", return_value=900) as wall,
        ):
            self.assertFalse(sb.sample())
            writer.execute("INSERT INTO jobs VALUES ('queued',901)")
            writer.commit()
            self.assertEqual(sb.sample(), {"scheduled": 1})
            wall.return_value = 901
            self.assertEqual(sb.sample(), {"queued": 1})
            self.assertEqual(opened.call_count, 2)
            writer.execute("UPDATE jobs SET state='running'")
            writer.commit()
            self.assertEqual(sb.sample(), {"running": 1})
            self.assertEqual(opened.call_count, 3)

    def test_service_restart_and_failed_query_clear_cached_activity(self):
        writer = self.jobs()
        writer.execute("INSERT INTO jobs VALUES ('running',1)")
        writer.commit()
        self.assertEqual(sb.publish(path=self.path), {"running": 1})
        proc = sb.CG / "minicpm-go.service" / "cgroup.procs"
        proc.write_text("20")
        with patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("busy")):
            self.assertEqual(sb.publish(path=self.path), {})
            self.assertFalse(self.path.exists())
        self.assertEqual(sb._job_rows.cache_info().currsize, 0)
        self.assertEqual(sb.sample(), {"running": 1})
        proc.unlink()
        self.assertFalse(sb.sample())
        self.assertEqual(sb._job_rows.cache_info().currsize, 0)

    def test_hit_targets_respect_desktop_pet(self):
        self.put({"voice": 172})
        self.assertTrue(self.bar.hit(320, 11))
        self.assertTrue(self.bar.hit(181, 13, home=True))
        self.assertFalse(self.bar.hit(282, 12, home=True))
        self.assertFalse(self.bar.hit(180, 42, home=True))
        self.assertFalse(self.bar.hit(320, 101))

    def test_pixels_match_scanout_and_alpha(self):
        self.put({"ai": 2})
        data = b"\x05\x09\x13" * (640 * 480)
        rgba = b"\x05\x09\x13\x22" * (640 * 480)
        rgbout = self.bar.paint(b"R", data)
        rgbaout = self.bar.paint(b"Q", rgba)
        pixels = self.bar.pixels()
        self.assertIs(pixels, self.bar.pixels())
        self.assertTrue(1800 < len(pixels) < 4000)
        for index, argb in pixels.items():
            x, col = divmod(index, 480)
            y = 479 - col
            self.assertIn(y, range(sb.H))
            r, g, b = (argb >> 16) & 255, (argb >> 8) & 255, argb & 255
            at = 640 * y + x
            self.assertEqual(rgbout[at * 3 : at * 3 + 3], bytes((r, g, b)))
            self.assertEqual(rgbaout[at * 4 : at * 4 + 4], bytes((r, g, b, 255)))
            self.assertEqual(argb >> 24, 255)
        self.assertEqual(rgbout[640 * 20 * 3 :], data[640 * 20 * 3 :])
        self.assertEqual(rgbaout[640 * 20 * 4 :], rgba[640 * 20 * 4 :])
        self.assertIs(self.bar.paint(b"X", data), data)
        self.assertIs(self.bar.paint(b"Q", data), data)
        self.assertIs(self.bar.paint(b"R", b""), b"")

    def test_all_modes_are_distinct_and_no_cache_of_input(self):
        outputs = set()
        for state in [
            {"voice": 180},
            {"voice": 140, "ai": 1},
            {"voice": 30, "gesture": 1},
            {"ai": 1},
            {"ai": 2},
            {"gesture": 1},
            {"running": 1},
            {"review": 1},
            {"queued": 1},
            {"pc_wait": 1},
            {"scheduled": 1},
        ]:
            self.put(state)
            source = bytes(640 * 480 * 3)
            out = self.bar.paint(b"R", source)
            outputs.add(out[: sb.H * 640 * 3])
            self.assertEqual(source, bytes(640 * 480 * 3))
        self.assertEqual(len(outputs), 11)
        self.assertLessEqual(sb._spans.cache_info().currsize, 8)
        self.assertLessEqual(sb._pixels.cache_info().currsize, 2)


class CandidateTests(unittest.TestCase):
    def test_elf_python_alias_and_untrusted_foreground(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proc = root / "123"
            proc.mkdir()
            (proc / "cmdline").write_bytes(b"python3\0-I\0-B\0/maixapp/apps/benchmark/main.py\0")
            links = {"exe": "/maixapp/apps/settings/settings", "cwd": "/"}
            with (
                patch.object(ef.os, "readlink", side_effect=lambda path: links[path.name]),
                patch.object(ef.pet, "_contact_owner", return_value=True),
                patch.object(ef.pet, "identity", return_value=(123, "birth")) as identity,
            ):
                self.assertEqual(ef._candidate(root), ("settings", (123, "birth")))
                links["exe"] = "/usr/local/bin/python3"
                self.assertEqual(ef._candidate(root), ("benchmark", (123, "birth")))
                links["cwd"] = "/maixapp/apps/pinea_desk"
                self.assertIsNone(ef._candidate(root))
                self.assertEqual(identity.call_count, 2)
                links["cwd"] = "/maixapp/apps/benchmark"
                identity.return_value = None
                self.assertIsNone(ef._candidate(root))


class ExclusiveFlagTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.clock = 101.0
        self.path = self.base / "activity.json"
        self.original = b"\x12\x34\0\0" * (640 * 480)
        self.data = bytearray(self.original)
        self.words = memoryview(self.data).cast("I")
        self.addCleanup(self.words.release)
        self.fd = Mock(O_CLOEXEC=1, O_RDWR=2, O_NOFOLLOW=4)
        self.fd.open.return_value = 11
        self.fd.fstat.return_value = SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=0)
        self.fd.major.return_value, self.fd.minor.return_value = 29, 0
        self.mm = Mock(MAP_SHARED=1, PROT_READ=2, PROT_WRITE=4)
        self.mm.mmap.return_value = nullcontext(self.data)
        self.runtime = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o700)
        self.owner = Mock(return_value=("benchmark", (123, "77")))
        self.live = Mock(return_value=True)
        self.mode = Mock(return_value=True)
        for module, name, value in [
            (ef, "os", self.fd),
            (ef, "mmap", self.mm),
            (ef, "_candidate", self.owner),
            (ef.pet, "STATE", self.base),
            (ef.pet, "NEXT", self.base / "next"),
            (ef.pet, "present", self.live),
            (ef.pet, "compatible", self.mode),
            (Path, "lstat", lambda _: self.runtime),
            (sb.time, "monotonic", lambda: self.clock),
        ]:
            p = patch.object(module, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.flag = ef.ExclusiveFlag()
        self.flag.bar = sb.SystemBar(self.path, clock=lambda: self.clock)
        self.addCleanup(self.flag.close)

    def tick(self, allowed=True, **state):
        self.clock += 0.5
        sb.publish(state, path=self.path)
        return self.flag.tick(allowed)

    def test_two_phase_commit_coexists_with_pet_and_restores(self):
        pet_index = 12 * 480 + 247
        self.words[pet_index] = 0xFF765432
        before = bytes(self.data)
        self.assertFalse(self.tick(ai=1))
        self.assertEqual(self.data, before)
        self.assertTrue(self.tick(ai=1))
        first = bytes(self.data)
        self.assertNotEqual(first, before)
        self.assertTrue(self.tick(ai=2))
        self.assertNotEqual(self.data, first)
        self.assertEqual(self.words[pet_index], 0xFF765432)
        self.assertFalse(self.tick(allowed=False, ai=2))
        self.assertEqual(self.data, before)
        self.fd.close.assert_called_once_with(11)
        self.flag.close()
        self.fd.close.assert_called_once_with(11)

    def test_fresh_status_and_foreground_required(self):
        self.assertFalse(self.tick())
        for name in ("stock", "inflight", "next"):
            marker = self.base / name
            marker.touch()
            self.assertFalse(self.tick(running=1))
            marker.unlink()
        self.assertFalse(self.tick(allowed=False, running=1))
        self.live.return_value = False
        self.assertFalse(self.tick(ai=1))
        self.assertFalse(self.fd.open.called)
        self.live.return_value = True
        self.assertFalse(self.tick(voice=80))
        self.assertTrue(self.tick(voice=79))
        self.clock += sb.TTL
        self.assertFalse(self.flag.tick(True))
        self.assertEqual(self.data, self.original)
        self.fd.close.assert_called_once_with(11)

    def test_incompatible_layer_unsafe_directory_and_occupied_cells(self):
        self.runtime.st_mode = stat.S_IFDIR | 0o755
        self.assertFalse(self.tick(review=1))
        self.assertFalse(self.fd.open.called)
        self.runtime.st_mode = stat.S_IFDIR | 0o700
        self.clock += 3
        self.mode.return_value = False
        self.assertFalse(self.tick(review=1))
        self.assertFalse(self.mm.mmap.called)
        self.clock += 3
        self.mode.return_value = True
        self.words[479] = 0xFFDDDDDD
        self.assertFalse(self.tick(review=1))
        self.assertFalse(self.tick(review=1))
        self.assertEqual(self.words[479], 0xFFDDDDDD)
        self.words[479] = 0x3412
        self.assertEqual(self.data, self.original)

    def test_other_writer_or_foreground_transition_stops_drawing(self):
        self.assertFalse(self.tick(gesture=1))
        self.words[479] = 0xFFFFFFFF
        self.assertFalse(self.tick(gesture=1))
        self.assertEqual(self.words[479], 0xFFFFFFFF)
        self.words[479] = 0x3412
        self.clock += 3
        self.assertFalse(self.tick(gesture=1))
        self.assertTrue(self.tick(gesture=1))
        self.words[479] = 0xFF123456
        self.assertFalse(self.tick(gesture=1))
        self.assertEqual(self.words[479], 0xFF123456)
        self.words[479] = 0x3412
        self.assertEqual(self.data, self.original)
        self.clock += 3
        self.assertFalse(self.tick(gesture=1))
        self.assertTrue(self.tick(gesture=1))
        self.live.return_value = False
        self.assertFalse(self.tick(gesture=1))
        self.assertEqual(self.data, self.original)


def preview():
    """Real home renderer, fabricated icons and activity. No sensor or client calls."""
    from desktop_ui import Desktop
    from buddy_ui import render

    desktop = Desktop()
    desktop.clock = lambda: datetime(2026, 12, 19, 10, 27)
    apps = [
        dict(id=k, name=v, icon="", managed=(i < 2))
        for i, (k, v) in enumerate(
            [
                ("minicpm_go", "MiniCPM Go"),
                ("benchmark", "跑分"),
                ("settings", "设置"),
                ("camera", "相机"),
                ("photos", "相册"),
                ("wifi", "网络"),
                ("video", "播放器"),
                ("app_store", "应用商店"),
                ("clock", "时钟"),
            ]
        )
    ]
    with patch("desktop_ui._route", side_effect=lambda item: item["managed"]):
        pic = desktop.draw(apps)
    pic = render(
        pic,
        status="busy",
        cloud=False,
        opened=False,
        message="",
        source="local",
        pose="rest",
        frame=0,
        skin=0,
        quota=6,
    )
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "activity.json"
        sb.publish({"voice": 157}, path=path)
        bar = sb.SystemBar(path)
        bar.poll()
        Image.frombytes("RGB", pic.size, bar.paint(b"R", pic.tobytes(), home=True)).save(
            ROOT / "docs" / "activity-home.png"
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--preview"]:
        preview()
    else:
        unittest.main()
