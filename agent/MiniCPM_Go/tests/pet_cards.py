"""Local synthetic cards only. Windows --generate DIR, MaixCAM2 --replay DIR."""

import argparse
import json
from pathlib import Path
import sys

NAMES = {"tag": "pet-tag.png", "barcode": "pet-ean13.png", "ocr": "pet-hello.png"}
TAG = 23
COLORS = (
    ("红", (255, 0, 0)),
    ("黄", (255, 255, 0)),
    ("绿", (0, 255, 0)),
    ("蓝", (0, 0, 255)),
    ("紫", (175, 0, 255)),
    ("橙", (255, 128, 0)),
)


def report(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def ean13(code):
    """Encode 12 decimal digits, computing the check digit and 95 modules."""
    digits = [int(c) for c in code]
    if len(digits) != 12:
        raise ValueError("expected 12 digits")
    digits.append(-sum(n * (1 if i % 2 == 0 else 3) for i, n in enumerate(digits)) % 10)
    odd = (
        "0001101",
        "0011001",
        "0010011",
        "0111101",
        "0100011",
        "0110001",
        "0101111",
        "0111011",
        "0110111",
        "0001011",
    )
    right = [s.translate(str.maketrans("01", "10")) for s in odd]
    parity = (
        "LLLLLL",
        "LLGLGG",
        "LLGGLG",
        "LLGGGL",
        "LGLLGG",
        "LGGLLG",
        "LGGGLL",
        "LGLGLG",
        "LGLGGL",
        "LGGLGL",
    )[digits[0]]
    left = "".join(
        odd[n] if mode == "L" else right[n][::-1] for n, mode in zip(digits[1:7], parity)
    )
    return "101" + left + "01010" + "".join(right[n] for n in digits[7:]) + "101"


def generate(folder):
    import cv2
    from PIL import Image, ImageDraw, ImageFont

    folder.mkdir(parents=True, exist_ok=True)
    aruco = cv2.aruco
    dictionary = aruco.getPredefinedDictionary(aruco.DICT_APRILTAG_36h11)
    marker = aruco.generateImageMarker(dictionary, TAG, 320)
    small = cv2.copyMakeBorder(
        cv2.resize(marker, (80, 80), interpolation=cv2.INTER_NEAREST),
        20,
        20,
        40,
        40,
        cv2.BORDER_CONSTANT,
        value=255,
    )
    _, ids, _ = aruco.ArucoDetector(dictionary).detectMarkers(small)
    if ids is None or ids.flatten().tolist() != [TAG]:
        raise RuntimeError("AprilTag verification failed")
    cards = {mode: Image.new("RGB", (640, 480), "white") for mode in NAMES}
    cards["tag"].paste(Image.fromarray(marker), (160, 80))
    draw = ImageDraw.Draw(cards["barcode"])
    bits = ean13("590123412345")
    if len(bits) != 95 or bits[-10:] != "1000100101":
        raise RuntimeError("EAN-13 check failed")
    x0 = (640 - 5 * len(bits)) // 2
    for i, bit in enumerate(bits):
        if bit == "1":
            x = x0 + i * 5
            draw.rectangle((x, 112, x + 4, 367), fill="black")
    font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 136)
    draw = ImageDraw.Draw(cards["ocr"])
    a, b, c, d = draw.textbbox((0, 0), "HELLO", font=font)
    draw.text(((640 - a - c) // 2, (480 - b - d) // 2), "HELLO", font=font, fill="black")
    for mode, card in cards.items():
        path = folder / NAMES[mode]
        if path.is_symlink():
            raise ValueError("unexpected symlink")
        card.save(path, "PNG")
        report(mode=mode, file=path.name, size=list(card.size), format=card.mode)


def cases(image, folder, mode):
    if mode == "color":
        for label, rgb in COLORS:
            yield (
                label,
                image.from_bytes(
                    640, 480, image.Format.FMT_RGB888, bytes(rgb) * (640 * 480), copy=True
                ),
                3,
            )
        return
    path = folder / NAMES[mode]
    if path.is_symlink() or not path.is_file():
        raise ValueError("missing generated card " + path.name)
    img = image.load(str(path), image.Format.FMT_RGB888)
    if img is None or (img.width(), img.height(), img.format()) != (
        640,
        480,
        image.Format.FMT_RGB888,
    ):
        raise ValueError("expected 640x480 RGB888")
    target = {"tag": "方块码 " + str(TAG), "barcode": "数字", "ocr": "HELLO"}
    yield target[mode], img, 2


def replay(folder):
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    from maix import image, key, comm

    comm.rm_default_comm_listener()
    key.rm_default_listener()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
    import pet_world

    hits = errors = tests = 0
    for mode in ("tag", "barcode", "color", "ocr"):
        for model in pet_world.MODELS[mode] or (None,):
            try:
                engine = pet_world.Engine(mode, model=model)
                try:
                    for expected, frame, n in cases(image, folder, mode):
                        tests += 1
                        rows = [engine.step(frame) for _ in range(n)]
                        score = sum(row["score"] for row in rows)
                        title = rows[-1]["title"]
                        hit = score == 1 and expected in title
                        if mode == "color" and expected == "橙":
                            hit = hit and engine.turn == 6
                        hits += int(hit)
                        report(
                            mode=mode,
                            model=model,
                            expected=expected,
                            title=title,
                            score=score,
                            hit=hit,
                            points=len(rows[-1].get("points", [])),
                        )
                finally:
                    engine.close()
            except Exception as exc:
                errors += 1
                report(mode=mode, model=model, error=type(exc).__name__, message=str(exc)[:200])
    report(tests=tests, hits=hits, misses=tests - hits, errors=errors)
    return int(bool(errors or tests != hits))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    op = parser.add_mutually_exclusive_group(required=True)
    op.add_argument("--generate", type=Path)
    op.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.generate is not None:
        generate(args.generate)
    else:
        raise SystemExit(replay(args.replay))
