"""Exercise the SD Kit growth transaction using in-memory disks only."""

from contextlib import ExitStack, redirect_stdout
import hashlib
import importlib.util
import io
from pathlib import Path
import stat
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


TOOLS = Path(__file__).resolve().parents[2] / "tools/sd_image"
spec = importlib.util.spec_from_file_location("grow", TOOLS / "grow_root.py")
grow = importlib.util.module_from_spec(spec)
spec.loader.exec_module(grow)
# Synthetic boot code only. Keep the actual board digest pinned in the kit.
grow.BOOT_CODE = hashlib.sha256(bytes(440)).hexdigest()
TOTAL = 120797184
TARGET = TOTAL - grow.START


def header(size=grow.INITIAL):
    data = bytearray(1048576)
    data[440:444] = b"disk"
    data[446:478] = grow.ENTRIES
    data[510:512] = b"\x55\xaa"
    struct.pack_into("<I", data, grow.LENGTH, size)
    return bytes(data)


def superblock(size=grow.INITIAL):
    data = bytearray(1024)
    struct.pack_into("<I", data, 4, size // 8)
    struct.pack_into("<I", data, 24, 2)
    data[56:60] = b"\x53\xef\x01\0"
    struct.pack_into("<II", data, 92, 60, 706)
    data[104:120] = bytes(range(16))
    return data


class Geometry(unittest.TestCase):
    def test_only_length_changes_and_result_is_aligned(self):
        for sectors in (grow.START + grow.INITIAL, 32000003, TOTAL, 2**32):
            with self.subTest(sectors=sectors):
                old, new, mbr = grow.plan(header(), sectors)
                self.assertEqual(old, grow.INITIAL)
                self.assertEqual(mbr, header(new)[:512])
                self.assertLessEqual(0, sectors - grow.START - new)
                self.assertLess(sectors - grow.START - new, 8)
                self.assertEqual(new % 8, 0)
                self.assertEqual(grow.plan(header(new), sectors), (new, new, mbr))

    def test_unrecognised_or_unsafe_layouts(self):
        for offset in (0, 444, 446, 450, 454, 458, 466, 470, 474, 478, 509, 510, 512, 1048575):
            bad = bytearray(header())
            bad[offset] ^= 1
            with self.subTest(offset=offset), self.assertRaises(RuntimeError):
                grow.plan(bad, TOTAL)
        for n in (0, grow.START + grow.INITIAL - 1, 2**32 + 1):
            with self.assertRaises(RuntimeError):
                grow.plan(header(), n)
        with self.assertRaises(RuntimeError):
            grow.plan(header()[:512], TOTAL)

    def test_bad_or_oversized_ext4(self):
        self.assertEqual(grow.ext4(superblock(), grow.INITIAL)[0], 2686976)
        for offset in (24, 56, 58, 92, 96, 336, 404):
            sb = superblock()
            sb[offset] = 1 if offset in (24, 336, 404) else 0
            with self.subTest(offset=offset), self.assertRaises(RuntimeError):
                grow.ext4(sb, grow.INITIAL)
        for size in (grow.INITIAL - 8, grow.INITIAL + 8):
            with self.assertRaises(RuntimeError):
                grow.ext4(superblock(size), grow.INITIAL)

    def test_service_order(self):
        unit = (TOOLS / "pinea-grow-root.service").read_text()
        self.assertIn("Before=pinea-first-boot.service", unit)
        self.assertIn("ConditionPathExists=!/var/lib/pinea-sd/grow.done", unit)
        self.assertIn("grow_root.py --apply", unit)

    def test_invalid_writes_rejected_before_access(self):
        original = header()[:512]
        corrupt = bytearray(header(TARGET)[:512])
        corrupt[440] ^= 1
        with patch.object(grow.os, "open") as op:
            for unsafe in (original, header(grow.INITIAL - 8)[:512], corrupt, original[:-1]):
                with self.assertRaisesRegex(RuntimeError, "unsafe"):
                    grow.extend_table(original, unsafe)
            op.assert_not_called()


class DeviceGuards(unittest.TestCase):
    def test_mounted_sd_is_required(self):
        # The block nodes may exist even when the machine booted from another disk.
        root = "1 0 179:2 / / rw - ext4 /dev/root rw"
        fat = "2 1 179:1 / /boot rw - vfat /dev/mmcblk1p1 rw"
        nodes = {grow.ROOT: 2, Path("/dev/mmcblk1p1"): 1}
        mounts = {"/": 2, "/boot": 1}
        with (
            patch.object(Path, "read_text") as info,
            patch.object(Path, "exists", return_value=False) as marker,
            patch.object(
                Path, "stat", lambda p: SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=nodes[p])
            ),
            patch.object(grow.os, "stat", lambda p: SimpleNamespace(st_dev=mounts[p])),
        ):
            info.return_value = root + "\n" + fat
            grow.check_mounts()
            mounts["/"] = 5
            with self.assertRaisesRegex(RuntimeError, "mount"):
                grow.check_mounts()
            mounts["/"] = 2
            for wrong in (
                root.replace(" rw ", " ro "),
                root.replace("ext4", "ext3"),
                root.replace("/ /", "/sub /"),
            ):
                info.return_value = wrong + "\n" + fat
                with self.assertRaisesRegex(RuntimeError, "mount"):
                    grow.check_mounts()
            info.return_value = root + "\n" + fat
            marker.return_value = True
            with self.assertRaisesRegex(RuntimeError, "pending"):
                grow.check_mounts()

    def test_reject_non_sd_and_ambiguous_media(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(grow, "check_mounts"):
            base = Path(tmp) / "mmcblk1"
            for name in ("queue", "device", "mmcblk1p1", "mmcblk1p2", "mmcblk1p3"):
                (base / name).mkdir(parents=True)
            with patch.object(grow, "SYS", base):
                for device, ro, sector, message in (
                    ("MMC", 0, 512, "SD"),
                    ("SD", 1, 512, "read-only"),
                    ("SD", 0, 4096, "sector"),
                    ("SD", 0, 512, "partitions"),
                ):
                    (base / "device/type").write_text(device)
                    (base / "ro").write_text(str(ro))
                    (base / "queue/logical_block_size").write_text(str(sector))
                    with (
                        self.subTest(device=device, ro=ro, sector=sector),
                        self.assertRaisesRegex(RuntimeError, message),
                    ):
                        grow.card_size()


class Transaction(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        path = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.state = path / "state"
        self.state.mkdir()
        self.boot = path / "boot"
        self.boot.mkdir()
        self.disk = path / "disk"
        self.disk.write_bytes(header())
        self.visible = self.fs = grow.INITIAL
        self.uuid = "123"
        self.events = []
        self.stale = self.fail = False
        stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(
            patch.multiple(
                grow,
                STATE=self.state,
                BOOT=self.boot,
                CARD=self.disk,
                PARTX=path / "partx",
                RESIZE=path / "resize2fs",
                ROOT=path / "root",
                kernel_size=lambda: self.visible,
                card_size=lambda: TOTAL,
                read_fs=lambda n: (self.fs // 8, self.uuid),
            )
        )
        for tool in (grow.PARTX, grow.RESIZE):
            tool.touch(mode=0o755)
        stack.enter_context(patch.object(grow.subprocess, "run", self.command))
        # Windows has no pread/fsync(dir). All device I/O goes to a temporary file.
        stack.enter_context(patch.object(grow.os, "pread", lambda *args: bytes(512), create=True))
        stack.enter_context(patch.object(grow.os, "sync", lambda: None, create=True))
        stack.enter_context(patch.object(grow, "durable", lambda p, d: p.write_bytes(d)))
        stack.enter_context(patch.object(grow, "extend_table", self.write_mbr))

    def write_mbr(self, old, new):
        self.assertEqual((self.state / "mbr.before").read_bytes(), old)
        self.assertTrue((self.state / "grow.plan").is_file())
        self.assertEqual(old, self.disk.read_bytes()[:512])
        self.events.append("table")
        self.disk.write_bytes(new + bytes(1048576 - 512))

    def command(self, cmd, **kwargs):
        if cmd[0] == grow.PARTX:
            self.assertEqual(cmd[1:], ["--update", "--nr", "2", self.disk])
            self.events.append("refresh")
            if not self.stale:
                self.visible = TARGET
        else:
            self.assertEqual(cmd, [grow.RESIZE, grow.ROOT])
            self.assertEqual(self.visible, TARGET)
            self.events.append("ext4")
            if self.fail:
                raise subprocess.CalledProcessError(1, cmd)
            self.fs = TARGET

    def test_preview_and_idempotent_growth(self):
        grow.grow(False)
        self.assertFalse(self.events)
        self.assertFalse(list(self.state.iterdir()))
        grow.grow(True)
        self.assertEqual(self.events, ["table", "refresh", "ext4"])
        self.assertEqual(self.disk.read_bytes(), header(TARGET))
        self.assertEqual(
            (self.state / "grow.done").read_bytes(), (self.boot / "GROW.OK").read_bytes()
        )
        self.events.clear()
        grow.grow(True)
        self.assertFalse(self.events)

    def test_no_resize_until_kernel_agrees(self):
        self.stale = True
        with self.assertRaisesRegex(RuntimeError, "reboot"):
            grow.grow(True)
        self.assertEqual(self.events, ["table", "refresh"])
        self.assertFalse((self.state / "grow.done").exists())
        self.visible = TARGET
        grow.grow(True)
        self.assertEqual(self.events, ["table", "refresh", "ext4"])

    def test_retry_only_unfinished_step(self):
        self.fail = True
        with self.assertRaises(subprocess.CalledProcessError):
            grow.grow(True)
        self.assertFalse((self.state / "grow.done").exists())
        self.fail = False
        grow.grow(True)
        self.assertEqual(self.events, ["table", "refresh", "ext4", "ext4"])

    def test_no_plan_no_resume_and_no_shrink(self):
        self.disk.write_bytes(header(TARGET))
        self.visible = TARGET
        with self.assertRaisesRegex(RuntimeError, "no matching"):
            grow.grow(True)
        self.assertFalse(self.events)
        self.assertFalse((self.state / "grow.done").exists())

    def test_wrong_card_on_resume(self):
        self.stale = True
        with self.assertRaisesRegex(RuntimeError, "reboot"):
            grow.grow(True)
        self.visible = TARGET
        self.uuid = "456"
        with self.assertRaisesRegex(RuntimeError, "plan mismatch"):
            grow.grow(True)
        self.assertEqual(self.events, ["table", "refresh"])

    def test_tool_missing_or_gpt_backup_fails_before_write(self):
        with patch.object(grow.os, "pread", return_value=b""):
            with self.assertRaisesRegex(RuntimeError, "short"):
                grow.grow(True)
        with patch.object(grow.os, "pread", return_value=b"EFI PART" + bytes(504)):
            with self.assertRaisesRegex(RuntimeError, "GPT"):
                grow.grow(True)
        grow.RESIZE.unlink()
        with self.assertRaisesRegex(RuntimeError, "utilities"):
            grow.grow(True)
        self.assertFalse(self.events)

    def test_success_requires_superblock_readback(self):
        with patch.object(grow, "read_fs", return_value=(grow.INITIAL // 8, self.uuid)):
            with self.assertRaisesRegex(RuntimeError, "did not reach"):
                grow.grow(True)
        self.assertFalse((self.state / "grow.done").exists())
        self.assertFalse((self.boot / "GROW.OK").exists())
