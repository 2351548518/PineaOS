"""Repository contracts shared by the SDK, desktop, services and agent."""

from pathlib import Path
import re
import subprocess
import tomllib
import unittest

ROOT = Path(__file__).resolve().parents[2]
GO = "agent/MiniCPM_Go"
SDK = ROOT / "frameworks/PineaSDK"


def read(name):
    return (ROOT / name).read_text(encoding="utf8")


def tracked():
    return set(
        subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().split("\0")[:-1]
    )


class Repository(unittest.TestCase):
    def test_application_registry(self):
        board = tomllib.loads(read("hardware/pineacam.toml"))["board"]
        catalog = read(GO + "/native/agent/context/board_catalog.hpp")
        block = catalog.split("Entry ports[] = {", 1)[1].split("};", 1)[0]
        ids = re.findall(r'\{\s*"([a-z0-9_]+)"\s*,\s*"[^"]+"\s*\}', block)
        folders = sorted(p.parent.name for p in (ROOT / "apps").glob("*/project.toml"))
        self.assertGreater(len(ids), 0)
        surfaces = ["go_desktop", "go_pet", "minicpm_go", "pinea_desk"]
        self.assertEqual(
            ids, sorted(folders + surfaces), "Update Agent catalog and app metadata together"
        )
        self.assertEqual(
            folders, sorted(p.parent.name for p in (ROOT / "apps").glob("*/Cargo.toml"))
        )
        packages = {p["name"] for p in tomllib.loads(read("Cargo.lock"))["package"]}
        for name in folders:
            app = ROOT / "apps" / name
            with self.subTest(app=name):
                project = tomllib.loads(read(app / "project.toml"))
                cargo = tomllib.loads(read(app / "Cargo.toml"))
                rust = project["rust"]
                self.assertEqual(project["project"]["id"], name)
                self.assertTrue(project["project"]["label"].strip())
                self.assertIn(cargo["package"]["name"], packages)
                self.assertTrue((app / rust["entry"]).is_file())
                self.assertEqual((app / rust["sdk"]).resolve(), SDK)
                self.assertEqual((app / cargo["dependencies"]["pinea-sdk"]["path"]).resolve(), SDK)
                self.assertEqual(rust.get("abi", board["sdk_abi"]), board["sdk_abi"])
                self.assertEqual(rust.get("target", board["target"]), board["target"])
                for item in rust.get("adapters", []):
                    self.assertTrue((app / item).is_file(), item)

    def test_service_sources(self):
        config = tomllib.loads(read("system/units.toml"))
        units = [name for group in config.values() for name in group.values()]
        self.assertEqual(len(set(units)), len(units))
        self.assertEqual(set(units), {n for n in tracked() if n.endswith((".service", ".socket"))})
        for item in units:
            self.assertIn("ListenStream=" if item.endswith(".socket") else "ExecStart=", read(item))
        self.assertIn("pineadesk-session", read(config["units"]["desktop"]))

    def test_public_tree(self):
        private = {s for s in read("assets/local.txt").splitlines() if s and not s.startswith("#")}
        files = tracked()
        self.assertFalse(private & files)
        ignored = subprocess.check_output(
            ["git", "check-ignore", "--no-index", "--stdin"],
            input=("\n".join(sorted(private)) + "\n").encode(),
            cwd=ROOT,
        ).decode()
        self.assertEqual(private, set(ignored.splitlines()))
        self.assertEqual(len(files), len({f.casefold() for f in files}), "Windows name collision")
        banned = {
            "local-only",
            "build",
            "output",
            "target",
            "node_modules",
            "_backups",
            "backups",
            "__pycache__",
            ".ssh",
            ".local",
            "reference",
        }
        for name in sorted(files):
            path = ROOT / name
            self.assertFalse(
                banned.intersection(Path(name.removeprefix("tools/build/")).parts), name
            )
            self.assertFalse(path.name.startswith(".env") and path.name != ".env.example", name)
            self.assertNotRegex(
                name.lower(),
                r"\.(?:pem|key|db|sqlite|log|jsonl|tar|zip|rgbz|wav|weights|so|exe|dll|pcm|deb|img)$",
            )
            self.assertLess(path.stat().st_size, 2 * 1024 * 1024, name)
            with path.open("rb") as f:
                self.assertFalse(f.read(4).startswith((b"\x7fELF", b"MZ", b"PK\x03\x04")), name)

    def test_local_config_does_not_leak(self):
        # Guard against accidental Windows paths, SSH host pins and embedded keys.
        forbidden = re.compile(
            rb"(?i)(?:[A-Z]:[\\/]+(?:Users|Hardware)[\\/]|"
            rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|"
            rb"(?:BOARD_PIN|HOST_KEY)\s*=\s*['\x22]SHA256:[a-z0-9+/]{30,}|"
            rb"(?<![\w-])(?:gh[pousr]_|github_pat_|sk-)[a-z0-9_-]{24,})"
        )
        for name in sorted(tracked()):
            data = (ROOT / name).read_bytes()
            if b"\0" not in data:
                self.assertFalse(forbidden.search(data), name)
