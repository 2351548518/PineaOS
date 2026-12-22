//! A shared, local-only camera viewer. No capture files and no network interfaces.
//! Model selection, track history, thresholds and overlay geometry live here.
use crate::{Canvas, Event, Action, TEXT, DIM, MINT, AMBER, BG};
use std::collections::VecDeque;
#[derive(Clone, Copy, PartialEq)]
pub enum Mode {
    Depth,
    Pose,
    Classify,
    Mask,
    Oriented,
    Ocr,
    Hands,
}
struct Object {
    label: String,
    score: f32,
    box_xywh: [i32; 4],
    points: Vec<i32>,
    id: usize,
    angle: i32,
}
pub struct Profile {
    pub mode: Mode,
    pub title: &'static str,
    pub model: &'static str,
    pub thresholds: [f32; 3],
    pub describe: Option<fn(&[i32]) -> String>,
}
pub struct Vision {
    thresholds: [f32; 3],
    describe: Option<fn(&[i32]) -> String>,
    mode: Mode,
    title: &'static str,
    model: &'static str,
    started: bool,
    paused: bool,
    failed: bool,
    ready: bool,
    now: u64,
    period: u64,
    objects: Vec<Object>,
    src: [i32; 2],
    trails: [VecDeque<(i32, i32)>; 2],
    last: [u64; 2],
    show: bool,
}
fn parse_object(row: &str) -> Option<Object> {
    let mut items = row.splitn(5, '|');
    let info = items
        .next()?
        .split_ascii_whitespace()
        .map(str::parse::<i32>)
        .collect::<Result<Vec<_>, _>>()
        .ok()?;
    if info.len() != 7 || info.iter().any(|&v| v.unsigned_abs() > 16384) {
        return None;
    }
    let points: Vec<i32> = items
        .next()?
        .split_ascii_whitespace()
        .take(128)
        .filter_map(|x| x.parse::<i32>().ok())
        .map(|x| x.clamp(-8192, 8192))
        .collect();
    let label = items
        .next()?
        .chars()
        .filter(|c| !c.is_control())
        .take(90)
        .collect();
    Some(Object {
        label,
        score: info[4] as f32 / 1000.,
        box_xywh: [info[0], info[1], info[2], info[3]],
        points,
        id: info[5].max(0) as usize,
        angle: info[6],
    })
}
impl Vision {
    pub fn new(p: Profile) -> Self {
        Self {
            mode: p.mode,
            title: p.title,
            model: p.model,
            thresholds: p.thresholds,
            describe: p.describe,
            started: false,
            paused: false,
            failed: false,
            ready: false,
            now: 0,
            period: 0,
            objects: Vec::new(),
            src: [640, 480],
            trails: Default::default(),
            last: [0; 2],
            show: true,
        }
    }
    fn start(&mut self) -> Action {
        self.started = true;
        self.failed = false;
        let method = match self.mode {
            Mode::Depth => "depth",
            Mode::Ocr => "ocr",
            Mode::Hands => "hands",
            Mode::Mask => "mask",
            Mode::Oriented => "obb",
            Mode::Classify => "classify",
            Mode::Pose => "pose",
        };
        let [a, b, c] = self.thresholds;
        let params = format!("{a} {b} {c}");
        Action::Request(
            "model".into(),
            format!("{} {} {}", method, self.model, params),
        )
    }
    pub fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back | Event::Tap(0..=83, 0..=79) => return Action::Home,
            Event::Tick(ms) => {
                self.now = *ms;
                if !self.started {
                    return self.start();
                }
            }
            Event::Tap(442..=630, 10..=80) => {
                if self.failed {
                    return self.start();
                }
                if self.ready {
                    self.paused = !self.paused;
                    return Action::Request(
                        "freeze".into(),
                        if self.paused { "1" } else { "0" }.into(),
                    );
                }
            }
            Event::Tap(18..=622, 90..=456) if self.ready => {
                self.show = !self.show;
                return Action::Redraw;
            }
            Event::Data(k, v) if k == "frame" && !self.paused => {
                let mut rows = v.lines();
                let Some(header) = rows.next() else {
                    return Action::None;
                };
                let v = header
                    .split_ascii_whitespace()
                    .filter_map(|v| v.parse::<u32>().ok())
                    .collect::<Vec<_>>();
                if v.len() != 3 || !(1..=4096).contains(&v[0]) || !(1..=4096).contains(&v[1]) {
                    return Action::None;
                }
                self.src = [v[0] as i32, v[1] as i32];
                self.period = (self.period * 3 + v[2] as u64) / 4;
                self.objects.clear();
                for row in rows.take(48) {
                    if let Some(mut o) = parse_object(row) {
                        if self.mode == Mode::Hands && o.id < 2 && o.points.len() >= 34 {
                            let t = &mut self.trails[o.id];
                            if self.now.saturating_sub(self.last[o.id]) > 3000 {
                                t.clear()
                            }
                            if t.len() >= 10 {
                                t.pop_front();
                            }
                            t.push_back((o.points[32], o.points[33]));
                            self.last[o.id] = self.now;
                        }
                        if self.mode == Mode::Classify && o.points.len() == 34 {
                            if let Some(label) = self.describe {
                                o.label = label(&o.points).replace('\n', " · ");
                            }
                        }
                        self.objects.push(o)
                    }
                }
                for i in 0..2 {
                    if self.now.saturating_sub(self.last[i]) > 3000 {
                        self.trails[i].clear();
                    }
                }
                self.ready = true;
                return Action::Redraw;
            }
            Event::Data(k, v) if k == "vision" => {
                self.failed = v == "error";
                if self.failed {
                    self.ready = false;
                    self.paused = false
                }
                return Action::Redraw;
            }
            _ => {}
        }
        Action::None
    }
    pub fn draw(&self, c: &mut Canvas) {
        c.header(
            self.title,
            if self.failed {
                "重试"
            } else if self.paused {
                "继续"
            } else {
                "暂停"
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
            c.center(320, 270, self.model, 18, DIM, 560);
            return;
        }
        let [sw, sh] = self.src;
        let k = (608. / sw as f32).min(337. / sh as f32);
        let (w, h) = (
            (sw as f32 * k).round() as i32,
            (sh as f32 * k).round() as i32,
        );
        let (x, y) = (320 - w / 2, 256 - h / 2);
        let pos = |a: i32, b: i32| {
            (
                x + (a as f32 * k).round() as i32,
                y + (b as f32 * k).round() as i32,
            )
        };
        c.media(x, y, w, h, "@camera", false);
        if self.show {
            for ob in &self.objects {
                let [a, b, d, e] = ob.box_xywh;
                let (mut left, mut top) = pos(a, b);
                let (right, bottom) = pos(a + d, b + e);
                let ink = if ob.id % 2 == 1 { AMBER } else { MINT };
                if matches!(self.mode, Mode::Oriented | Mode::Ocr) && ob.points.len() >= 8 {
                    for j in 0..4 {
                        let n = (j + 1) % 4;
                        let (u, v) = pos(ob.points[j * 2], ob.points[j * 2 + 1]);
                        let (s, t) = pos(ob.points[n * 2], ob.points[n * 2 + 1]);
                        c.line(u, v, s, t, 2, ink);
                        if j == 0 {
                            left = u;
                            top = v;
                        }
                    }
                } else if self.mode != Mode::Hands {
                    for (i, j, k, l) in [
                        (left, top, right, top),
                        (right, top, right, bottom),
                        (right, bottom, left, bottom),
                        (left, bottom, left, top),
                    ] {
                        c.line(i, j, k, l, 2, ink)
                    }
                } else if ob.points.len() >= 37 {
                    (left, top) = pos(ob.points[0], ob.points[1]);
                    let (u, v) = pos(
                        (ob.points[8] + ob.points[35]) / 2,
                        (ob.points[9] + ob.points[36]) / 2,
                    );
                    c.text(u, v, &format!("{}°", ob.angle), 17, TEXT, 78);
                }
                let text = if self.mode == Mode::Ocr {
                    ob.label.clone()
                } else {
                    format!("{}  {:.0}%", ob.label, ob.score * 100.)
                };
                let n = ((text.chars().count() as i32) * 15 + 12).clamp(58, w.max(58));
                let (ox, oy) = (
                    left.clamp(x, (x + w - n).max(x)),
                    (top - 24).clamp(y, (y + h - 24).max(y)),
                );
                c.rect(ox, oy, n, 24, 6, BG);
                c.text(ox + 6, oy + 12, &text, 15, ink, n - 10);
            }
            for (i, t) in self.trails.iter().enumerate() {
                for (&(u, v), &(a, b)) in t.iter().zip(t.iter().skip(1)) {
                    let (x, y) = pos(u, v);
                    let (s, t) = pos(a, b);
                    c.line(x, y, s, t, 2, if i == 0 { MINT } else { AMBER });
                }
            }
            if let (Some(&(u, v)), Some(&(a, b))) = (self.trails[0].back(), self.trails[1].back()) {
                let (x, y) = pos(u, v);
                let (s, t) = pos(a, b);
                c.line(x, y, s, t, 2, "#FFE869")
            }
        }
        c.circle(27, 446, 5, if self.paused { AMBER } else { MINT });
        c.text(45, 446, self.model, 15, DIM, 310);
        let status = if self.paused {
            "画面暂停".to_string()
        } else if self.mode == Mode::Depth {
            format!("本地深度图   {} ms", self.period)
        } else {
            format!("{} 个目标   {} ms", self.objects.len(), self.period)
        };
        c.center(500, 446, &status, 16, TEXT, 234)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn viewer() {
        let mut p = Vision::new(Profile {
            mode: Mode::Hands,
            title: "手",
            model: "hand",
            thresholds: [0.7, 0.45, 0.8],
            describe: None,
        });
        assert!(matches!(p.event(&Event::Tick(1)), Action::Request(..)));
        for n in 1..=15 {
            p.event(&Event::Tick(10 * n));
            p.event(&Event::Data(
                "frame".into(),
                format!("640 480 50\n1 1 33 44 700 0 33|{}|L", "20 ".repeat(68)),
            ));
        }
        assert_eq!(p.trails[0].len(), 10);
        p.event(&Event::Tick(3400));
        p.event(&Event::Data("frame".into(), "640 480 55".into()));
        assert!(p.trails[0].is_empty());
        assert!(matches!(p.event(&Event::Tap(530, 42)), Action::Request(..)));
        assert!(p.paused);
        assert_eq!(p.event(&Event::Back), Action::Home);
    }
}
