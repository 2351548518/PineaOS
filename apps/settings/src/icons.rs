//! Fixed-size settings glyphs. No font, image loading, or retained bitmaps.
use super::Page::{self, *};
use crate::Canvas;

const MINT: (&str, &str) = ("#124E51", "#8FF5D2");
const BLUE: (&str, &str) = ("#264E71", "#A7D7FF");
const LILAC: (&str, &str) = ("#424C73", "#D8CAFF");
const GOLD: (&str, &str) = ("#554942", "#FFD295");
const RED: (&str, &str) = ("#564048", "#FFB3AA");

pub(super) fn chevron(c: &mut Canvas, x: i32, y: i32, dir: i32, color: &str) {
    c.line(x - 3 * dir, y - 6, x + 3 * dir, y, 2, color);
    c.line(x + 3 * dir, y, x - 3 * dir, y + 6, 2, color);
}

pub(super) fn tile(c: &mut Canvas, item: Page, x: i32, y: i32) {
    let (bg, fg) = match item {
        Network | Sound | Info | Desktop => MINT,
        Bluetooth | Clock | Comm | About => BLUE,
        Locale | Boot | MaixPy | Usb => LILAC,
        Camera | Display | Runtime => GOLD,
        Power => RED,
        Main => return,
    };
    c.rect(x - 25, y - 25, 50, 50, 16, bg);
    let wire = |c: &mut Canvas, points: &[(i32, i32)]| {
        for ab in points.windows(2) {
            c.line(x + ab[0].0, y + ab[0].1, x + ab[1].0, y + ab[1].1, 2, fg);
        }
    };
    match item {
        Network => {
            for (w, top, h) in [(15, -10, 6), (10, -3, 4), (5, 4, 2)] {
                wire(
                    c,
                    &[
                        (-w, top + h),
                        (-w * 2 / 3, top + h / 3),
                        (-w / 3, top),
                        (w / 3, top),
                        (w * 2 / 3, top + h / 3),
                        (w, top + h),
                    ],
                );
            }
            c.circle(x, y + 11, 2, fg);
        }
        Bluetooth => wire(c, &[(-9, -8), (9, 8), (0, 15), (0, -15), (9, -8), (-9, 8)]),
        Display => {
            c.circle(x, y, 8, fg);
            c.circle(x, y, 5, bg);
            for (a, b) in [(1, 0), (0, 1), (-1, 0), (0, -1)] {
                c.line(x + a * 12, y + b * 12, x + a * 15, y + b * 15, 3, fg);
                let (dx, dy) = (a - b, a + b);
                c.line(x + dx * 9, y + dy * 9, x + dx * 11, y + dy * 11, 2, fg);
            }
        }
        Sound => {
            wire(
                c,
                &[
                    (-14, -5),
                    (-8, -5),
                    (0, -12),
                    (0, 12),
                    (-8, 5),
                    (-14, 5),
                    (-14, -5),
                ],
            );
            wire(c, &[(5, -5), (7, -2), (7, 2), (5, 5)]);
            wire(
                c,
                &[(10, -10), (13, -5), (14, -2), (14, 2), (13, 5), (10, 10)],
            );
        }
        Clock | Locale | About | Power => {
            c.circle(x, y, 14, fg);
            c.circle(x, y, 11, bg);
            match item {
                Clock => {
                    wire(c, &[(0, -7), (0, 0), (6, 4)]);
                    c.circle(x, y, 2, fg);
                }
                Locale => {
                    wire(c, &[(-12, 0), (12, 0)]);
                    for a in [-1, 1] {
                        wire(
                            c,
                            &[
                                (0, -13),
                                (4 * a, -8),
                                (6 * a, -2),
                                (6 * a, 2),
                                (4 * a, 8),
                                (0, 13),
                            ],
                        );
                    }
                }
                About => {
                    c.circle(x, y - 6, 2, fg);
                    c.rect(x - 1, y - 1, 3, 9, 1, fg);
                }
                Power => {
                    c.rect(x - 7, y - 16, 15, 10, 3, bg);
                    c.rect(x - 1, y - 15, 3, 15, 1, fg);
                }
                _ => (),
            }
        }
        Desktop | Info => {
            c.rect(x - 15, y - 12, 30, 21, 5, fg);
            c.rect(x - 12, y - 9, 24, 15, 2, bg);
            c.rect(x - 7, y + 11, 14, 3, 1, fg);
            c.rect(x - 2, y + 7, 4, 5, 1, fg);
            if item == Desktop {
                wire(c, &[(-10, 4), (-3, -3), (3, 3), (6, 0), (10, 4)]);
                c.circle(x + 6, y - 5, 2, fg);
            } else {
                for (a, b) in [(-7, 5), (-1, 10), (5, 8)] {
                    c.rect(x + a, y + 4 - b, 3, b, 1, fg);
                }
            }
        }
        Boot => {
            c.rect(x - 13, y - 13, 26, 26, 7, fg);
            c.rect(x - 10, y - 10, 20, 20, 4, bg);
            wire(c, &[(-3, -6), (6, 0), (-3, 6), (-3, -6)]);
        }
        Usb => {
            wire(c, &[(0, 12), (0, -13), (-4, -9), (0, -13), (4, -9)]);
            wire(c, &[(0, 6), (-9, 1), (-9, -4)]);
            wire(c, &[(0, 2), (9, -3), (9, -8)]);
            c.circle(x, y + 12, 3, fg);
            c.circle(x - 9, y - 5, 3, fg);
            c.rect(x + 6, y - 11, 6, 6, 1, fg);
        }
        Comm => {
            wire(c, &[(-2, -6), (13, -6), (7, -12)]);
            wire(c, &[(2, 6), (-13, 6), (-7, 12)]);
            c.circle(x - 10, y - 6, 4, fg);
            c.circle(x + 10, y + 6, 4, fg);
        }
        Camera => {
            c.rect(x - 15, y - 9, 30, 21, 5, fg);
            c.rect(x - 6, y - 13, 12, 6, 2, fg);
            c.rect(x - 12, y - 6, 24, 15, 2, bg);
            c.circle(x, y + 1, 6, fg);
            c.circle(x, y + 1, 3, bg);
            c.circle(x + 9, y - 3, 1, fg);
        }
        Runtime => {
            for j in [-8, 0, 8] {
                c.rect(x - 14, y + j - 3, 28, 6, 2, fg);
                c.rect(x - 5, y + j - 1, 16, 2, 1, bg);
                c.circle(x - 10, y + j, 1, bg);
            }
        }
        MaixPy => {
            wire(c, &[(-8, -6), (-15, 1), (-8, 8)]);
            wire(c, &[(8, -6), (15, 1), (8, 8)]);
            wire(c, &[(3, -12), (-3, 12)]);
        }
        Main => (),
    }
}

