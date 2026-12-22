"""Create two synthetic JPEGs for the visual branch test. No sensor access.

python -IB tests/media_fixture.py <new-or-empty-test-directory>
"""

import argparse
from pathlib import Path

from PIL import Image, ImageDraw


def generate(directory):
    directory = Path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    files = (directory / "red7.jpg", directory / "blue2.jpg")
    if any(path.exists() or path.is_symlink() for path in files):
        raise FileExistsError("Choose a fresh fixture directory")
    for path, color, points in (
        (files[0], (207, 20, 24), [(219, 93), (427, 93), (292, 388)]),
        (
            files[1],
            (12, 68, 211),
            [
                (213, 167),
                (229, 121),
                (260, 97),
                (301, 88),
                (343, 88),
                (387, 100),
                (407, 121),
                (417, 149),
                (417, 180),
                (401, 208),
                (367, 239),
                (240, 348),
                (221, 380),
                (427, 380),
            ],
        ),
    ):
        image = Image.new("RGB", (640, 480), color)
        draw = ImageDraw.Draw(image)
        draw.line(points, fill="white", width=54, joint="curve")
        for x, y in points:
            draw.ellipse((x - 27, y - 27, x + 27, y + 27), fill="white")
        with path.open("xb") as stream:
            image.save(stream, "JPEG", quality=93, subsampling=0)
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    for item in generate(parser.parse_args().directory):
        print(item.name, item.stat().st_size)
