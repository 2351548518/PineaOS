//! Local facial landmarks. The four point sets follow the bundled model's vertex order.
const APP: &str = "face_landmarks";
const TITLE: &str = "人脸关键点";
const HINT: &str = "轻点画面隐藏标注";
const MAX_FACES: usize = 4;
const COUNTS: [usize; 4] = [478, 146, 68, 5];
const SUB_146: [usize; 146] = [
    0, 1, 4, 5, 6, 7, 8, 10, 13, 14, 17, 21, 33, 37, 39, 40, 46, 52, 53, 54, 55, 58, 61, 63, 65,
    66, 67, 70, 78, 80, 81, 82, 84, 87, 88, 91, 93, 95, 103, 105, 107, 109, 127, 132, 133, 136,
    144, 145, 146, 148, 149, 150, 152, 153, 154, 155, 157, 158, 159, 160, 161, 162, 163, 168, 172,
    173, 176, 178, 181, 185, 191, 195, 197, 234, 246, 249, 251, 263, 267, 269, 270, 276, 282, 283,
    284, 285, 288, 291, 293, 295, 296, 297, 300, 308, 310, 311, 312, 314, 317, 318, 321, 323, 324,
    332, 334, 336, 338, 356, 361, 362, 365, 373, 374, 375, 377, 378, 379, 380, 381, 382, 384, 385,
    386, 387, 388, 389, 390, 397, 398, 400, 402, 405, 409, 415, 454, 466, 468, 469, 470, 471, 472,
    473, 474, 475, 476, 477,
];
const SUB_68: [usize; 68] = [
    162, 234, 93, 58, 172, 136, 149, 148, 152, 377, 378, 365, 397, 288, 323, 454, 389, 71, 63, 105,
    66, 107, 336, 296, 334, 293, 301, 168, 197, 5, 4, 75, 97, 2, 326, 305, 33, 160, 158, 133, 153,
    144, 362, 385, 387, 263, 373, 380, 61, 39, 37, 0, 267, 269, 291, 405, 314, 17, 84, 181, 78, 82,
    13, 312, 308, 317, 14, 87,
];
const SUB_5: [usize; 5] = [468, 473, 4, 61, 291];

use pinea_sdk::*;

pinea_sdk::application!(Viewer, APP, Viewer::new());