pub(super) fn device(c: &mut Canvas, kind: &str, x: i32, y: i32, connected: bool) {
    let (bg, fg) = if connected { MINT } else { BLUE };
    c.rect(x - 22, y - 22, 44, 44, 14, bg);
    match kind {
        "keyboard" => {
            c.rect(x - 14, y - 10, 28, 20, 4, fg);
            c.rect(x - 12, y - 8, 24, 16, 2, bg);
            for a in [-8, -4, 0, 4, 8] {
                for b in [-4, 0] {
                    c.rect(x + a - 1, y + b - 1, 2, 2, 0, fg);
                }
            }
            c.rect(x - 6, y + 3, 12, 2, 1, fg);
        }
        "mouse" => {
            c.rect(x - 9, y - 13, 18, 26, 9, fg);
            c.rect(x - 7, y - 11, 14, 22, 7, bg);
            c.rect(x - 1, y - 8, 3, 7, 1, fg);
        }
        "phone" => {
            c.rect(x - 9, y - 14, 18, 28, 5, fg);
            c.rect(x - 7, y - 12, 14, 24, 3, bg);
            c.rect(x - 4, y + 8, 8, 2, 1, fg);
        }
        "computer" => {
            c.rect(x - 12, y - 10, 24, 17, 4, fg);
            c.rect(x - 10, y - 8, 20, 13, 2, bg);
            c.rect(x - 15, y + 8, 30, 3, 1, fg);
        }
        "audio" => {
            c.circle(x, y - 1, 12, fg);
            c.circle(x, y - 1, 10, bg);
            c.rect(x - 13, y, 26, 13, 0, bg);
            for a in [-12, 6] {
                c.rect(x + a, y - 1, 7, 12, 3, fg);
            }
        }
        _ => {
            for (a, b, u, v) in [
                (-8, -7, 8, 7),
                (8, 7, 0, 13),
                (0, 13, 0, -13),
                (0, -13, 8, -7),
                (8, -7, -8, 7),
            ] {
                c.line(x + a, y + b, x + u, y + v, 2, fg);
            }
        }
    }
}
