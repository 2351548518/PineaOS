"""All writes target a temporary mock tree. No real Maix SDK is imported."""

from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

BASE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(BASE / "app"), str(BASE.parents[1] / "desktop/PineaDesk" / "app")]
import settings_adapter as mod

OK = ("settings_result", "ok")
FAIL = ("settings_result", "error")
SAMPLE = (
    b"# Mock values only\r\nmaix_language_locale=zh\r\n"
    b"maix_audio_input_volume=45\nmaix_audio_output_volume=25\n"
    b"maix_other_keep=untouched"
)


class SettingsTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.config = self.root / "configs"
        self.config.write_bytes(SAMPLE)
        self.cfg = Mock(side_effect=self.read_public)
        self.zone = Mock(return_value="Asia/Tokyo")
        sdk = SimpleNamespace(
            app=SimpleNamespace(get_sys_config_kv=self.cfg),
            time=SimpleNamespace(timezone=self.zone),
        )
        stack.enter_context(patch.dict(sys.modules, {"maix": sdk}))
        for key, value in [
            ("ROOT", self.root),
            ("CONFIG", self.config),
            ("ZONES", self.root / "zone.tab"),
        ]:
            stack.enter_context(patch.object(mod, key, value))
        if os.name == "nt":
            # NT cannot rename over an open file. Only emulate that operation on Windows.
            # Linux runs the real flock + atomic replacement + inode checks.
            stack.enter_context(patch.object(os, "geteuid", return_value=0, create=True))
            stack.enter_context(patch.object(os, "O_NOFOLLOW", 0, create=True))
            stack.enter_context(patch.object(mod, "_lock"))
            stack.enter_context(
                patch.object(
                    mod,
                    "_trusted",
                    lambda p, directory=False: p.is_dir() if directory else p.is_file(),
                )
            )
            replace = os.replace
            matches = mod._matches
            identity = mod._identity
            replaced = set()
            aliases = {}
            current = [identity(self.config.stat())]

            def nt_replace(src, dst):
                if dst != self.config:
                    return replace(src, dst)
                dst.write_bytes(src.read_bytes())
                replaced.add(src)
                current[0] = identity(src.stat())
                aliases[dst.stat().st_ino] = current[0]

            def nt_matches(path, f, raw):
                if (
                    getattr(f, "name", None)
                    and isinstance(f.name, str)
                    and Path(f.name) in replaced
                ):
                    return path.read_bytes() == raw
                return matches(path, f, raw)

            stack.enter_context(patch.object(os, "replace", nt_replace))
            stack.enter_context(
                patch.object(mod, "_identity", lambda s: aliases.get(s.st_ino, identity(s)))
            )
            stack.enter_context(patch.object(mod, "_matches", nt_matches))
        self.ad = mod.SettingsAdapter()

    def read_public(self, group, key, default, cache):
        self.assertFalse(cache)
        self.assertIn((group, key), mod.PREFS.values())
        wanted = ("maix_%s_%s" % (group, key)).encode("ascii")
        for line in self.config.read_bytes().splitlines():
            if line.startswith(wanted + b"="):
                return line.split(b"=", 1)[1].decode("ascii")
        return default

    def apply(self, item):
        return self.ad.request("settings_set", item)

    def test_only_known_settings_and_observed_values(self):
        self.assertEqual(self.apply("speaker:9"), FAIL)
        self.assertEqual(self.ad.request("settings", "sound"), ("settings", "speaker=25|mic=45"))
        for item in (
            "wifi:1",
            "usb:hid",
            "mic:101",
            "speaker:-1",
            "speaker:01",
            "speaker:5\n",
            "speaker:5|field",
            "speaker:5\x00",
            "speaker:٥",
            "mic:" + "1" * 2048,
        ):
            self.assertEqual(self.apply(item), FAIL)
        self.assertEqual(self.ad.request("settings", "locale"), ("settings", "locale=zh"))
        self.assertEqual(self.apply("locale:xx"), FAIL)
        self.assertEqual(self.apply("locale:zh|extra"), FAIL)
        self.assertEqual(self.config.read_bytes(), SAMPLE)

    def test_change_only_requested_key_and_preserve_permissions(self):
        mode = self.config.stat().st_mode
        for page, item, old, new in (
            ("sound", "mic:0", b"=45\n", b"=0\n"),
            ("sound", "speaker:100", b"=25\n", b"=100\n"),
            ("locale", "locale:zh-tw", b"=zh\r\n", b"=zh-tw\r\n"),
        ):
            self.config.write_bytes(SAMPLE)
            self.ad.request("settings", page)
            self.assertEqual(self.apply(item), OK)
            self.assertEqual(self.config.read_bytes(), SAMPLE.replace(old, new))
            self.assertEqual(self.config.stat().st_mode, mode)
        if os.name != "nt":
            self.assertEqual(list(self.root.iterdir()), [self.config])

    def test_refuse_stale_hardlink_unknown_and_duplicate_config(self):
        self.ad.request("settings", "sound")
        for data in (
            SAMPLE.replace(b"=25", b"=35"),
            SAMPLE + b"\nUNKNOWN",
            SAMPLE + b"\nmaix_audio_output_volume=25",
            SAMPLE + b"\x00",
        ):
            self.config.write_bytes(data)
            self.assertEqual(self.apply("speaker:35"), FAIL)
            self.assertEqual(self.config.read_bytes(), data)
        self.config.write_bytes(SAMPLE)
        (self.root / "alias").hardlink_to(self.config)
        self.assertEqual(self.apply("mic:55"), FAIL)
        self.assertEqual(self.config.read_bytes(), SAMPLE)

    def test_readback_mismatch_and_exception_restore_original(self):
        self.ad.request("settings", "locale")
        for bad in (lambda *args: "zh", RuntimeError("mock readback failure")):
            self.cfg.side_effect = bad
            self.assertEqual(self.apply("locale:ja"), FAIL)
            self.assertEqual(self.config.read_bytes(), SAMPLE)
        if os.name != "nt":
            self.assertEqual(list(self.root.iterdir()), [self.config])

    def test_refuse_concurrent_change(self):
        self.ad.request("settings", "locale")
        changed = SAMPLE.replace(b"untouched", b"elsewhere")
        with patch.object(os, "fsync", side_effect=lambda _: self.config.write_bytes(changed)):
            self.assertEqual(self.apply("locale:en"), FAIL)
        self.assertEqual(self.config.read_bytes(), changed)

    def test_symlink_busy_lock_and_unavailable_storage(self):
        self.ad.request("settings", "sound")
        with patch.object(Path, "lstat", return_value=SimpleNamespace(st_mode=mod.stat.S_IFLNK)):
            self.assertEqual(self.apply("speaker:60"), FAIL)
        with patch.object(mod, "_lock", side_effect=BlockingIOError()):
            self.assertEqual(self.apply("speaker:60"), FAIL)
        with patch.object(os, "fsync", side_effect=OSError()):
            self.assertEqual(self.apply("speaker:60"), FAIL)
        self.assertEqual(self.config.read_bytes(), SAMPLE)
        self.assertEqual(list(self.root.iterdir()), [self.config])

    def test_do_not_rollback_over_an_external_edit(self):
        self.ad.request("settings", "sound")
        changed = SAMPLE.replace(b"untouched", b"newer")
        self.cfg.side_effect = lambda *args: self.config.write_bytes(changed)
        self.assertEqual(self.apply("mic:75"), FAIL)
        self.assertEqual(self.config.read_bytes(), changed)

    def test_boot_allowlist_and_disable(self):
        base = self.root / "apps"
        app = base / "sample"
        app.mkdir(parents=True)
        (app / "main.py").touch()
        (base / "app.info").write_text(
            "[sample]\nname=Demo\nexec=main.py\n[bogus]\nexec=../../unsafe\n", "utf8"
        )
        self.assertEqual(mod._apps(self.root), [("sample", "Demo")])
        self.assertEqual(self.apply("boot:bogus"), FAIL)
        self.assertEqual(self.apply("boot:../x"), FAIL)
        self.assertEqual(self.apply("boot:sample"), OK)
        self.assertEqual(self.ad.request("settings", "boot"), ("settings", "boot=sample"))
        self.assertEqual(self.apply("boot:"), OK)
        self.assertEqual((self.root / "auto_start.txt").read_bytes(), b"")
        for entry in (
            "[sample]\nexec=main.py\n[sample]\nexec=main.py\n",
            "[sample]\nexec=main.sh\nexec=main.py\n",
        ):
            (base / "app.info").write_text(entry, "utf8")
            self.assertEqual(self.apply("boot:sample"), FAIL)

    def test_timezone_readback_and_rollback(self):
        (self.root / "Asia").mkdir()
        (self.root / "Asia/Tokyo").touch()
        self.assertEqual(self.apply("timezone:../../tmp"), FAIL)
        self.zone.assert_not_called()
        with (
            patch.object(mod, "_zones", return_value=["Asia/Shanghai", "Asia/Tokyo"]),
            patch.object(os.path, "samefile", return_value=False),
        ):
            self.zone.side_effect = ["Asia/Shanghai", "Asia/Tokyo", "Asia/Tokyo", "Asia/Shanghai"]
            self.assertEqual(self.apply("timezone:Asia/Tokyo"), FAIL)
            self.zone.assert_called_with("Asia/Shanghai")

    def test_choices_and_control_character_filter(self):
        items = [(str(i), str(i)) for i in range(10)]
        self.assertEqual(mod._choice_page(items, 999)["id0"], "6")
        self.assertEqual(mod._choice_page(items, -1)["name0"], "0")
        self.assertEqual(mod._flat({"key": "one\n|k=v"}), ("settings", "key=onekv"))
        self.assertEqual(self.ad.request("settings", "../../../etc"), ("settings", "error=1"))

    def test_checked_usb_switch_and_isp(self):
        raw = (
            b"maix_usb_mode=device\nmaix_usb_ncm=0\nmaix_usb_rndis=1\n"
            b"maix_usb_uvc=0\nmaix_npu_ai_isp=1\nmaix_comm_method=none\nmaix_comm_uart_port=default\n"
        )
        self.config.write_bytes(raw)
        self.cfg.side_effect = lambda group, key, default, cache: dict(
            r.split("=", 1) for r in self.config.read_text("ascii").splitlines()
        ).get(f"maix_{group}_{key}", default)
        with patch.object(mod, "_remote_idle", return_value=False):
            self.ad.request("settings", "usb")
            self.assertEqual(self.apply("mode:host"), ("settings_result", "blocked"))
            self.assertEqual(self.config.read_bytes(), raw)
        with patch.object(mod, "_remote_idle", return_value=True):
            self.ad.request("settings", "usb")
            self.assertEqual(self.apply("rndis:0"), FAIL)
            self.assertEqual(self.apply("uvc:1"), OK)
            self.assertEqual(self.apply("hid_adb:1"), FAIL)
        self.ad.request("settings", "camera")
        self.assertEqual(self.apply("isp:0"), OK)
        self.ad.request("settings", "comm")
        with patch.object(mod, "_uart_supported", return_value=False):
            self.assertEqual(self.apply("port:uart0"), FAIL)
        with patch.object(mod, "_uart_supported", return_value=True):
            self.assertEqual(self.apply("port:uart3"), OK)
        self.assertIn(b"maix_comm_uart_port=uart3", self.config.read_bytes())

    def test_power_requests_are_guarded_and_one_shot(self):
        with (
            patch("subprocess.run", return_value=SimpleNamespace(returncode=0)) as command,
            patch.object(mod, "_remote_idle", return_value=False) as idle,
        ):
            self.ad.request("settings", "power")
            self.assertEqual(self.apply("power:reboot"), ("settings_result", "blocked"))
            command.assert_not_called()
            idle.return_value = True
            self.ad.request("settings", "power")
            self.assertEqual(self.apply("power:poweroff"), ("settings_result", "submitted"))
            self.assertEqual(self.apply("power:poweroff"), ("settings_result", "blocked"))
            command.assert_called_once()
            self.assertEqual(command.call_args.args[0][-1], "poweroff")

    def test_remote_guard_blocks_nonstandard_ssh_and_unknown_state(self):
        self.assertFalse(mod._remote_idle(self.root))
        head = "sl local_address rem_address st\n"
        (self.root / "tcp6").write_text(head)
        table = self.root / "tcp"
        table.write_text(head + "0: 00000000:1234 00000000:0000 0A\n")
        self.assertTrue(mod._remote_idle(self.root))
        table.write_text(table.read_text() + "1: 0200000A:1234 0500000A:2333 01\n")
        self.assertFalse(mod._remote_idle(self.root))

    def test_only_wifi_save_can_ignore_usb_ssh(self):
        sys.modules["maix"].sys = SimpleNamespace(ip_address=lambda: {"usb0": "192.0.2.1"})
        hdr = "sl local_address rem_address st\n"
        (self.root / "tcp6").write_text(hdr)
        table = self.root / "tcp"
        table.write_text(hdr + "0: 010200C0:0016 FFFFFFFF:ABCD 01\n")
        self.assertFalse(mod._remote_idle(self.root))
        self.assertTrue(mod._remote_idle(self.root, wifi_save=True))
        table.write_text(hdr + "0: 020200C0:0016 FFFFFFFF:ABCD 01\n")
        self.assertFalse(mod._remote_idle(self.root, wifi_save=True))

    def test_startup_profile_failure_rolls_back_and_preserves_other_files(self):
        (self.root / "wifi.sta").touch()
        name = self.root / "wifi.ssid"
        key = self.root / "wifi.pass"
        name.write_bytes(b"previous")
        key.write_bytes(b"before-test")
        native = mod._replace_locked

        def fake(path, f, before, after, guard=None):
            if path == name and after == b"new":
                raise OSError()
            if os.name == "nt":
                # NT does not allow an atomic rename over an open handle.
                path.write_bytes(after)
                return True
            return native(path, f, before, after, guard=guard)

        with (
            patch.object(mod, "BOOT", self.root),
            patch.object(mod, "_replace_locked", side_effect=fake),
            patch.object(mod, "_remote_idle", return_value=True) as idle,
        ):
            self.assertEqual(mod._wifi_startup("new", b"new-test", lambda: True), "savefail")
            self.assertEqual(name.read_bytes(), b"previous")
            self.assertEqual(key.read_bytes(), b"before-test")
            idle.return_value = False
            self.assertEqual(mod._wifi_startup("newer", b"new-test", lambda: True), "savefail")
            self.assertEqual(key.read_bytes(), b"before-test")
            idle.return_value = True
            self.assertEqual(mod._wifi_startup("newer", b"new-test", lambda: True), "saved")
            self.assertEqual(name.read_bytes(), b"newer")
            self.assertEqual(key.read_bytes(), b"new-test")
            self.assertEqual(self.config.read_bytes(), SAMPLE)

    def test_version_read_is_lazy_and_local_query_does_not_contact_pypi(self):
        import threading

        with (
            patch.object(mod, "_package_version", return_value="9.9.9") as latest,
            patch.object(threading.Thread, "start", lambda t: t.run()),
        ):
            self.assertIsNone(self.ad.read())
            latest.assert_not_called()
            self.assertIsNone(self.ad.request("version", "maixpy"))
            self.assertEqual(self.ad.read(), ("version", "9.9.9"))
            self.assertIsNone(self.ad.read())


if __name__ == "__main__":
    unittest.main()
