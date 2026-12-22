"""Synthetic AR24 words and a mock /proc only. No display, touch or SSH access."""

from contextlib import nullcontext
import hashlib
import os
from pathlib import Path
import stat
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import exclusive_pet as pet
import main
import registry


class Graphics(unittest.TestCase):
    def setUp(self):
        self.data = bytearray(b"\x34\x12\0\0" * (pet.LENGTH // 4) + b"\x99" * pet.LENGTH)
        self.initial = bytes(self.data)
        self.plane = memoryview(self.data).cast("I")
        self.addCleanup(self.plane.release)
        self.frames = pet.artwork({}, {})
        self.now = 0
        timer = patch.object(
            pet, "time", monotonic=lambda: self.now, sleep=self.advance, time=lambda: 100
        )
        timer.start()
        self.addCleanup(timer.stop)

    def advance(self, seconds):
        self.now += seconds
        self.assertLess(self.now, 20, "Synthetic foreground failed to exit")

    def test_mode_requires_exact_portrait_graphics_plane(self):
        var = struct.pack("<20I", *pet.MODE)
        fix = bytearray(96)
        fix[:10] = b"Virtual FB"
        struct.pack_into("<I", fix, 24, 2 * pet.LENGTH)
        struct.pack_into("<I", fix, 48, 1920)
        status = "G        0,0     480x640  AR24   N    N     0        0        0"
        self.assertTrue(pet.geometry(var, fix, status))
        for changed in (
            status.replace("AR24", "NV12"),
            status.replace("0,0", "0,1"),
            status.replace("N", "Y"),
            "",
        ):
            self.assertFalse(pet.geometry(var, fix, changed))
        self.assertFalse(pet.geometry(var[:32], fix, status))
        for field in (3, 4, 5, 6, 8, 17):
            wrong = bytearray(var)
            wrong[4 * field] ^= 1
            self.assertFalse(pet.geometry(wrong, fix, status))
        for field in (0, 24, 48):
            wrong = fix.copy()
            wrong[field : field + 4] = bytes(4)
            self.assertFalse(pet.geometry(var, wrong, status))

    @patch.object(pet, "_panel_flips_y", lambda: False)
    def test_all_skins_fit_transparent_patch_and_leave_second_page_alone(self):
        for side in ("left", "right"):
            for skin in range(6):
                for size in range(3):
                    frames = pet.artwork(dict(skin=skin, size=size, xp=160), dict(side=side, y=479))
                    self.assertEqual(len(frames), 2)
                    stamp = pet.Patch(self.plane, frames)
                    self.assertLessEqual(len(stamp.saved), 32 * 32)
                    for frame in frames:
                        stamp.draw(frame)
                        self.assertGreater(len(stamp.written), 100)
                        for idx, pixel in stamp.written.items():
                            x, pos = divmod(idx, pet.WIDTH)
                            self.assertTrue(6 <= x < 38 if side == "left" else 602 <= x < 634)
                            self.assertTrue(353 <= 479 - pos <= 385)
                            self.assertEqual(pixel >> 24, 255)
                            self.assertEqual(self.plane[idx], pixel)
                    stamp.restore()
                    self.assertTrue(self.data == self.initial)
        self.assertEqual(len(pet.artwork({"quiet": True}, {})), 1)
        self.assertEqual(len(pet.artwork({"rest": 101}, {})), 1)

    def test_occupied_alpha_or_invalid_offset_refused_before_first_write(self):
        index = next(iter(self.frames[0]))
        for value in (0x80000000, 0x10000):
            self.plane[index] = value
            with self.assertRaises(pet.Busy):
                pet.display(self.plane, self.frames, lambda _: True, 0.2)
            self.assertEqual(self.plane[index], value)
            self.plane[index] = 0x1234
            self.assertTrue(self.data == self.initial)
        for idx in (-1, pet.LENGTH // 4):
            with self.assertRaises(ValueError):
                pet.Patch(self.plane, [{idx: 1}])

    def test_never_repaint_or_erase_another_writers_pixel(self):
        stamp = pet.Patch(self.plane, self.frames)
        stamp.draw(self.frames[0])
        idx = next(iter(stamp.written))
        self.plane[idx] = 0xFEDCBA98
        with self.assertRaises(pet.Busy):
            stamp.draw(self.frames[1])
        self.assertEqual(stamp.restore(), len(self.frames[0]) - 1)
        self.assertEqual(self.plane[idx], 0xFEDCBA98)
        self.plane[idx] = 0x1234
        self.assertTrue(self.data == self.initial)

    def test_probe_blinks_then_restores_all_original_words(self):
        history = []
        pet.display(self.plane, self.frames, lambda _: True, 5, lambda *args: history.append(args))
        self.assertEqual([x[0] for x in history], ["draw", "draw", "draw", "restore"])
        self.assertEqual(history[-1], ("restore", len(self.frames[0]), "verified", True))
        self.assertTrue(self.data == self.initial)

    def test_complete_follow_lifecycle_maps_only_first_page(self):
        # The worker waits for the signed-out desktop, validates the owner,
        # then stops when the opt-in disappears. No host device is opened.
        fd = Mock(O_DIRECTORY=1, O_RDONLY=0, O_RDWR=2, O_NOFOLLOW=4, O_CLOEXEC=8)
        fd.open.side_effect = [11, 12]
        fd.fstat.side_effect = [
            SimpleNamespace(st_uid=0, st_mode=0o700),
            SimpleNamespace(st_mode=stat.S_IFCHR, st_rdev=0),
        ]
        fd.major.return_value = 29
        fd.minor.return_value = 0
        plane = Mock(MAP_SHARED=1, PROT_READ=2, PROT_WRITE=4)
        plane.mmap.return_value = nullcontext(self.data)
        config = {"exclusive": True}
        observed = []

        def enabled():
            if self.now < 1:
                return config
            observed.append(self.data != self.initial)
            return None

        with (
            patch.dict(sys.modules, {"fcntl": Mock(LOCK_NB=1, LOCK_EX=2)}),
            patch.object(pet, "os", fd),
            patch.object(pet, "signal"),
            patch.object(pet, "mmap", plane),
            patch.object(pet, "present", return_value=True),
            patch.object(pet, "owner", side_effect=[None, (42, "123456")]),
            patch.object(pet, "enabled", side_effect=enabled),
            patch.object(pet, "_settings", return_value={}),
            patch.object(pet, "compatible", return_value=True),
        ):
            pet.run("settings")
        self.assertEqual(observed, [True])
        self.assertEqual([c.args[0] for c in fd.open.call_args_list], [pet.STATE, pet.FB])
        self.assertEqual([c.args[0] for c in fd.close.call_args_list], [12, 11])
        plane.mmap.assert_called_once_with(12, pet.LENGTH, flags=1, prot=6)
        self.assertTrue(self.data == self.initial)

    def test_owner_changed_before_settle_or_disabled_during_display(self):
        with self.assertRaises(pet.Busy):
            pet.display(self.plane, self.frames, Mock(side_effect=[True, False]), 0.2)
        history = []
        pet.display(
            self.plane,
            self.frames,
            lambda full: not (full and self.now > 1),
            4,
            lambda *args: history.append(args),
        )
        self.assertLess(self.now, 2)
        self.assertEqual([x[0] for x in history], ["draw", "restore"])
        self.assertTrue(self.data == self.initial)

    def test_failure_after_drawing_unwinds(self):
        def report(event, *_):
            if event == "draw":
                self.assertFalse(self.data == self.initial)
                raise OSError("probe output was closed")

        with self.assertRaises(OSError):
            pet.display(self.plane, self.frames, lambda _: True, 0.5, report)
        self.assertTrue(self.data == self.initial)

    def test_failed_second_frame_write_retains_ownership_of_old_word(self):
        class Words(dict):
            def __setitem__(self, index, value):
                if value == 0xFFAABBCC:
                    raise OSError("mock write error")
                super().__setitem__(index, value)

        words = Words({0: 123, 1: 456})
        frames = [{0: 0xFFCC00FF, 1: 0xFF00AA22}, {0: 0xFFDD44EE, 1: 0xFFAABBCC}]
        stamp = pet.Patch(words, frames)
        stamp.draw(frames[0])
        with self.assertRaises(OSError):
            stamp.draw(frames[1])
        self.assertEqual(stamp.restore(), 2)
        self.assertEqual(words, {0: 123, 1: 456})


class Foreground(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # A runner's TEMP can use a junction or a Windows short path.
        # The fixture must start with a canonical root, like /maixapp/apps.
        self.root = Path(tmp.name).resolve(strict=True)
        for field, path in (
            ("STATE", self.root),
            ("NEXT", self.root / "run_app.txt"),
            ("APPS", self.root / "apps"),
            ("UI", self.root / "ui"),
        ):
            guard = patch.object(pet, field, path)
            guard.start()
            self.addCleanup(guard.stop)
        self.proc = self.root / "42"
        self.proc.mkdir()
        (self.proc / "stat").write_text("42 (my ) app) S " + "0 " * 18 + "123456 0 0")

    def test_must_opt_in_independently_and_respect_snooze(self):
        for cfg in (
            {},
            {"exclusive": 1},
            {"overlay": True},
            {"exclusive": "yes"},
            {"exclusive": True, "until": 10**11},
        ):
            with patch.object(pet, "_settings", return_value=cfg):
                self.assertIsNone(pet.enabled())
        cfg = {"exclusive": True, "overlay": False, "visible": False}
        with patch.object(pet, "_settings", return_value=cfg):
            self.assertEqual(pet.enabled(), cfg)

    def test_launch_validates_target_and_ticket_before_spawning(self):
        with (
            patch.object(pet, "enabled", return_value={"exclusive": True}),
            patch.object(pet, "_ticket", return_value=False) as ticket,
            patch("subprocess.Popen") as spawn,
        ):
            for app in (
                None,
                "",
                "launcher",
                "minicpm_go",
                "pinea_desk",
                "@stock",
                "bad/a",
                "../apps",
                "app;arg",
                "x" * 65,
            ):
                self.assertFalse(pet.launch(app))
            ticket.assert_not_called()
            self.assertFalse(pet.launch("settings"))
            spawn.assert_not_called()
            ticket.return_value = "settings"
            self.assertTrue(pet.launch("settings"))
            self.assertEqual(spawn.call_args.args[0][-2:], ["--follow", "settings"])
            self.assertTrue(spawn.call_args.kwargs["start_new_session"])
            self.assertTrue(spawn.call_args.kwargs["close_fds"])
            self.assertFalse(spawn.call_args.kwargs.get("shell"))
        with self.assertRaises(ValueError):
            pet.run("pinea_desk", 9)
        with self.assertRaises(ValueError):
            pet.run("pinea_desk")

    def create_ticket(self, app="settings", entry=None):
        path = pet.APPS / app / (entry or app)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return (path.as_posix() + "\n" + app + "\n\n").encode()

    def test_ticket_is_bounded_and_root_owned(self):
        ticket = self.create_ticket()
        fake = Mock(O_RDONLY=0, O_NONBLOCK=1, O_NOFOLLOW=2, O_CLOEXEC=4)
        fake.open.return_value = 7
        fake.read.return_value = ticket
        info = SimpleNamespace(
            st_uid=0,
            st_gid=0,
            st_nlink=1,
            st_mode=stat.S_IFREG,
            st_dev=1,
            st_ino=2,
            st_size=len(ticket),
            st_mtime_ns=3,
            st_ctime_ns=4,
        )
        fake.fstat.return_value = info
        with patch.object(pet, "os", fake):
            self.assertEqual(pet._ticket(), "settings")
            info.st_nlink = 2
            self.assertIsNone(pet._ticket())
            info.st_nlink = 1
            info.st_size = 513
            self.assertIsNone(pet._ticket())
            info.st_size = len(ticket)
            info.st_uid = 1000
            self.assertIsNone(pet._ticket())
            self.assertEqual(fake.close.call_count, 4)

    def test_ticket_rejects_extra_commands_wrong_app_and_missing_entry(self):
        ticket = self.create_ticket("benchmark", "main.py")
        self.assertEqual(pet._ticket_target(ticket), "benchmark")
        self.assertEqual(pet._ticket_target(self.create_ticket("imu_ahrs", "main.sh")), "imu_ahrs")
        for data in (
            b"",
            ticket[:-1],
            b"/bin/sh " + ticket,
            ticket + b"x\n",
            ticket.replace(b"\n\n", b"\narg\n"),
            ticket.replace(b"main.py", b"../benchmark/main.py"),
            ticket.replace(b"main.py", b"main.sh"),
            ticket.replace(b"main.py", b"user/file.py"),
            ticket.replace(b"\nbenchmark", b"\nsettings"),
            ticket.replace(b"\nbenchmark", b"\n\xff"),
        ):
            self.assertIsNone(pet._ticket_target(data))

    def test_go_requires_closed_allowlist_unchanged_registry_and_ticket(self):
        target = dict(id="benchmark", name="Benchmark")
        index = {"benchmark": target}
        with (
            patch.object(pet, "enabled", return_value=None) as active,
            patch.object(pet, "_ticket", return_value="benchmark") as ticket,
            patch.object(registry, "list_apps", return_value=[target]) as apps,
            patch("subprocess.Popen") as spawn,
        ):
            self.assertFalse(pet.launch_go(index))
            ticket.assert_not_called()
            active.return_value = {"exclusive": True}
            self.assertFalse(pet.launch_go({}))
            unexpected = dict(id="not_allowed", name="Other")
            apps.return_value = [unexpected]
            ticket.return_value = unexpected["id"]
            self.assertFalse(pet.launch_go({unexpected["id"]: unexpected}))
            ticket.return_value = "benchmark"
            self.assertFalse(pet.launch_go(index))
            apps.return_value = [dict(target, name="Changed")]
            self.assertFalse(pet.launch_go(index))
            apps.return_value = [target]
            ticket.side_effect = ["benchmark", "settings"]
            self.assertFalse(pet.launch_go(index))
            spawn.assert_not_called()
            ticket.side_effect = None
            self.assertTrue(pet.launch_go(index))
            self.assertEqual(spawn.call_count, 1)
            self.assertEqual(spawn.call_args.args[0][-2:], ["--follow", "benchmark"])
            self.assertIn("--go", spawn.call_args.args[0])

    def test_temporary_gesture_owner_requires_exact_trusted_systemd_job(self):
        helper = self.root / "43"
        helper.mkdir()
        (helper / "stat").write_text("43 (python3) S " + "0 " * 18 + "8888 0 0")
        status = "PPid:\t1\nUid:\t0\t0\t0\t0\n"
        (helper / "status").write_text(status)
        group = "0::/system.slice/minicpm-go-gesture.service\n"
        (helper / "cgroup").write_text(group)
        folder = pet.APPS / "minicpm_go"
        folder.mkdir(parents=True)
        pins = {}
        for name in pet.GESTURE_FILES:
            (folder / name).write_bytes(name.encode())
            pins[name] = (hashlib.sha256(name.encode()).hexdigest(),)
        pins["observe.py"] += (hashlib.sha256(b"old observer").hexdigest(),)
        cmd = (
            b"/usr/local/bin/python3\0-I\0-B\0"
            + os.fsencode(folder / "gesture_runner.py")
            + b'\0{"target": "benchmark", "actions": [[58, 448], [24, 24]]}\0'
        )
        (helper / "cmdline").write_bytes(cmd)
        token = (42, "123456")
        with (
            patch.object(pet, "GESTURE_FILES", pins),
            patch.object(pet, "_trusted", return_value=True) as trusted,
            patch.object(pet, "_contact_owner", return_value=True),
            patch.object(pet, "identity", side_effect=lambda pid, *_: token if pid == 42 else None),
            patch.object(os.path, "samefile", return_value=True) as interpreter,
        ):

            def current():
                return pet.owner("benchmark", self.root, via_go=True)

            self.assertIsNone(pet.owner("benchmark", self.root))
            self.assertEqual(current(), token)
            self.assertIsNone(pet.owner("imu_ahrs", self.root, via_go=True))
            for bad in (status.replace("1", "7"), status.replace("0", "1000")):
                (helper / "status").write_text(bad)
                self.assertIsNone(current())
            (helper / "status").write_text(status)
            (helper / "cgroup").write_text(group.replace("system.slice", "user.slice"))
            self.assertIsNone(current())
            (helper / "cgroup").write_text(
                "2:name=systemd:/system.slice/minicpm-go-gesture.service\n"
            )
            self.assertEqual(current(), token)
            (helper / "cmdline").write_bytes(cmd.replace(b"gesture_runner", b"external"))
            self.assertIsNone(current())
            (helper / "cmdline").write_bytes(cmd)
            interpreter.return_value = False
            self.assertIsNone(current())
            interpreter.return_value = True
            trusted.return_value = False
            self.assertIsNone(current())
            trusted.return_value = True
            (folder / "observe.py").write_bytes(b"old observer")
            self.assertEqual(current(), token)
            (folder / "observe.py").write_bytes(b"edited observer")
            self.assertIsNone(current())
            (folder / "observe.py").write_bytes(b"observe.py")
            (folder / "gestures.py").write_bytes(b"unexpected")
            self.assertIsNone(current())
            (folder / "gestures.py").write_bytes(b"gestures.py")
            (self.root / "44").mkdir()
            self.assertIsNone(current())

    def test_local_runner_hashes_and_id_allowlist_when_sibling_is_available(self):
        import runpy

        root = Path(__file__).resolve().parents[2]
        # Keep the two flat board test bundles, and use the checkout's grouped agent locally.
        for project in (
            root.parent / "agent" / "MiniCPM_Go",
            root / "MiniCPM_Go",
            root / "projects" / "MiniCPM_Go",
        ):
            source = project / "app"
            if (source / "gesture_runner.py").is_file():
                resolve = lambda name: source / name
                break
            if (source / "automation").is_dir():
                source_path = runpy.run_path(str(project / "tools" / "layout.py"))["source_path"]
                resolve = lambda name: source_path(project, "app/" + name)
                break
        else:
            source = Path("/maixapp/apps/minicpm_go")
            if not (source / ".minicpm-go").is_file():
                self.skipTest("MiniCPM Go sources not available locally or installed on the board")
            resolve = lambda name: source / name
        self.assertTrue(
            {"gesture_runner.py", "gestures.py", "observe.py", "goal_operator.py"}
            <= set(pet.GESTURE_FILES)
        )
        for name, digests in pet.GESTURE_FILES.items():
            actual = hashlib.sha256(resolve(name).read_bytes()).hexdigest()
            if source == Path("/maixapp/apps/minicpm_go"):
                self.assertIn(actual, digests, name)
            else:
                self.assertEqual(actual, digests[0], name)
        import ast

        tree = ast.parse(resolve("gestures.py").read_text("utf8"))
        profiles = next(
            stmt.value
            for stmt in tree.body
            if isinstance(stmt, ast.Assign) and getattr(stmt.targets[0], "id", "") == "PROFILES"
        )
        self.assertEqual(pet.GESTURE_TARGETS, set(ast.literal_eval(profiles)))

    def test_only_verified_successful_go_client_may_follow(self):
        host = main.Host.__new__(main.Host)
        host.ending = False
        host.index = {}
        good = dict(
            app_id="minicpm_go", finished=True, ready=True, frames=1, parked=False, stopping=0
        )
        with (
            patch.object(pet, "launch_go") as follow,
            patch.object(main, "verified", return_value=True) as trusted,
        ):
            for values in (
                dict(app_id="benchmark"),
                dict(finished=False),
                dict(frames=0),
                dict(parked=True),
                dict(stopping=1),
                dict(ready=False),
            ):
                host._pet_checked = False
                host.current = SimpleNamespace(**{**good, **values})
                host.follow_once(host.current.app_id, host.current)
            host.current = SimpleNamespace(**good)
            host._pet_checked = False
            host.follow_once("minicpm_go", SimpleNamespace(**good))
            trusted.return_value = False
            host._pet_checked = False
            host.follow_once("minicpm_go", host.current)
            follow.assert_not_called()
            trusted.return_value = True
            host._pet_checked = False
            host.follow_once("minicpm_go", host.current)
            host.follow_once("minicpm_go", host.current)
            follow.assert_called_once_with(host.index)

    def test_hosted_go_exit_observes_one_new_request_and_leaves_it_untouched(self):
        data = self.create_ticket()
        for stale in (False, True):
            pet.NEXT.unlink(missing_ok=True)
            if stale:
                pet.NEXT.write_bytes(data)
            host = main.Host.__new__(main.Host)
            host.ending = False
            host.calibrate = host.card = host.prepare = host.render = host.reload_overlay = Mock(
                return_value=None
            )
            host.touch = Mock()
            host.touch.read.return_value = (0, 0, 0)
            host.app = Mock()
            host.app.need_exit.return_value = False
            host.period = 1 / 60
            host.apps = [dict(id="minicpm_go")]
            host.index = {"settings": dict(id="settings", name="Settings")}
            host.page = 0
            host.standby = Mock()
            client = SimpleNamespace(
                app_id="minicpm_go",
                ready=True,
                parked=False,
                frames=1,
                stopping=0,
                resumed=False,
                finished=True,
                quick_settings=False,
            )

            def step(*_):
                pet.NEXT.write_bytes(data)
                return False

            client.step = step
            host.standby.take.return_value = nullcontext(client)
            with (
                patch.object(main, "NEXT", pet.NEXT),
                patch.object(main, "verified", return_value=True),
                patch.object(main, "update_status"),
                patch.object(pet, "launch_go", side_effect=OSError) as launch,
            ):
                host.hosted(host.apps[0])
                self.assertTrue(host.ending)
                self.assertEqual(launch.call_count, int(not stale))
                self.assertEqual(pet.NEXT.read_bytes(), data)
                host.app.switch_app.assert_not_called()

    def test_expected_entry_and_sole_touch_owner_required(self):
        app = pet.APPS / "settings"
        with (
            patch.object(pet, "_trusted", return_value=True) as trusted,
            patch.object(pet, "_contact_owner", return_value=True) as contact,
            patch.object(os, "readlink", return_value=str(app / "settings")) as link,
        ):
            self.assertEqual(pet.owner("settings", self.root), (42, "123456"))
            self.assertIsNone(pet.owner("other", self.root))
            trusted.return_value = False
            self.assertIsNone(pet.owner("settings", self.root))
            trusted.return_value = True
            link.return_value = "/usr/local/bin/python3.11"
            command = self.proc / "cmdline"
            script = os.fsencode(pet.APPS / "pinea_desk" / "main.py")
            command.write_bytes(b"python3\0-I\0-B\0" + script + b"\0--home\0")
            self.assertEqual(pet.owner("pinea_desk", self.root), (42, "123456"))
            command.write_bytes(b"python3\0-c\0pass\0" + script + b"\0")
            self.assertIsNone(pet.owner("pinea_desk", self.root))
            link.return_value = str(app / "settings")
            (self.root / "43").mkdir()
            self.assertIsNone(pet.owner("settings", self.root))
            contact.return_value = False
            self.assertIsNone(pet.owner("settings", self.root))

    def test_only_known_settings_elf_may_be_root_group_writable(self):
        directory = pet.APPS / "settings"
        entry = directory / "settings"
        parent = SimpleNamespace(st_uid=0, st_mode=stat.S_IFDIR | 0o755)
        info = SimpleNamespace(
            st_uid=0,
            st_gid=0,
            st_mode=stat.S_IFREG | 0o775,
            st_dev=1,
            st_ino=2,
            st_size=4,
            st_mtime_ns=0,
            st_ctime_ns=3,
        )
        with (
            patch.object(
                Path,
                "stat",
                autospec=True,
                side_effect=lambda p: parent if p == directory else info,
            ),
            patch.object(Path, "resolve", autospec=True, side_effect=lambda p: p),
            patch.object(pet, "_pinned_settings", return_value=True) as pin,
        ):
            self.assertTrue(pet._trusted(entry, directory))
            pin.assert_called_once_with(entry, pet._key(info))
            self.assertFalse(pet._trusted(directory / "other", directory))
            info.st_gid = 7
            self.assertFalse(pet._trusted(entry, directory))
            info.st_gid = 0
            info.st_mode |= 0o002
            self.assertFalse(pet._trusted(entry, directory))
            info.st_mode = stat.S_IFREG | 0o755
            self.assertTrue(pet._trusted(entry, directory))
            parent.st_mode |= 0o020
            self.assertFalse(pet._trusted(entry, directory))

    def test_settings_hash_cached_until_metadata_changes(self):
        entry = self.root / "settings"
        entry.write_bytes(b"test ELF")
        pet._pinned_settings.cache_clear()
        self.addCleanup(pet._pinned_settings.cache_clear)
        # Windows Path.stat and os.fstat use different ctime semantics.
        with (
            patch.object(pet, "SETTINGS_SHA256", hashlib.sha256(b"test ELF").hexdigest()),
            patch.object(os, "fstat", side_effect=lambda _: entry.stat()),
        ):
            key = pet._key(entry.stat())
            self.assertTrue(pet._pinned_settings(entry, key))
            self.assertTrue(pet._pinned_settings(entry, key))
            self.assertEqual(pet._pinned_settings.cache_info().hits, 1)
            entry.write_bytes(b"changed ELF")
            self.assertFalse(pet._pinned_settings(entry, pet._key(entry.stat())))

    def test_stop_on_home_return_switch_or_pid_reuse(self):
        token = (42, "123456")
        with patch.object(pet, "identity", return_value=token) as identity:
            self.assertTrue(pet.present("settings", token))
            for flag in ("stock", "inflight", "run_app.txt"):
                (self.root / flag).touch()
                self.assertFalse(pet.present("settings", token))
                (self.root / flag).unlink()
            self.assertFalse(pet.present("pinea_desk", token))
            (self.root / "state").write_text("42 home\n")
            self.assertTrue(pet.present("pinea_desk", token))
            identity.return_value = (42, "999999")
            self.assertFalse(pet.present("settings", token))
            with patch.object(pet, "STOP", False):
                pet.interrupted()
                self.assertFalse(pet.present("settings", identity.return_value))


if __name__ == "__main__":
    unittest.main()
