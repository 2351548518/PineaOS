"""Download pinned public inputs into the private project build tree only."""

from pathlib import Path
from urllib.request import urlopen
import hashlib
import json
import os
import tempfile

BASE = Path(__file__).resolve().parents[1] / "build" / "kernel27"
KERNEL = "140716baac208402ec33bc51b1cf6493949d16d5"
SDK = "56359e1b1c8462b38937dafbf668cb759f9a7f85"
K_NAME = "maix_ax620e_sdk_kernel"
K_TAR = BASE / (K_NAME + "-" + KERNEL + ".tar.gz")
ARCHIVE_SHA = "8c934f81f1a143f84921e57995114cce75d8d794ead1a88d5f166309426bfb13"
WHEELS = {
    "kconfiglib-14.1.0-py2.py3-none-any.whl": "edcd35a20e7e138a9a9e96149027f805f785e818d2eae400b6fa8b0c8845114a",
    "pyelftools-0.32-py3-none-any.whl": "013df952a006db5e138b1edf6d8a68ecc50630adbd0d83a2d41e7f846163d738",
}


def get(url, dest, limit, sha=None):
    if dest.exists():
        if not dest.is_file() or dest.is_symlink() or dest.stat().st_size > limit:
            raise ValueError("Unexpected local path")
        with dest.open("rb") as stream:
            local = hashlib.file_digest(stream, "sha256").hexdigest()
        if sha and local != sha:
            raise ValueError("Unexpected cached input")
        print("cached", dest.name, dest.stat().st_size, local, flush=True)
        return
    with urlopen(url, timeout=80) as stream:
        if stream.geturl().split(":", 1)[0] != "https" or stream.status != 200:
            raise ValueError("Expected HTTPS")
        total = 0
        digest = hashlib.sha256()
        with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
            pending = Path(tmp.name)
            try:
                while data := stream.read(1024 * 1024):
                    total += len(data)
                    if total > limit:
                        raise ValueError("Download cap")
                    digest.update(data)
                    tmp.write(data)
                    if total % (32 * 1024**2) == 0:
                        print("received MiB", total // 1024**2, flush=True)
                tmp.close()
                if not total or (sha and digest.hexdigest() != sha):
                    raise ValueError("Download digest mismatch")
                # Exclusive link also prevents races from overwriting user files.
                os.link(pending, dest)
                print("downloaded", dest.name, total, digest.hexdigest(), flush=True)
            finally:
                tmp.close()
                pending.unlink(missing_ok=True)


def main():
    BASE.mkdir(parents=True, exist_ok=True)
    if BASE.resolve(strict=True) != BASE:
        raise ValueError("Unexpected staging directory")
    get(
        "https://codeload.github.com/sipeed/" + K_NAME + "/tar.gz/" + KERNEL,
        K_TAR,
        256 * 1024**2,
        ARCHIVE_SHA,
    )
    for project, version in [("kconfiglib", "14.1.0"), ("pyelftools", "0.32")]:
        with urlopen("https://pypi.org/pypi/%s/%s/json" % (project, version), timeout=30) as stream:
            meta = json.loads(stream.read(1024**2))
        (whl,) = [r for r in meta["urls"] if r["filename"].endswith("-none-any.whl")]
        if (
            not whl["url"].startswith("https://files.pythonhosted.org/")
            or Path(whl["filename"]).name != whl["filename"]
        ):
            raise ValueError("Unexpected wheel")
        pinned = WHEELS[whl["filename"]]
        if whl["digests"]["sha256"] != pinned:
            raise ValueError("Unexpected wheel digest")
        get(whl["url"], BASE / whl["filename"], 2 * 1024**2, pinned)


if __name__ == "__main__":
    main()
