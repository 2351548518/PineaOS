"""Pure offline negative tests plus optional checks against the operator's local artifacts."""

from pathlib import Path
import hashlib
import gzip
import io
import tarfile
import tempfile
import zipfile
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import kernel_abi as abi
import kernel_check as check
import kernel_inputs as inputs


def pack(modules, imports=(), exports=(), depends=()):
    return {modules: {"imports": set(imports), "exports": set(exports), "depends": set(depends)}}


class TestKernel29(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        check.BASE.mkdir(exist_ok=True, parents=True)

    def test_export_table_requires_both_sources(self):
        line = b"0x00000000\tschedule\tvmlinux\tEXPORT_SYMBOL\n"
        table = b"ffffff8000000040 R __ksymtab_schedule\n"
        self.assertEqual({"schedule"}, abi.kernel_exports(line, table))
        with self.assertRaises(ValueError):
            abi.kernel_exports(line, table.replace(b"__ksymtab_", b""))
        with self.assertRaises(ValueError):
            abi.kernel_exports(line + line, table)
        with self.assertRaises(ValueError):
            abi.kernel_exports(line.replace(b"vmlinux", b"drivers/usb"), table)

    def test_driver_graph(self):
        modules = pack("gpu", ["schedule"], ["flip"]) | pack("display", ["flip"], depends=["gpu"])
        self.assertTrue(abi.resolve(modules, {"schedule"})["pass"])
        self.assertEqual(["schedule"], abi.resolve(modules, set())["missing"])
        self.assertEqual(["flip"], abi.resolve(modules, {"schedule", "flip"})["duplicate_exports"])
        modules["display"]["depends"].clear()
        result = abi.resolve(modules, {"schedule"})
        self.assertFalse(result["pass"])
        self.assertEqual(["gpu"], result["drivers"]["display"]["dependency_mismatch"])

    def test_probe_rejects_truncation_and_duplicates(self):
        text = b"".join(f"->PINEA_{name} 100 offset\n".encode() for name in abi.PROBES)
        self.assertEqual(len(abi.read_probes(text)), 8)
        for bad in (text + text, text.split(b"\n", 1)[1], b""):
            with self.assertRaises(ValueError):
                abi.read_probes(bad)

    def test_configuration_bound_to_image_and_symbols(self):
        config = b"CONFIG_CGROUP_PIDS=y\n"
        parts = {
            "Image": b"IKCFG_ST" + gzip.compress(config) + b"IKCFG_ED",
            "pids.config": config,
            "System.map": b"ffffff8000000040 D pids_cgrp_subsys\n",
        }
        self.assertEqual(["pids_cgrp_subsys"], check.embedded("pids", parts))
        parts["pids.config"] = b"# CONFIG_CGROUP_PIDS is not set\n"
        with self.assertRaises(ValueError):
            check.embedded("pids", parts)
        parts["pids.config"] = config
        parts["System.map"] += b"ffffff8000000050 D memory_cgrp_subsys\n"
        with self.assertRaises(ValueError):
            check.embedded("pids", parts)

    def test_artifact_tampering(self):
        payload = {k: b"test" for k in check.PAYLOAD}
        payload["Image"] = bytes(56) + b"ARM\x64" + b"Linux version 4.19.125 (synthetic)"
        expected = b"".join(
            f"{hashlib.sha256(v).hexdigest()}  {k}\n".encode() for k, v in payload.items()
        )
        payload["SHA256SUMS"] = expected
        self.assertEqual(set(check.validate(payload)), check.PAYLOAD)
        payload["Image"] += b"\0"
        with self.assertRaises(ValueError):
            check.validate(payload)

    def test_disallow_tar_symlink_and_traversal(self):
        with tempfile.TemporaryDirectory(dir=check.BASE) as tmp:
            path = Path(tmp) / "test.raw"
            for name in ("../Image", "Image"):
                with tarfile.open(path, "w") as tf:
                    item = tarfile.TarInfo(name)
                    if name == "Image":
                        item.type = tarfile.SYMTYPE
                        item.linkname = "outside"
                    tf.addfile(item)
                with path.open("ab") as f:
                    f.truncate(128 * 1024**2)
                with self.assertRaisesRegex(ValueError, "Invalid or duplicate output member"):
                    check.check_archive(path)

    def test_package_rejects_changed_payload_and_extra_member(self):
        import kernel_bundle as bundle

        with tempfile.TemporaryDirectory(dir=check.BASE) as tmp:
            path = Path(tmp) / "test.zip"
            for extra in (False, True):
                with zipfile.ZipFile(path, "w") as tf:
                    tf.writestr("payload", b"OK" if extra else b"edited")
                    tf.writestr("SHA256SUMS", hashlib.sha256(b"OK").hexdigest() + "  payload\n")
                    if extra:
                        tf.writestr("unlisted", b"")
                with self.assertRaises(ValueError):
                    bundle.verify_zip(path)

    def test_stub_has_no_init_or_payload(self):
        from kernel_vm import Cpio

        stub = io.BytesIO()
        Cpio(stub).end()
        data = stub.getvalue()
        self.assertEqual(512, len(data))
        self.assertEqual(b"070701", data[:6])
        self.assertEqual(b"TRAILER!!!", data[110:120])
        self.assertFalse(any(data[120:]))

    def test_no_network_default(self):
        with self.assertRaises(FileNotFoundError):
            inputs.obtain(
                ["https://example.invalid/"],
                inputs.BASE / "no-kernel29-input-here",
                "0" * 64,
                offline=True,
            )
        with self.assertRaises(ValueError):
            inputs.obtain([], inputs.BASE.parent / "other", "0" * 64, offline=True)

    @unittest.skipUnless((abi.BUILD / "system27/firmware/soc/ko").exists(), "No local board backup")
    def test_reference_driver_inventory(self):
        modules = abi.parse_modules()
        details = abi.resolve(modules, set())
        self.assertEqual(28, len(modules))
        self.assertEqual(2072, details["required_references"])
        self.assertEqual(565, details["unique_kernel_references"])
        self.assertEqual(177, details["unique_peer_references"])
        self.assertEqual(
            {"ax_vin_kernel_ext_handle"},
            modules["ax_mipi_switch"]["imports"] & modules["ax_proton"]["exports"],
        )

    @unittest.skipUnless(
        (check.BASE / "pids.json").exists(), "No successful offline PIDs build yet"
    )
    def test_real_build(self):
        result = check.report("pids")
        self.assertTrue(result["linked"])
        self.assertFalse(result["flash_approved"])
        self.assertFalse(result["boot_tested"])
        self.assertEqual({"GROUP", "CSS"}, set(result["configs"]["pids"]["changed_layout"]))
        self.assertEqual([], result["symbol_check"]["missing"])
        self.assertEqual([], result["symbol_check"]["duplicate_exports"])


if __name__ == "__main__":
    unittest.main()
