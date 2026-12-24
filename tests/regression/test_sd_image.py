"""Synthetic SD layouts only. Never enumerate devices or read a real card."""

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

TOOLS = Path(__file__).resolve().parents[2] / "tools/sd_image"


def module(name):
    spec = importlib.util.spec_from_file_location("sd_" + name, TOOLS / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    with patch.object(sys, "path", sys.path.copy()):
        spec.loader.exec_module(mod)
    return mod


image, factory, boot, kit = map(module, ("make_image", "factory", "first_boot", "package"))


class TempCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()


class Layout(TempCase):
    def setUp(self):
        super().setUp()
        self.source = self.tmp / "stock.img"
        self.header = bytearray(image.MIB)
        self.header[440:444] = b"test"
        self.header[450] = 12
        self.header[466] = 131
        self.header[510:512] = b"\x55\xaa"
        struct.pack_into("<II", self.header, 454, image.BOOT_LBA, image.BOOT_SIZE)
        struct.pack_into("<II", self.header, 470, image.ROOT_LBA, image.ROOT_SIZE)
        self.sb = bytearray(1024)
        self.sb[56:60] = b"\x53\xef\x01\0"
        self.assertEqual(image.IMAGE_SIZE, 11142168576)

    def make(self):
        # Substitute a short seek for the real ext4 offset. Keep the MBR fields unmodified.
        self.source.write_bytes(self.header + b"\0" * 1024 + self.sb)

    def layout(self, replay=False):
        self.make()
        with (
            patch.object(image, "MBR_CODE", hashlib.sha256(bytes(440)).hexdigest()),
            patch.object(image, "regular", return_value=image.IMAGE_SIZE),
            patch.object(Path, "open", return_value=ShortStream(self.source.read_bytes())),
            patch.object(image.os, "urandom", return_value=b"new!"),
        ):
            return image.layout(self.source, replay=replay)

    def test_new_mbr(self):
        result = self.layout()
        self.assertEqual(len(result), 512)
        self.assertEqual(result[440:444], b"new!")
        self.assertEqual(struct.unpack_from("<II", result, 470), (image.ROOT_LBA, image.ROOT_SIZE))
        self.assertEqual(result[510:], b"\x55\xaa")
        self.assertEqual(self.source.read_bytes()[440:444], b"test")

    def test_builder_matches_growth_contract(self):
        grow = module("grow_root")
        self.assertEqual(grow.BOOT_CODE, image.MBR_CODE)
        self.assertEqual(grow.START, image.ROOT_LBA)
        self.assertEqual(grow.INITIAL, image.ROOT_SIZE)
        self.assertEqual(grow.SECTOR, image.SECTOR)
        mbr = self.layout()
        with patch.object(grow, "BOOT_CODE", hashlib.sha256(bytes(440)).hexdigest()):
            old, new, updated = grow.plan(mbr.ljust(image.MIB, b"\0"), 32 * image.MIB)
        self.assertEqual(old, image.ROOT_SIZE)
        self.assertEqual(new + image.ROOT_LBA, 32 * image.MIB)
        self.assertEqual(updated[:474], mbr[:474])
        self.assertEqual(updated[478:], mbr[478:])

    def test_bad_layouts(self):
        for offset in (0, 450, 454, 466, 470, 477, 478, 510, 4096):
            with self.subTest(offset=offset):
                self.header[offset] ^= 1
                with self.assertRaises(ValueError):
                    self.layout()
                self.header[offset] ^= 1
        self.sb[96] = 4
        with self.assertRaisesRegex(ValueError, "journal"):
            self.layout()
        self.layout(replay=True)
        self.sb[58] = 2
        with self.assertRaisesRegex(ValueError, "shutdown"):
            self.layout(replay=True)

    def test_replay_targets_only_a_copy(self):
        self.make()
        orig = self.source.read_bytes()
        with patch.object(image, "IMAGE_SIZE", 1024):
            disks = image.build_disks(self.tmp, self.source, b"\0" * 512, True)
        self.assertEqual(disks, [self.tmp / "journal.raw", self.tmp / "release.img"])
        self.assertEqual(disks[0].read_bytes(), orig)
        disks[0].write_bytes(b"replay")
        self.assertEqual(self.source.read_bytes(), orig)

    def test_reject_existing_output_or_checksum(self):
        for suffix in ("", ".sha256"):
            out = self.tmp / ("a" + str(len(suffix)) + ".img")
            marker = Path(str(out) + suffix)
            marker.write_bytes(b"keep")
            with (
                patch.object(
                    sys, "argv", ["image", "--out", str(out), "--source", str(self.source)]
                ),
                patch.object(image, "prepare") as prep,
            ):
                with self.assertRaisesRegex(ValueError, "new .img"):
                    image.main()
                prep.assert_not_called()
            self.assertEqual(marker.read_bytes(), b"keep")

    def test_fail_closed_on_non_file_and_short_data(self):
        with self.assertRaises(ValueError):
            image.regular(self.tmp)
        self.source.write_bytes(b"\0" * 512)
        with self.assertRaisesRegex(ValueError, "MBR"):
            image.layout(self.source)


class ShortStream:
    def __init__(self, data):
        import io

        self.raw = io.BytesIO(data)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.raw.close()

    def read(self, n):
        return self.raw.read(n)

    def seek(self, n):
        if n != image.ROOT_LBA * image.SECTOR + 1024:
            raise ValueError("unexpected read")
        return self.raw.seek(image.MIB + 1024)


class Privacy(TempCase):
    def test_exclude_persistent_data(self):
        for path in (
            "etc/machine-id",
            "etc/ssh/ssh_host_ed25519_key",
            "etc/pinea-test-card",
            "etc/wpa_supplicant.conf",
            "etc/ssl/private/custom.pem",
            "etc/NetworkManager/system-connections/home",
            "opt/data/AXSyslog/private",
            "maixapp/apps/a/data/p.csv",
            "maixapp/apps/a/history/test",
            "usr/.ssh/id",
            "usr/x/../config",
            "etc/netplan/device.yaml",
            "usr/hidden.token",
            "etc/shadow-",
            "etc/systemd/system/multi-user.target.wants/sshd.service",
        ):
            with self.subTest(path=path):
                self.assertFalse(factory.allowed(path))
        for path in (
            "home",
            "root",
            "var/log",
            "boot",
            "var/lib/minicpm-go",
            "maixapp/share/picture",
            "var/lib/bluetooth",
        ):
            self.assertFalse(any(path == r or path.startswith(r + "/") for r in factory.TREES))
        self.assertIn("maix_wifi_passwd=\n", factory.CONFIG)
        self.assertIn("PasswordAuthentication no", factory.SSH)
        self.assertIn("ConditionPathExists=!/var/lib/pinea-sd/attempted", factory.UNIT)
        self.assertIn("Requires=pinea-grow-root.service", factory.UNIT)
        self.assertFalse(factory.allowed("etc/systemd/system/pinea-grow-root.service"))

    def test_accounts_cannot_smuggle_new_users(self):
        (self.tmp / "etc").mkdir()
        passwd = self.tmp / "etc/passwd"
        passwd.write_text(
            "root:unused:0:0:Private:/root:/bin/bash\nminicpm-go:x:100:100::/:/bin/false\n"
        )
        (self.tmp / "etc/group").write_text("audio:x:29:root,minicpm-go\n")
        with patch.object(factory, "SRC", self.tmp):
            self.assertEqual(
                factory.normal_accounts(),
                {"passwd": "root:x:0:0::/root:/bin/bash\n", "group": "audio:x:29:root\n"},
            )
            passwd.write_text("extra:x:1000:1000::/:/bin/bash\n")
            with self.assertRaises(ValueError):
                factory.normal_accounts()

    def test_only_public_key_without_comment(self):
        key = self.tmp / "key.pub"
        line = b"ssh-ed25519 " + base64.b64encode(b"\0\0\0\x0bssh-ed25519\0\0\0\x20" + bytes(32))
        key.write_bytes(line + b" private-comment\n")
        self.assertEqual(image.public_key(key), line + b"\n")
        for data in (b"PRIVATE", b"ssh-ed25519 AAAA", b"ssh-ed25519 !!!"):
            key.write_bytes(data)
            with self.assertRaises(ValueError):
                image.public_key(key)


class Provision(TempCase):
    def simulate(self, status, corrupt=False):
        pkg = self.tmp / "demo.pyz"
        pkg.write_bytes(b"demo")
        digest = hashlib.sha256(b"demo").hexdigest()
        with (
            patch.object(boot, "BOOT", self.tmp),
            patch.object(boot, "PACKAGE", pkg),
            patch.object(boot, "SHA256", "invalid" if corrupt else digest),
            patch.object(boot, "ready"),
            patch.object(boot, "run", return_value=status) as invoke,
        ):
            if "True Boot enabled: True" in status:
                boot.provision()
            else:
                with self.assertRaises(RuntimeError):
                    boot.provision()
            return [c.args[-1] for c in invoke.call_args_list]

    def test_verified_transition(self):
        self.assertEqual(
            self.simulate("Desktop ready: True Boot enabled: True"),
            ["install", "try", "enable", "status"],
        )

    def test_failure_restores_once(self):
        self.assertEqual(
            self.simulate("Desktop ready: False Boot enabled: True"),
            ["install", "try", "enable", "status", "restore"],
        )
        self.assertIn("rolled-back-after-status", (self.tmp / "PINEA.LOG").read_text())

    def test_corrupt_bundle_is_never_run(self):
        self.assertEqual(self.simulate("", corrupt=True), [])

    def test_profile_and_installer_consistency(self):
        self.assertEqual(boot.SHA256, image.PKG_SHA)
        self.assertEqual(boot.PACKAGE.name, factory.PKG)
        self.assertEqual(image.PACKAGE, factory.PKG)
        profile = json.loads((TOOLS / "inventory.json").read_bytes())
        self.assertTrue(
            {"accounts", "boot", "etc", "usr/local", "maixapp/apps", "root", "index"}
            <= profile.keys()
        )
        self.assertTrue(all(len(bytes.fromhex(d)) == 32 for d in profile.values()))

    def test_release_payload(self):
        out = kit.package(self.tmp / "one")
        other = kit.package(self.tmp / "two")
        self.assertEqual(out.read_bytes(), other.read_bytes())
        self.assertEqual(
            out.with_suffix(".zip.sha256").read_text().split()[0],
            hashlib.sha256(out.read_bytes()).hexdigest(),
        )
        with zipfile.ZipFile(out) as z:
            self.assertEqual(len(z.namelist()), 10)
            self.assertIn(kit.NAME + "/grow_root.py", z.namelist())
            self.assertIn(kit.NAME + "/pinea-grow-root.service", z.namelist())
            for name in z.namelist():
                self.assertIn(Path(name).suffix, {".py", ".md", ".sh", ".json", ".service"})
                z.read(name).decode("utf8")
        with self.assertRaises(FileExistsError):
            kit.package(out.parent)
