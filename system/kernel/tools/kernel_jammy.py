"""Fetch verified ARM64 tools from the signed Ubuntu Ports archive. Never install."""

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kernel_fetch import BASE
from kernel_sources import put

URL = "https://ports.ubuntu.com/ubuntu-ports/"
ROOT = BASE / "hostdeps"
CACHE = BASE / "hostdeps-index"
SIGNER = "F6ECB3762474EDA9D21B7022871920D1991BC93C"
PACKAGES = {
    "flex",
    "bison",
    "m4",
    "libelf-dev",
    "libelf1",
    "libfl-dev",
    "libfl2",
    "zlib1g",
    "zlib1g-dev",
    "libsigsegv2",
}
INDEX = "main/binary-arm64/Packages.xz"


def fetch(path, local, limit, sha=None):
    if local.exists():
        if local.resolve() != local or local.stat().st_size > limit:
            raise ValueError("Unexpected cached input")
        data = local.read_bytes()
    else:
        with urlopen(URL + path, timeout=50) as stream:
            if not stream.geturl().startswith(URL) or stream.status != 200:
                raise ValueError("Unexpected origin")
            data = stream.read(limit + 1)
    if not data or len(data) > limit or (sha and hashlib.sha256(data).hexdigest() != sha):
        raise ValueError("Size or hash mismatch " + path)
    put(local, data)
    return data


def index(gpgv, suite):
    dst = CACHE / suite
    fetch("project/ubuntu-archive-keyring.gpg", CACHE / "archive.gpg", 65536)
    rel = "dists/" + suite + "/"
    fetch(rel + "InRelease", dst / "InRelease", 1024**2)
    signed = subprocess.run(
        [
            str(gpgv),
            "--homedir",
            ".",
            "--keyring",
            "../archive.gpg",
            "--status-fd",
            "2",
            "--output",
            "-",
            "InRelease",
        ],
        cwd=dst,
        capture_output=True,
        check=True,
    )
    signers = re.findall(rb"^\[GNUPG:\] VALIDSIG (\w+) ", signed.stderr, re.M)
    if signers != [SIGNER.encode()]:
        raise ValueError("Unexpected Ubuntu archive signing key")
    verified = signed.stdout.decode("utf8")
    if "Suite: " + suite + "\n" not in verified or "Origin: Ubuntu\n" not in verified:
        raise ValueError("Wrong Ubuntu suite")
    matches = re.findall(r"^ ([0-9a-f]{64}) +(\d+) " + re.escape(INDEX) + r"$", verified, re.M)
    ((digest, length),) = matches
    if int(length) > 16 * 1024**2:
        raise ValueError("Unexpected index size")
    blob = fetch(
        rel + "main/binary-arm64/by-hash/SHA256/" + digest, dst / "Packages.xz", int(length), digest
    )
    with lzma.open(dst / "Packages.xz", "rt", encoding="utf8") as stream:
        entries = stream.read(100 * 1024**2 + 1)
    if len(entries) > 100 * 1024**2:
        raise ValueError("Unexpected unpacked index size")
    result = {}
    for text in entries.split("\n\n"):
        if not text.startswith("Package: ") or text.split("\n", 1)[0][9:] not in PACKAGES:
            continue
        info = {
            line.split(": ", 1)[0]: line.split(": ", 1)[1]
            for line in text.splitlines()
            if ": " in line and not line.startswith(" ")
        }
        name = info["Package"]
        if (
            name in result
            or info["Architecture"] != "arm64"
            or not re.fullmatch(r"[0-9a-f]{64}", info["SHA256"])
        ):
            raise ValueError("Unexpected package entry")
        result[name] = info
        print(suite, name, info["Version"], info.get("Depends", ""), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpgv", type=Path, required=True)
    parser.add_argument(
        "--suite", choices=["jammy", "jammy-security", "jammy-updates"], default="jammy"
    )
    parser.add_argument("packages", nargs="*")
    args = parser.parse_args()
    items = index(args.gpgv.resolve(strict=True), args.suite)
    records = {}
    for name in args.packages:
        data = items[name]
        path = data["Filename"]
        fn = Path(path).name
        if (
            not re.fullmatch(r"pool/main/[a-z0-9]+/[\w.+-]+/[\w.+~-]+\.deb", path)
            or not fn.startswith(name + "_")
            or not fn.endswith("_arm64.deb")
            or int(data["Size"]) > 8 * 1024**2
        ):
            raise ValueError("Unexpected archive path")
        blob = fetch(path, ROOT / fn, int(data["Size"]), data["SHA256"])
        if not blob.startswith(b"!<arch>\n") or len(blob) != int(data["Size"]):
            raise ValueError("Invalid package")
        records[fn] = data["SHA256"]
        print("verified", fn, len(blob), flush=True)
    if records:
        sums = "".join(digest + "  " + fn + "\n" for fn, digest in sorted(records.items()))
        key = hashlib.sha256(sums.encode()).hexdigest()[:8]
        put(ROOT / ("SHA256SUMS-" + args.suite + "-" + key), sums.encode("ascii"))


if __name__ == "__main__":
    main()