#[derive(Default)]
struct Viewer {
    started: bool,
    failed: bool,
    ready: bool,
    paused: bool,
    clean: bool,
    src: [i32; 2],
    latency: u32,
    faces: Vec<Face>,
    density: usize,
}
struct Preview {
    x: i32,
    y: i32,
    w: i32,
    h: i32,
    scale: f32,
}
impl Preview {
    fn project(&self, a: i32, b: i32) -> (i32, i32) {
        (
            self.x + (a as f32 * self.scale).round() as i32,
            self.y + (b as f32 * self.scale).round() as i32,
        )
    }
}
impl Viewer {
    fn new() -> Self {
        Self::default()
    }
    fn start(&mut self) -> Action {
        self.started = true;
        self.failed = false;
        self.paused = false;
        self.ready = false;
        self.faces.clear();
        Action::Request("model".into(), APP.into())
    }
    fn frame(&mut self, data: &str) -> Action {
        let mut rows = data.lines();
        let Some(head) = rows.next() else {
            return Action::None;
        };
        let mut fields = head.split_ascii_whitespace();
        let (Some(w), Some(h), Some(ms)) = (fields.next(), fields.next(), fields.next()) else {
            return Action::None;
        };
        let (Ok(w), Ok(h), Ok(ms)) = (w.parse::<i32>(), h.parse::<i32>(), ms.parse::<u32>()) else {
            return Action::None;
        };
        if !(16..=4096).contains(&w) || !(16..=4096).contains(&h) {
            return Action::None;
        }
        self.src = [w, h];
        self.latency = ms;
        self.faces.clear();
        self.faces
            .extend(rows.take(MAX_FACES).filter_map(Face::parse));
        self.ready = true;
        Action::Redraw
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back | Event::Tap(0..=83, 0..=79) => Action::Home,
            Event::Tick(_) if !self.started => self.start(),
            Event::Tap(442..=630, 10..=80) if self.failed => self.start(),
            Event::Tap(442..=630, 10..=80) if self.ready => {
                self.paused = !self.paused;
                Action::Request("freeze".into(), if self.paused { "1" } else { "0" }.into())
            }
            Event::Data(k, v) if k == "vision" => {
                self.failed = v == "error";
                if self.failed {
                    self.ready = false;
                    self.paused = false;
                    self.faces.clear();
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "frame" && !self.paused && !self.failed => self.frame(v),
            Event::Tap(14..=408, 88..=420) if self.ready => {
                self.clean = !self.clean;
                Action::Redraw
            }
            Event::Tap(436..=608, y) if self.ready => {
                for i in 0..4 {
                    let top = 136 + 60 * i as i32;
                    if (top..top + 52).contains(y) {
                        self.density = i;
                        return Action::Redraw;
                    }
                }
                Action::None
            }
            _ => Action::None,
        }
    }
    fn draw(&self, c: &mut Canvas) {
        c.header(
            TITLE,
            if self.failed {
                "重试"
            } else if self.paused {
                "继续"
            } else if self.ready {
                "暂停"
            } else {
                ""
            },
        );
        if !self.ready {
            c.card(18, 95, 604, 335);
            c.center(
                320,
                218,
                if self.failed {
                    "模型或相机不可用"
                } else {
                    "正在加载本地模型"
                },
                24,
                TEXT,
                560,
            );
            c.center(320, 270, APP, 18, DIM, 560);
            return;
        }
        let [sw, sh] = self.src;
        let scale = (394. / sw as f32).min(332. / sh as f32);
        let (w, h) = (
            (sw as f32 * scale).round() as i32,
            (sh as f32 * scale).round() as i32,
        );
        let p = Preview {
            x: 211 - w / 2,
            y: 254 - h / 2,
            w,
            h,
            scale,
        };
        c.card(14, 88, 394, 332);
        c.media(p.x, p.y, p.w, p.h, "@camera", false);
        c.card(420, 88, 204, 332);
        self.details(c, &p);
        c.circle(26, 447, 5, if self.paused { AMBER } else { MINT });
        c.text(
            44,
            447,
            if self.paused {
                "画面已暂停"
            } else if self.clean {
                "轻点画面显示标注"
            } else {
                HINT
            },
            16,
            DIM,
            330,
        );
        c.center(
            496,
            447,
            &format!("{} 张面孔   {} ms", self.faces.len(), self.latency),
            16,
            TEXT,
            249,
        );
    }
}

struct Face(Vec<[i32; 3]>);
impl Face {
    fn parse(line: &str) -> Option<Self> {
        let (xy, z) = line.split_once('|')?;
        let coord = |v: &str| v.parse::<i32>().ok().filter(|n| n.unsigned_abs() <= 16384);
        let mut xy = xy.split_ascii_whitespace();
        let mut z = z.split_ascii_whitespace();
        let mut points = Vec::with_capacity(478);
        for _ in 0..478 {
            points.push([coord(xy.next()?)?, coord(xy.next()?)?, coord(z.next()?)?]);
        }
        if xy.next().is_some() || z.next().is_some() {
            return None;
        }
        Some(Self(points))
    }
    fn sample(&self, density: usize) -> impl Iterator<Item = [i32; 3]> + '_ {
        (0..COUNTS[density]).map(move |i| {
            self.0[match density {
                1 => SUB_146[i],
                2 => SUB_68[i],
                3 => SUB_5[i],
                _ => i,
            }]
        })
    }
}
impl Viewer {
    fn details(&self, c: &mut Canvas, p: &Preview) {
        if !self.clean {
            for face in &self.faces {
                let (lo, hi) = face
                    .sample(self.density)
                    .fold((i32::MAX, i32::MIN), |(a, b), [_, _, z]| {
                        (a.min(z), b.max(z))
                    });
                for [u, v, z] in face.sample(self.density) {
                    let (x, y) = p.project(u, v);
                    let depth = (z - lo) * 4 / (hi - lo).max(1);
                    let r = if self.density == 0 {
                        1 + depth / 3
                    } else if self.density == 3 {
                        4 + depth / 2
                    } else {
                        2 + depth / 3
                    };
                    if x >= p.x + r && x < p.x + p.w - r && y >= p.y + r && y < p.y + p.h - r {
                        c.circle(x, y, r, if depth < 2 { "#8BCDFF" } else { MINT });
                    }
                }
            }
        }
        c.center(522, 112, "每张脸的关键点", 17, TEXT, 188);
        for (i, n) in COUNTS.iter().enumerate() {
            c.button(
                436,
                136 + 60 * i as i32,
                172,
                52,
                &format!("{n} 点"),
                self.density == i,
            );
        }
        c.center(522, 392, "最多同时检测 4 人", 15, DIM, 184);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn points() -> String {
        let xy = (0..478)
            .map(|i| format!("{i} 34"))
            .collect::<Vec<_>>()
            .join(" ");
        format!("{}|{}", xy, "0 ".repeat(478))
    }
    #[test]
    fn exact_landmark_groups() {
        let face = Face::parse(&points()).unwrap();
        for (i, count) in COUNTS.iter().enumerate() {
            let mut ids = face.sample(i).map(|p| p[0]).collect::<Vec<_>>();
            ids.sort_unstable();
            ids.dedup();
            assert_eq!(ids.len(), *count);
        }
        assert_eq!(
            face.sample(3).map(|p| p[0]).collect::<Vec<_>>(),
            [468, 473, 4, 61, 291]
        );
        assert!(Face::parse("1 2|3").is_none());
    }
    #[test]
    fn freeze_switch_and_retry() {
        let mut v = Viewer::new();
        assert_eq!(
            v.event(&Event::Tick(0)),
            Action::Request("model".into(), APP.into())
        );
        v.frame(&format!("640 480 22\n{}", (points() + "\n").repeat(5)));
        assert_eq!(v.faces.len(), 4);
        assert_eq!(
            v.event(&Event::Tap(500, 42)),
            Action::Request("freeze".into(), "1".into())
        );
        v.event(&Event::Tap(500, 341));
        assert_eq!(v.density, 3);
        assert_eq!(
            v.event(&Event::Data("frame".into(), "640 480 5".into())),
            Action::None
        );
        v.draw(&mut Canvas::new());
        v.event(&Event::Data("vision".into(), "error".into()));
        assert!(v.failed && v.faces.is_empty());
        assert_eq!(
            v.event(&Event::Tap(500, 42)),
            Action::Request("model".into(), APP.into())
        );
        assert_eq!(v.event(&Event::Back), Action::Home);
    }
}
