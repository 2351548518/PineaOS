//! The tools share a 24 px drawing area inside a 42 px surface.
//! Geometry stays in logical pixels and works without the text rasterizer.
use crate::Canvas;

#[derive(Clone, Copy)]
struct Palette {
    bg: &'static str,
    ink: &'static str,
    accent: &'static str,
}

const JADE: Palette = Palette {
    bg: "#D9F5ED",
    ink: "#096B60",
    accent: "#54BCA5",
};
const BLUE: Palette = Palette {
    bg: "#E1F0FF",
    ink: "#235D95",
    accent: "#6AA9E0",
};
const IRIS: Palette = Palette {
    bg: "#EDE8FF",
    ink: "#59439F",
    accent: "#A18AE1",
};
const AMBER: Palette = Palette {
    bg: "#FFF0DC",
    ink: "#A35217",
    accent: "#F4AB51",
};

// The SDK uses square-ended strokes. A 2 px diagonal has similar
// visual weight to a 3 px horizontal or vertical stroke.
fn path(c: &mut Canvas, x: i32, y: i32, points: &[(i32, i32)], ink: &str) {
    for pair in points.windows(2) {
        let ((a, b), (u, v)) = (pair[0], pair[1]);
        c.line(x + a, y + b, x + u, y + v, 2, ink);
    }
}

fn ring(c: &mut Canvas, x: i32, y: i32, radius: i32, palette: Palette) {
    c.circle(x, y, radius, palette.ink);
    c.circle(x, y, radius - 2, palette.bg);
}

fn frame(c: &mut Canvas, x: i32, y: i32, w: i32, h: i32, p: Palette) {
    c.rect(x, y, w, h, 5, p.ink);
    c.rect(x + 2, y + 2, w - 4, h - 4, 3, p.bg);
}

fn spark(c: &mut Canvas, x: i32, y: i32, color: &str) {
    for j in -7i32..=7 {
        let d = [7, 5, 3, 2, 1, 1, 0, 0][j.unsigned_abs() as usize];
        c.rect(x - d, y + j, 2 * d + 1, 1, 0, color);
    }
}

