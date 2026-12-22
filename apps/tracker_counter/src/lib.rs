//! Person counter, reproducing the original ten-frame ROI crossing rule.
use pinea_sdk::*;
use std::collections::VecDeque;

const COLORS: [&str; 8] = [
    MINT, AMBER, "#FFA9C4", "#AACBFF", "#70E2FF", "#FFE571", "#CEBCFF", "#B6FF93",
];

struct Track {
    id: u32,
    score: i32,
    bounds: [i32; 4],
    points: Vec<(i32, i32)>,
}
impl Track {
    fn parse(line: &str) -> Option<Self> {
        let mut fields = line.split_ascii_whitespace();
        let id = fields.next()?.parse().ok()?;
        let mut number = || {
            fields
                .next()?
                .parse::<i32>()
                .ok()
                .filter(|&n| n.unsigned_abs() <= 8192)
        };
        let score = number()?.clamp(0, 1000);
        let [x, y, w, h] = [number()?, number()?, number()?, number()?];
        if w <= 0 || h <= 0 {
            return None;
        }
        let mut points = Vec::with_capacity(10);
        while let Some(raw) = fields.next() {
            let a = raw.parse::<i32>().ok()?;
            let b = fields.next()?.parse::<i32>().ok()?;
            if points.len() >= 9 || a.unsigned_abs() > 8192 || b.unsigned_abs() > 8192 {
                return None;
            }
            points.push((a, b));
        }
        points.push((x + w / 2, y + h / 2));
        Some(Self {
            id,
            score,
            bounds: [x, y, w, h],
            points,
        })
    }
    fn crossed(&self, w: i32, h: i32) -> bool {
        let top = h - h / 2;
        let bottom = top + h / 9;
        let Some((&(x, y), previous)) = self.points.split_last() else {
            return false;
        };
        (0..=w).contains(&x)
            && y > bottom
            && previous
                .iter()
                .any(|&(u, v)| (0..=w).contains(&u) && (top..=bottom).contains(&v))
    }
}

struct Counter {
    started: bool,
    ready: bool,
    failed: bool,
    paused: bool,
    trails: bool,
    src: [i32; 2],
    ms: u32,
    total: usize,
    tracks: Vec<Track>,
    counted: VecDeque<u32>,
    down: u64,
}

impl Counter {
    fn new() -> Self {
        Self {
            started: false,
            ready: false,
            failed: false,
            paused: false,
            trails: true,
            src: [640, 480],
            ms: 0,
            total: 0,
            tracks: Vec::new(),
            counted: VecDeque::new(),
            down: 0,
        }
    }

    fn start(&mut self) -> Action {
        self.started = true;
        self.failed = false;
        self.ready = false;
        self.paused = false;
        // ByteTrack may reuse IDs after a new model session.
        self.counted.clear();
        Action::Request("model".into(), "tracker yolo11s".into())
    }

