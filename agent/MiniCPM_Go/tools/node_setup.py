"""Verify, or fetch and verify, a pinned Linux arm64 Node release on the PC."""

import argparse
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

ARCHIVE = "node-v24.24.0-linux-arm64.tar.xz"
URL = "https://nodejs.org/dist/v24.24.0/" + ARCHIVE
SHA256 = "1d72b6c0f94bed300f455af7a57c373b1b899cf6768c51176b336a200db5de31"
CACHE = Path(__file__).resolve().parents[1] / "build" / "node24" / ARCHIVE


def verify(path):
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            digest.update(block)
    if digest.hexdigest() != SHA256:
        raise ValueError(f"Unexpected Node archive digest: {path}")


def ensure(download=True):
    if CACHE.is_file() or not download:
        verify(CACHE)
    else:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE.parent) as folder:
            tmp = Path(folder) / ARCHIVE
            with urllib.request.urlopen(URL, timeout=40) as res, tmp.open("xb") as out:
                for block in iter(lambda: res.read(1048576), b""):
                    out.write(block)
                    if out.tell() > 100 * 1024**2:
                        raise ValueError("Node archive too large")
            verify(tmp)
            os.replace(tmp, CACHE)
    return CACHE


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    print(ensure(not parser.parse_args().verify_only))


if __name__ == "__main__":
    main()