pub(super) fn tool(c: &mut Canvas, x: i32, y: i32, op: &str) {
    let p = match op {
        "ws.files" | "sys.term" | "ws.metrics" | "ws.records" | "ws.search" | "ws.permissions"
        | "addon.ssh" | "addon.team" => BLUE,
        "pet.home" | "ws.favorites" | "ws.quick" | "addon.plugins" => AMBER,
        "ai" | "ws.templates" | "ws.memory" | "addon.agents" | "addon.code" => IRIS,
        _ => JADE,
    };
    let Palette { bg, ink, accent } = p;
    c.rect(x - 21, y - 21, 42, 42, 14, bg);
    match op {
        "attach.image" => {
            frame(c, x - 13, y - 10, 26, 20, p);
            c.circle(x + 6, y - 4, 3, accent);
            path(c, x, y, &[(-11, 4), (-4, -3), (3, 4), (6, 1), (11, 6)], ink);
        }
        "camera" => {
            c.rect(x - 6, y - 11, 12, 7, 3, ink);
            frame(c, x - 12, y - 8, 24, 18, p);
            c.rect(x - 4, y - 9, 8, 4, 1, bg);
            ring(c, x, y + 1, 6, p);
            c.circle(x, y + 1, 2, accent);
            c.rect(x + 7, y - 5, 2, 2, 1, ink);
        }
        "video" => {
            // Tapered viewfinder leaves a one-pixel gap beside the lens.
            for j in 0..7 {
                c.rect(x + 6 + j, y - 3 - j / 2, 1, 7 + j / 2 * 2, 0, ink);
            }
            frame(c, x - 12, y - 8, 17, 17, p);
            c.circle(x - 4, y, 3, accent);
        }
        "casual" => {
            frame(c, x - 12, y - 10, 24, 18, p);
            path(c, x, y, &[(-7, 7), (-7, 12), (0, 7)], ink);
            c.rect(x - 6, y + 5, 5, 3, 0, bg);
            for (dx, h) in [(-5, 2), (0, 5), (5, 3)] {
                c.rect(
                    x + dx - 1,
                    y - h - 1,
                    3,
                    2 * h + 1,
                    1,
                    if dx == 0 { ink } else { accent },
                );
            }
        }
        "ws.files" => {
            c.rect(x - 12, y - 10, 11, 7, 3, ink);
            c.rect(x - 12, y - 7, 24, 16, 4, ink);
            c.rect(x - 10, y - 5, 20, 12, 2, bg);
            c.rect(x - 10, y - 5, 20, 3, 1, accent);
            c.rect(x + 1, y + 2, 7, 2, 1, ink);
        }
        "sys.term" => {
            c.rect(x - 12, y - 10, 24, 20, 5, ink);
            c.rect(x - 9, y - 7, 6, 2, 1, accent);
            path(c, x, y, &[(-7, -2), (-3, 2), (-7, 6)], bg);
            c.rect(x, y + 4, 8, 2, 1, bg);
        }
        "ai" => {
            spark(c, x - 4, y - 5, ink);
            c.rect(x + 6, y - 11, 2, 8, 1, accent);
            c.rect(x + 3, y - 8, 8, 2, 1, accent);
            // Pointer in front of the sparkle.
            path(
                c,
                x,
                y,
                &[
                    (0, 0),
                    (11, 4),
                    (7, 6),
                    (11, 10),
                    (9, 12),
                    (5, 8),
                    (3, 11),
                    (0, 0),
                ],
                ink,
            );
        }
        "pet.home" => {
            for (dx, dy) in [(-10, -3), (-4, -9), (4, -9), (10, -3)] {
                c.rect(x + dx - 3, y + dy - 3, 6, 7, 3, ink);
            }
            c.circle(x, y + 3, 6, ink);
            c.circle(x - 4, y + 6, 5, ink);
            c.circle(x + 4, y + 6, 5, ink);
            path(c, x, y, &[(-3, 4), (0, 7), (3, 4)], bg);
        }
        "background-live" => {
            c.rect(x - 5, y - 12, 10, 16, 5, ink);
            c.rect(x - 2, y - 8, 4, 2, 1, bg);
            c.rect(x - 2, y - 4, 4, 2, 1, bg);
            path(
                c,
                x,
                y,
                &[
                    (-9, -1),
                    (-9, 2),
                    (-7, 5),
                    (-4, 7),
                    (4, 7),
                    (7, 5),
                    (9, 2),
                    (9, -1),
                ],
                ink,
            );
            c.rect(x - 1, y + 7, 2, 5, 0, ink);
            c.rect(x - 5, y + 11, 10, 2, 1, ink);
            for dx in [-13, 13] {
                c.rect(x + dx - 1, y - 7, 2, 6, 1, accent);
            }
        }
        "ws.metrics" => {
            frame(c, x - 12, y - 10, 24, 18, p);
            path(
                c,
                x,
                y,
                &[(-8, 0), (-5, 0), (-2, -5), (1, 4), (4, -1), (8, -1)],
                ink,
            );
            c.rect(x - 2, y + 8, 4, 2, 0, accent);
            c.rect(x - 7, y + 10, 14, 2, 1, ink);
        }
        "ws.records" => {
            frame(c, x - 9, y - 11, 19, 23, p);
            c.rect(x - 5, y - 13, 10, 5, 2, ink);
            for j in [-4, 1, 6] {
                c.rect(x - 6, y + j, 3, 2, 1, accent);
                c.rect(x - 1, y + j, 8, 2, 1, ink);
            }
        }
        "ws.search" => {
            c.line(x + 3, y + 3, x + 10, y + 10, 3, ink);
            ring(c, x - 3, y - 3, 9, p);
            path(c, x, y, &[(-7, -3), (-6, -6), (-3, -7)], accent);
        }
        "ws.goals" => {
            ring(c, x - 1, y + 1, 11, p);
            ring(c, x - 1, y + 1, 6, p);
            c.circle(x - 1, y + 1, 2, ink);
            c.line(x + 1, y - 1, x + 10, y - 10, 4, bg);
            path(c, x, y, &[(0, 0), (10, -10)], ink);
            path(c, x, y, &[(6, -11), (6, -6), (11, -6)], accent);
        }
        "ws.automation" => {
            ring(c, x, y + 1, 10, p);
            c.rect(x - 3, y - 11, 9, 6, 0, bg);
            path(c, x, y, &[(-2, -9), (3, -9), (0, -12)], ink);
            c.line(x + 3, y - 9, x, y - 6, 2, ink);
            path(c, x, y, &[(0, -3), (0, 1), (4, 4)], ink);
            c.circle(x, y + 1, 2, accent);
        }
        "ws.favorites" => {
            path(
                c,
                x,
                y,
                &[
                    (0, -11),
                    (4, -4),
                    (12, -3),
                    (6, 3),
                    (8, 11),
                    (0, 7),
                    (-8, 11),
                    (-6, 3),
                    (-12, -3),
                    (-4, -4),
                    (0, -11),
                ],
                ink,
            );
            spark(c, x, y + 1, accent);
        }
        "ws.templates" => {
            frame(c, x - 11, y - 11, 17, 20, p);
            c.rect(x - 8, y - 9, 10, 2, 1, accent);
            frame(c, x - 5, y - 7, 17, 20, p);
            c.rect(x - 2, y - 4, 11, 5, 1, accent);
            c.rect(x - 2, y + 4, 11, 2, 1, ink);
            c.rect(x - 2, y + 8, 7, 2, 1, ink);
        }
        "ws.quick" => {
            path(
                c,
                x,
                y,
                &[
                    (2, -12),
                    (-9, 2),
                    (-1, 2),
                    (-3, 12),
                    (9, -3),
                    (1, -3),
                    (2, -12),
                ],
                ink,
            );
            c.line(x - 10, y - 7, x - 6, y - 7, 2, accent);
            c.line(x + 7, y + 7, x + 11, y + 7, 2, accent);
        }
        "ws.memory" => {
            for offset in [-5, 0, 5] {
                for edge in [-12, 8] {
                    c.rect(x + offset - 1, y + edge, 2, 4, 1, ink);
                    c.rect(x + edge, y + offset - 1, 4, 2, 1, ink);
                }
            }
            frame(c, x - 9, y - 9, 18, 18, p);
            c.rect(x - 4, y - 4, 8, 8, 2, accent);
        }
        "ws.skills" => {
            path(c, x, y, &[(-7, 1), (-7, 6), (0, 9), (7, 6), (7, 1)], ink);
            c.rect(x + 10, y - 3, 2, 10, 1, accent);
            c.circle(x + 11, y + 7, 2, ink);
            path(
                c,
                x,
                y,
                &[(-12, -3), (0, -9), (12, -3), (0, 3), (-12, -3)],
                ink,
            );
        }
        "ws.permissions" => {
            path(
                c,
                x,
                y,
                &[
                    (0, -11),
                    (10, -7),
                    (9, 3),
                    (6, 8),
                    (0, 12),
                    (-6, 8),
                    (-9, 3),
                    (-10, -7),
                    (0, -11),
                ],
                ink,
            );
            path(c, x, y, &[(-4, 0), (-1, 3), (5, -3)], ink);
        }
        "ws.usage" => {
            ring(c, x - 1, y + 1, 10, p);
            c.rect(x - 1, y - 10, 12, 11, 0, bg);
            path(c, x, y, &[(-1, -8), (-1, 1), (9, 1)], ink);
            for j in 0..9 {
                let span = [3, 5, 6, 7, 8, 8, 9, 9, 9][j as usize];
                c.rect(x + 2, y - 11 + j, span, 1, 0, accent);
            }
        }
        "addon.ssh" => {
            frame(c, x - 12, y - 10, 24, 20, p);
            path(c, x, y, &[(-7, -3), (6, -3), (3, -6)], ink);
            path(c, x, y, &[(7, 3), (-6, 3), (-3, 6)], ink);
        }
        "addon.agents" => {
            c.circle(x, y - 11, 2, ink);
            c.rect(x - 1, y - 10, 2, 5, 1, ink);
            c.rect(x - 13, y - 2, 26, 7, 3, accent);
            frame(c, x - 10, y - 7, 20, 18, p);
            for dx in [-4, 4] {
                c.rect(x + dx - 1, y - 2, 3, 5, 1, ink);
            }
            c.rect(x - 3, y + 5, 6, 2, 1, ink);
        }
        "addon.team" => {
            ring(c, x + 5, y - 5, 5, p);
            c.rect(x + 1, y + 2, 12, 9, 5, accent);
            c.rect(x + 2, y + 5, 8, 6, 3, bg);
            c.circle(x - 4, y - 5, 7, bg);
            ring(c, x - 4, y - 5, 6, p);
            c.rect(x - 13, y + 1, 18, 11, 5, bg);
            c.rect(x - 12, y + 2, 16, 9, 5, ink);
            c.rect(x - 9, y + 4, 10, 5, 3, bg);
        }
        "addon.mcp" => {
            for (dx, dy) in [(0, -8), (-8, 7), (8, 7)] {
                c.line(x, y, x + dx, y + dy, 2, ink);
                ring(c, x + dx, y + dy, 4, p);
            }
            c.circle(x, y, 3, accent);
        }
        "addon.plugins" => {
            c.rect(x - 11, y - 8, 19, 19, 3, ink);
            c.circle(x - 1, y - 9, 4, ink);
            c.circle(x + 9, y + 1, 4, ink);
            c.rect(x - 9, y - 6, 15, 15, 2, bg);
            c.circle(x - 1, y - 9, 2, bg);
            c.circle(x + 9, y + 1, 2, bg);
            c.circle(x - 11, y + 1, 5, ink);
            c.circle(x - 11, y + 1, 3, bg);
            c.rect(x - 16, y - 4, 5, 11, 0, bg);
            c.circle(x - 1, y + 11, 5, ink);
            c.circle(x - 1, y + 11, 3, bg);
            c.rect(x - 6, y + 11, 11, 6, 0, bg);
        }
        "addon.code" => {
            path(c, x, y, &[(-6, -6), (-12, 0), (-6, 6)], ink);
            path(c, x, y, &[(6, -6), (12, 0), (6, 6)], ink);
            c.line(x + 3, y - 10, x - 3, y + 10, 2, ink);
        }
        "addon.community" => {
            c.rect(x - 5, y - 4, 17, 13, 4, accent);
            path(c, x, y, &[(3, 8), (8, 11), (8, 7)], accent);
            frame(c, x - 12, y - 10, 19, 15, p);
            path(c, x, y, &[(-9, 4), (-9, 8), (-3, 4)], ink);
            for dx in [-7, -3, 1] {
                c.rect(x + dx, y - 4, 2, 3, 1, ink);
            }
        }
        _ => {
            for a in [-9, 1] {
                for b in [-9, 1] {
                    c.rect(x + a, y + b, 8, 8, 2, ink);
                }
            }
        }
    }
}
