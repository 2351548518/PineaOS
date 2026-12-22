"""Rebuild the private no-card validation kit and test it after extraction."""

from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED
import tempfile, sys, subprocess, json, hashlib, os, shutil

RECOVERY = Path(__file__).resolve().parents[1]
ROOT = RECOVERY.parent / "kernel"
DESKTOP = ROOT.parents[1] / "desktop/PineaDesk"
OUT = ROOT / "build" / "system27"
SOURCE = ROOT / "build/kernel27"
ARCHIVE = OUT / "PineaCAM-27-offline.zip"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sources():
    """The standalone recovery kit keeps its original tools/, docs/ and tests/ layout."""
    files = {"README.md": RECOVERY / "docs/offline_kit.md"}
    for base, names in (
        (
            RECOVERY,
            (
                "tools/check_recovery.py",
                "tools/restore_kernel.py",
                "tools/offline_recovery.sh",
                "docs/card_recovery.md",
                "tests/test_restore_kernel.py",
            ),
        ),
        (DESKTOP, ("native/event_loop.h", "tests/event_loop.c")),
        (
            ROOT,
            (
                "tools/kernel_audit.py",
                "docs/driver_compatibility.md",
                "tools/kernel_fetch.py",
                "tools/kernel_sources.py",
                "tools/kernel_effective.py",
                "tools/kernel_jammy.py",
                "tools/kernel_layout.c",
                "tools/kernel_native.sh",
                "tools/kernel_probe.py",
            ),
        ),
    ):
        for name in names:
            files[name] = base / name
    for path in files.values():
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("Invalid recovery source")
    return files


def contents():
    files = sources()

    def add(p):
        assert p.resolve(strict=True) == p and p.is_file()
        files[p.relative_to(ROOT).as_posix()] = p

    for name in ("source-index.json", "compatibility.json", "compatibility-pure.json"):
        add(SOURCE / name)
    for pattern in ("*140716*.tar.gz", "*.whl", "*.fragment", "hostdeps/*"):
        for p in SOURCE.glob(pattern):
            add(p)
    fw = OUT / "firmware"
    add(fw / "SHA256SUMS")
    for line in (fw / "SHA256SUMS").read_text().splitlines():
        h, name = line.split("  ")
        assert sha(fw / name) == h
        add(fw / name)
    for f in (OUT / "kbuild").rglob("*"):
        if f.is_file() and f.suffix in {".o", ".log", ".config"}:
            add(f)
    return files


def main():
    if not __debug__:
        raise SystemExit(2)
    files = contents()
    sums = {n: sha(p) for n, p in sorted(files.items())}
    with tempfile.TemporaryDirectory(dir=OUT) as tmp:
        d = Path(tmp)
        part = d / "archive.zip"
        with ZipFile(part, "x", compression=ZIP_DEFLATED, compresslevel=5) as z:
            for name, path in files.items():
                z.write(
                    path,
                    name,
                    compress_type=ZIP_STORED
                    if path.suffix in {".gz", ".whl", ".deb"}
                    else ZIP_DEFLATED,
                )
            z.writestr("SHA256.json", json.dumps(sums, sort_keys=True, indent=2))
        check = d / "check"
        with ZipFile(part) as z:
            z.extractall(check)
        result = subprocess.run(
            [sys.executable, "-IB", "tools/check_recovery.py", "--kconfig"],
            cwd=check,
            text=True,
            encoding="utf8",
            errors="replace",
            capture_output=True,
        )
        (OUT / "bundle-check.log").write_text(result.stdout + result.stderr, encoding="utf8")
        if result.returncode:
            print((result.stdout + result.stderr)[-1600:])
            raise SystemExit(result.returncode)
        print("PASS unpacked archive, offline recovery and Kconfig replay")
        os.replace(part, ARCHIVE)
    h = sha(ARCHIVE)
    ARCHIVE.with_suffix(".zip.sha256").write_text(h + "  " + ARCHIVE.name + "\n", encoding="ascii")
    print(len(files), ARCHIVE.stat().st_size, h)


if __name__ == "__main__":
    main()
