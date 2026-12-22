"""Original 18-pixel sprites for the exploration menu. No font or asset files."""

from functools import lru_cache
from PIL import Image, ImageDraw


# Ink colours follow each tab's mint, apricot, lilac or blue background.
LEAF, COCOA, PLUM, NAVY = "#123F3B", "#5D301F", "#422968", "#163D6C"
MILK, GOLD, SUN, CORAL = "#FFFEF1", "#FFBE36", "#FFE576", "#FF7264"
MINT, TEAL, SKY, BLUE = "#78E8BE", "#12A687", "#8BE5FF", "#438CF1"


@lru_cache(maxsize=22)
def badge(mode):
    """Return a shared 36×36 RGBA image. Paste as its own mask, never edit in place."""
    art = Image.new("RGBA", (18, 18))
    d = ImageDraw.Draw(art)

    def box(x, y, r, b, fill, edge=None):
        d.rectangle((x, y, r, b), fill, edge)

    def dot(x, y, r, b, fill, edge=None):
        d.ellipse((x, y, r, b), fill, edge)

    def line(points, fill):
        d.line(points, fill)

    def pixels(x, y, rows, colours):
        for j, row in enumerate(rows):
            for i, key in enumerate(row):
                if key != ".":
                    d.point((x + i, y + j), colours[key])

    def focus(ink):
        for x, dx in ((1, 1), (16, -1)):
            for y, dy in ((1, 1), (16, -1)):
                line(((x + 3 * dx, y), (x, y), (x, y + 3 * dy)), ink)

    def finder(x, y, w):
        box(x, y, x + w - 1, y + w - 1, NAVY)
        box(x + 1, y + 1, x + w - 2, y + w - 2, MILK)
        d.point((x + w // 2, y + w // 2), NAVY)

    if mode == "hand":
        # A V sign, bent fingers and a mint knitted cuff.
        pixels(
            2,
            1,
            (
                "........##....",
                ".##....#ww#...",
                "#ww#...#yy#...",
                "#yy#..#yy#....",
                ".#yy#.#yy#....",
                ".#yy##yy#.##..",
                "..#yyyy###ww#.",
                "..#yyyy#w#yy#.",
                ".#####y#y#yy#.",
                "#wwyyy##y#oo#.",
                "#yyyy#yo#o##..",
                ".#oo#yyyyyy#..",
                "..#yyyyyyo#...",
                "...#######....",
                "...#mtmtm#....",
                "...#######....",
            ),
            {"#": LEAF, "w": MILK, "y": SUN, "o": GOLD, "m": MINT, "t": TEAL},
        )
    elif mode == "face":
        focus(LEAF)
        dot(3, 3, 14, 14, MINT, LEAF)
        box(4, 7, 13, 10, MINT)
        box(6, 7, 6, 8, LEAF)
        line(((10, 8), (11, 7), (12, 8)), LEAF)
        box(4, 10, 6, 10, CORAL)
        box(11, 10, 13, 10, CORAL)
        line(((7, 10), (8, 11), (9, 11), (10, 10)), LEAF)
        line(((6, 5), (8, 5)), MILK)
    elif mode == "pose":
        pixels(
            1,
            1,
            (
                "......####......",
                ".....#wyyy#.....",
                ".##..#yyyy#..##.",
                "#yy#.#yooy#.#yy#",
                ".#yt#.####.#ty#.",
                "..#mt######tm#..",
                "...#mmwwmmmm#...",
                "....##tmmw##....",
                ".....#tmmm#.....",
                ".....#tttt#.....",
                "....##bbbb##....",
                "...#bb####bb#...",
                "..#bb#....#bb#..",
                ".#bb#......#bb#.",
                "#ww#........#ww#",
                "###..........###",
            ),
            {"#": LEAF, "y": SUN, "o": GOLD, "w": MILK, "m": MINT, "t": TEAL, "b": BLUE},
        )
    elif mode == "smile":
        dot(1, 1, 16, 16, GOLD, LEAF)
        dot(2, 2, 15, 14, SUN)
        line(((4, 5), (5, 4), (7, 4)), MILK)
        for x in (4, 10):
            line(((x, 8), (x + 1, 7), (x + 2, 7), (x + 3, 8)), LEAF)
        box(3, 10, 4, 10, CORAL)
        box(13, 10, 14, 10, CORAL)
        pixels(6, 10, ("######", "#wwww#", ".#pp#.", "..##.."), {"#": LEAF, "w": MILK, "p": CORAL})
    elif mode == "world":
        for x, coat in ((1, BLUE), (10, CORAL)):
            dot(x, 4, x + 6, 10, SUN, LEAF)
            box(x + 2, 6, x + 3, 6, MILK)
            dot(x, 10, x + 6, 15, coat, LEAF)
        dot(4, 8, 13, 16, TEAL, LEAF)
        dot(5, 9, 12, 14, MINT)
        dot(5, 1, 12, 9, GOLD, LEAF)
        dot(6, 2, 11, 7, SUN)
        box(7, 4, 7, 5, LEAF)
        box(10, 4, 10, 5, LEAF)
    elif mode == "color":
        dot(1, 2, 16, 15, MILK, LEAF)
        dot(3, 6, 6, 9, CORAL, LEAF)
        dot(7, 4, 10, 7, SUN, LEAF)
        dot(11, 6, 14, 9, MINT, LEAF)
        dot(6, 10, 9, 13, BLUE, LEAF)
        dot(11, 11, 14, 14, (0, 0, 0, 0), LEAF)
    elif mode == "hunt":
        # Bright metal straps and a keyhole distinguish the chest from a box.
        d.rounded_rectangle((1, 4, 16, 15), 3, CORAL, COCOA)
        box(1, 8, 16, 14, "#B55430", COCOA)
        box(2, 9, 15, 9, GOLD)
        for x in (3, 12):
            box(x, 5, x + 2, 14, GOLD, COCOA)
            box(x + 1, 5, x + 1, 7, SUN)
        box(1, 8, 16, 9, GOLD, COCOA)
        box(2, 9, 15, 9, SUN)
        box(6, 8, 11, 13, GOLD, COCOA)
        box(7, 9, 10, 9, SUN)
        box(8, 10, 9, 11, COCOA)
        for x, y in ((3, 2), (13, 2)):
            line(((x - 1, y), (x + 1, y)), "#CC6511")
            line(((x, y - 1), (x, y + 1)), "#CC6511")
    elif mode == "guess":
        d.rounded_rectangle((2, 1, 15, 15), 3, "#DE7129", COCOA)
        d.rounded_rectangle((3, 2, 14, 13), 2, SUN)
        pixels(
            5,
            3,
            (
                ".######.",
                "##....##",
                "##....##",
                ".....###",
                "...###..",
                "...##...",
                "........",
                "...##...",
                "...##...",
            ),
            {"#": COCOA},
        )
        box(4, 3, 4, 3, MILK)
        box(13, 12, 13, 12, MILK)
    elif mode == "count":
        # Two dice in perspective, with individual high-contrast pips.
        d.rounded_rectangle((1, 2, 10, 11), 2, GOLD, COCOA)
        for x, y in ((3, 4), (7, 4), (3, 8), (7, 8)):
            box(x, y, x + 1, y + 1, COCOA)
        d.rounded_rectangle((6, 6, 16, 16), 2, SKY, COCOA)
        d.rounded_rectangle((7, 7, 15, 14), 1, MILK)
        for x, y in ((8, 8), (13, 8), (8, 13), (13, 13), (10, 10)):
            box(x, y, x + 1, y + 1, COCOA)
    elif mode == "track":
        focus(COCOA)
        for y, x in ((6, 5), (8, 2), (10, 3), (12, 5)):
            line(((x, y), (8, y)), COCOA)
        dot(7, 4, 15, 12, "#D54D37", COCOA)
        dot(8, 5, 14, 10, CORAL)
        box(9, 6, 11, 6, MILK)
        d.point((9, 7), MILK)
    elif mode == "memory":
        d.rounded_rectangle((1, 2, 10, 13), 2, TEAL, COCOA)
        box(3, 4, 8, 11, MINT)
        d.rounded_rectangle((6, 5, 16, 16), 2, MILK, COCOA)
        pixels(
            8,
            8,
            (".rr.rr.", "rrrrrrr", "rrrrrrr", ".rrrrr.", "..rrr..", "...r..."),
            {"r": "#DF493F"},
        )
    elif mode == "cat":
        pixels(
            1,
            2,
            (
                ".##..........##.",
                ".#y#........#y#.",
                ".#py########yp#.",
                ".#ppyyooyooypp#.",
                ".#yyyyyoyoyyyy#.",
                "#yyyyyyyyyyyyyy#",
                "#yyy##yyyy##yyy#",
                "#yyy##ywwy##yyy#",
                "#yyyywwppwwyyyy#",
                "###ywww##wwwy###",
                "#.#yww#ww#wwy#.#",
                ".#.##wwwwww##.#.",
                ".....######.....",
            ),
            {"#": COCOA, "y": GOLD, "o": "#D0752F", "p": CORAL, "w": MILK},
        )
    elif mode == "depth":
        # Cool silhouettes behind bright foreground ridges.
        d.rounded_rectangle((1, 2, 16, 15), 2, "#A996FC", PLUM)
        dot(10, 4, 13, 7, SUN)
        d.polygon(((2, 11), (6, 5), (10, 10), (15, 8), (15, 14), (2, 14)), BLUE)
        d.polygon(((2, 12), (5, 8), (9, 12), (12, 10), (15, 12), (15, 14), (2, 14)), SKY)
        d.polygon(((2, 13), (6, 11), (8, 12), (12, 8), (15, 11), (15, 14), (2, 14)), GOLD)
        d.polygon(((2, 14), (7, 12), (10, 13), (13, 11), (15, 13), (15, 14)), CORAL)
    elif mode == "segment":
        # Split butterfly with two masks and a dark central seam.
        pixels(
            1,
            3,
            (
                ".......##.......",
                ".###.##..##.###.",
                "#mmm##....##ppp#",
                "#mwmmm####pppwp#",
                "#mmmmmm##pppppp#",
                ".#mmmmr##rpppp#.",
                "..#mrrr##rrpp#..",
                "...####bb####...",
                "..#bbbb##yyyy#..",
                ".#bsbbb##yyywy#.",
                ".#bbbb####yyyy#.",
                "..####....####..",
            ),
            {
                "#": PLUM,
                "m": MINT,
                "w": MILK,
                "s": SKY,
                "p": "#F193F7",
                "r": "#B778DF",
                "b": BLUE,
                "y": SUN,
            },
        )
    elif mode == "super":
        d.polygon(((9, 11), (11, 9), (16, 14), (14, 16)), PLUM)
        line(((11, 11), (14, 14)), "#C68DFF")
        dot(1, 1, 12, 12, SKY, PLUM)
        dot(3, 3, 10, 10, MILK)
        box(6, 4, 7, 9, PLUM)
        box(4, 6, 9, 7, PLUM)
    elif mode == "obb":
        focus(PLUM)
        # Oriented detection rectangle and a ship viewed from above.
        d.polygon(((2, 11), (11, 2), (15, 6), (6, 15)), MILK, PLUM)
        d.polygon(((4, 11), (10, 5), (12, 5), (12, 7), (6, 13)), BLUE, PLUM)
        line(((7, 10), (11, 6)), SKY)
        box(7, 9, 8, 10, CORAL)
    elif mode == "ocr":
        d.rounded_rectangle((3, 1, 14, 16), 1, MILK, NAVY)
        pixels(
            5,
            3,
            ("..###..", ".##.##.", "##...##", "##...##", "#######", "##...##", "##...##"),
            {"#": NAVY},
        )
        box(5, 12, 12, 12, BLUE)
        box(5, 14, 9, 14, BLUE)
        line(((1, 10), (16, 10)), "#D94841")
    elif mode == "qr":
        box(1, 1, 16, 16, MILK)
        for x, y in ((2, 2), (11, 2), (2, 11)):
            finder(x, y, 5)
        pixels(8, 2, ("#.", "##", ".#", "#.", "##"), {"#": NAVY})
        pixels(2, 8, ("##...#", ".#.##."), {"#": NAVY})
        pixels(
            8,
            8,
            (
                "##..#.##",
                ".#.##...",
                "...#.###",
                "###...#.",
                "#..##..#",
                ".#.#.###",
                "##.#...#",
                "...###..",
            ),
            {"#": NAVY},
        )
    elif mode == "qr_npu":
        focus(NAVY)
        box(3, 3, 14, 14, MILK)
        for x, y in ((4, 4), (10, 4), (4, 10)):
            box(x, y, x + 3, y + 3, NAVY)
            box(x + 1, y + 1, x + 2, y + 2, SKY)
        box(10, 10, 11, 13, NAVY)
        box(12, 12, 13, 13, NAVY)
        box(13, 10, 13, 10, NAVY)
        box(2, 8, 15, 9, TEAL)
        box(3, 8, 14, 8, MINT)
    elif mode == "peek":
        pixels(
            1,
            2,
            (
                "..##........##..",
                "..#O#......#O#..",
                "..#OO######OO#..",
                "..#OOOOOOOOOO#..",
                ".#OMMOOOOOOMMO#.",
                ".#OOOOOOOOOOOO#.",
                ".#OOKOOFFOOKOO#.",
                ".#OFKFFFFFFKFO#.",
                ".#FFFFFFKFFFFF#.",
                "################",
                "#TMMMMMMTTTMMMM#",
                "#MMTTMMMMMMMMTT#",
                "#MMMMMMMMTTMMMM#",
                "################",
            ),
            {"#": LEAF, "K": COCOA, "O": GOLD, "F": MILK, "M": MINT, "T": TEAL},
        )
    elif mode == "barcode":
        d.rounded_rectangle((1, 3, 16, 14), 1, MILK, NAVY)
        for x, w in ((3, 1), (5, 2), (8, 1), (10, 1), (12, 2)):
            box(x, 5, x + w - 1, 12, NAVY)
        box(1, 8, 16, 9, "#E24E54")
        box(2, 8, 15, 8, "#FF9890")
    elif mode == "tag":
        box(1, 1, 16, 16, NAVY)
        for y, row in enumerate(("##.###", ".#.#..", "#...##", "..##..", "#.#..#", "##..##")):
            for x, bit in enumerate(row):
                if bit == "#":
                    box(3 + x * 2, 3 + y * 2, 4 + x * 2, 4 + y * 2, MILK)
        box(1, 1, 7, 2, TEAL)
    else:
        raise ValueError("Unknown exploration mode")
    return art.resize((36, 36), Image.Resampling.NEAREST)