    fn frame(&mut self, data: &str) -> Option<()> {
        let mut lines = data.lines();
        let mut header = lines.next()?.split_ascii_whitespace();
        let w: i32 = header.next()?.parse().ok()?;
        let h: i32 = header.next()?.parse().ok()?;
        let ms = header.next()?.parse().ok()?;
        if !(1..=4096).contains(&w) || !(1..=4096).contains(&h) {
            return None;
        }
        self.total = lines.next()?.parse().ok()?;
        self.src = [w, h];
        self.ms = ms;
        self.tracks.clear();
        for track in lines.take(128).filter_map(Track::parse) {
            if track.crossed(w, h) && !self.counted.contains(&track.id) {
                self.down = self.down.saturating_add(1);
                self.counted.push_back(track.id);
                if self.counted.len() > 500 {
                    self.counted.drain(..300);
                }
            }
            self.tracks.push(track);
        }
        self.ready = true;
        Some(())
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
            Event::Tap(18..=622, 90..=455) if self.ready => {
                self.trails = !self.trails;
                Action::Redraw
            }
            Event::Data(k, v) if k == "vision" => {
                self.failed = v == "error";
                if self.failed {
                    self.ready = false;
                    self.paused = false;
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "frame" && !self.paused && !self.failed => {
                if self.frame(v).is_some() {
                    Action::Redraw
                } else {
                    Action::None
                }
            }
            _ => Action::None,
        }
    }

    fn draw(&self, c: &mut Canvas) {
        c.header(
            "跟踪计数",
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
                213,
                if self.failed {
                    "跟踪器或镜头不可用"
                } else {
                    "正在加载本地模型"
                },
                24,
                TEXT,
                560,
            );
            c.center(320, 268, "YOLO11s  ·  ByteTrack", 18, DIM, 560);
            return;
        }
        c.rect(237, 20, 191, 54, 20, CARD);
        c.center(332, 47, &format!("向下通过  {}", self.down), 19, MINT, 176);
        let [sw, sh] = self.src;
        let scale = (608.0 / sw as f32).min(337.0 / sh as f32);
        let (w, h) = (
            (sw as f32 * scale).round() as i32,
            (sh as f32 * scale).round() as i32,
        );
        let (x, y) = (320 - w / 2, 256 - h / 2);
        let pos = |(a, b): (i32, i32)| {
            (
                x + (a.clamp(0, sw) as f32 * scale).round() as i32,
                y + (b.clamp(0, sh) as f32 * scale).round() as i32,
            )
        };
        c.media(x, y, w, h, "@camera", false);
        let top = sh - sh / 2;
        let border = |c: &mut Canvas, a: i32, b: i32, d: i32, e: i32, ink: &str| {
            c.line(a, b, d, b, 2, ink);
            c.line(a, e, d, e, 2, ink);
            c.line(a, b, a, e, 2, ink);
            c.line(d, b, d, e, 2, ink);
        };
        border(
            c,
            x,
            pos((0, top)).1,
            x + w,
            pos((0, top + sh / 9)).1,
            "#FFE571",
        );
        for t in &self.tracks {
            let ink = COLORS[t.id as usize % COLORS.len()];
            let [a, b, d, e] = t.bounds;
            let (l, u) = pos((a, b));
            let (r, v) = pos((a + d, b + e));
            border(c, l, u, r, v, ink);
            if self.trails {
                for pair in t.points.windows(2) {
                    let (p, q) = pos(pair[0]);
                    let (s, t) = pos(pair[1]);
                    c.line(p, q, s, t, 2, ink);
                }
            }
            let (tx, ty) = (
                l.min(x + w - 122).max(x),
                (u - 23).max(y).min((y + h - 23).max(y)),
            );
            c.rect(tx, ty, 122, 23, 6, BG);
            c.text(
                tx + 4,
                ty + 12,
                &format!("#{}  {:.0}%", t.id, t.score as f32 / 10.0),
                15,
                ink,
                114,
            );
        }
        c.circle(27, 446, 5, if self.paused { AMBER } else { MINT });
        c.text(
            46,
            446,
            &format!(
                "有效 {} / 总计 {}    {} ms",
                self.tracks.len(),
                self.total,
                self.ms
            ),
            16,
            TEXT,
            344,
        );
        c.center(
            500,
            446,
            if self.paused {
                "已暂停"
            } else if self.trails {
                "轻触隐藏轨迹"
            } else {
                "轻触显示轨迹"
            },
            16,
            DIM,
            226,
        );
    }
}
pinea_sdk::application!(Counter, "tracker_counter", Counter::new());

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn downward_crossing_uses_prior_centers_and_deduplicates() {
        let mut c = Counter::new();
        let sample = "320 225 12\n3\n88 950 10 140 20 20 20 113\n9 920 30 100 20 20 40 120\n";
        c.frame(sample).unwrap();
        c.frame(sample).unwrap();
        assert_eq!((c.total, c.tracks.len(), c.down), (3, 2, 1));
        c.frame("320 225 13\n2\n9 930 30 150 20 20 40 138").unwrap();
        assert_eq!(c.down, 2);
    }
    #[test]
    fn missing_band_lateral_and_incomplete_samples_never_count() {
        let mut c = Counter::new();
        c.frame("320 224 1\n4\n1 808 10 160 10 10 15 90\n2 820 330 150 10 10 320 120\n3 999 10 143 10 10 20\n4 998 10 150 10 10 -1 131").unwrap();
        assert_eq!(c.down, 0);
        assert_eq!(c.tracks.len(), 3);
    }
    #[test]
    fn pause_resume_and_retry() {
        let mut c = Counter::new();
        assert!(matches!(c.event(&Event::Tick(0)), Action::Request(..)));
        c.frame("320 224 1\n0").unwrap();
        assert_eq!(
            c.event(&Event::Tap(510, 40)),
            Action::Request("freeze".into(), "1".into())
        );
        assert_eq!(
            c.event(&Event::Tap(510, 40)),
            Action::Request("freeze".into(), "0".into())
        );
        c.event(&Event::Data("vision".into(), "error".into()));
        assert_eq!(
            c.event(&Event::Tap(510, 40)),
            Action::Request("model".into(), "tracker yolo11s".into())
        );
        assert_eq!(c.event(&Event::Back), Action::Home);
    }
}
