"""Build the desktop and MiniCPM Go PET2 assets on the host.

python -IB assets/pets/bake.py
"""

from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
import hashlib
import os
import struct
import sys
import zlib

HERE = Path(__file__).resolve().parent
DESK = HERE.parents[1] / "desktop/PineaDesk"
GO = DESK.parents[1] / "agent/MiniCPM_Go"
sys.path[:0] = [str(HERE), str(HERE.parents[1] / "frameworks/PineaPet")]
from PIL import Image
import buddy_cat as art


def paint(pair):
    import yuexin, naiwa

    pose, frame = pair
    renders = {art.YUEXIN: yuexin.draw(pose, frame), art.NAIWA: naiwa.draw(pose, frame)}
    data = []
    for species, size in art.BANKS:
        if species == art.CAT:
            pic = art._draw(pose, frame, size)
        else:
            pic = renders[species].resize(size, Image.Resampling.LANCZOS)
        assert pic.mode == "RGBA" and pic.size == size
        alpha = pic.getchannel("A").point([0] * 140 + [255] * 116)
        left, top, right, bottom = alpha.getbbox()
        if min(left, top, size[0] - right, size[1] - bottom) < 1:
            raise ValueError((species, pose, frame, size, "edge", left, top, right, bottom))
        raw = pic.tobytes()
        data.append((zlib.compress(raw, 6), hashlib.sha256(raw).digest()))
    return data


def atomic(path, data):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        temp = Path(f.name)
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def build():
    pets = GO / "app/companions"
    if not (pets / "buddy_cat.py").is_file():
        raise FileNotFoundError(pets / "buddy_cat.py")
    tasks = [(pose, f) for pose in art.POSES for f in range(8)]
    with ProcessPoolExecutor(max_workers=min(5, os.cpu_count() or 1)) as pool:
        banks = list(zip(*pool.map(paint, tasks, chunksize=4)))
    records = [row for bank in banks for row in bank]
    offsets = [8 + 4 * (len(records) + 1)]
    for blob, _ in records:
        offsets.append(offsets[-1] + len(blob))
    packet = (
        art._signature()
        + struct.pack("<%dI" % len(offsets), *offsets)
        + b"".join(blob for blob, _ in records)
    )
    out = DESK / "build/system32"
    out.mkdir(exist_ok=True, parents=True)
    target = DESK / "app/buddy_cat.rgbz"
    old_sheet = art._SHEET
    try:
        art._SHEET = out / "verified.rgbz"
        atomic(art._SHEET, packet)
        art._offsets.cache_clear()
        for bank, rows in enumerate(banks):
            for (pose, f), (_, expected) in zip(tasks, rows):
                result = art._baked(pose, f, bank)
                if result is None or hashlib.sha256(result.tobytes()).digest() != expected:
                    raise ValueError((bank, pose, f, "codec mismatch"))
            print(art.BANKS[bank], len(rows), "frames verified", flush=True)
    finally:
        art._SHEET = old_sheet
        art._offsets.cache_clear()
    for folder in (DESK / "app", pets):
        atomic(folder / "buddy_cat.py", Path(art.__file__).read_bytes())
    for path in (target, pets / "buddy_cat.rgbz"):
        atomic(path, packet)
    print("PET2", len(records), len(packet), "bytes", hashlib.sha256(packet).hexdigest())


if __name__ == "__main__":
    build()
