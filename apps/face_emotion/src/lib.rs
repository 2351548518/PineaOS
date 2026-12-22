//! Local seven-class expression scores. No person matching or cross-frame profiles.
const APP: &str = "face_emotion";
const TITLE: &str = "表情识别";
const HINT: &str = "表情分类仅供参考";
const MAX_FACES: usize = 512;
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

struct Score {
    label: String,
    value: i32,
}
impl Score {
    fn parse(item: &str) -> Option<Self> {
        let (name, n) = item.split_once(',')?;
        let value = n.parse::<i32>().ok().filter(|v| (0..=1000).contains(v))?;
        let label = match name.trim().to_ascii_lowercase().as_str() {
            "anger" | "angry" => "生气",
            "disgust" | "disgusted" => "厌恶",
            "fear" | "fearful" | "scared" => "害怕",
            "happy" | "happiness" => "开心",
            "neutral" => "平静",
            "sad" | "sadness" => "难过",
            "surprise" | "surprised" => "惊讶",
            _ => name,
        }
        .chars()
        .filter(|c| !c.is_control())
        .take(20)
        .collect::<String>();
        if label.is_empty() {
            return None;
        }
        Some(Self { label, value })
    }
    fn color(&self) -> &'static str {
        if self.value >= 500 {
            MINT
        } else {
            AMBER
        }
    }
    fn percent(&self) -> String {
        format!("{}%", (self.value + 5) / 10)
    }
}
struct Face {
    xywh: [i32; 4],
    scores: [Score; 7],
}
impl Face {
    fn parse(line: &str) -> Option<Self> {
        let mut fields = line.split('|');
        let mut xywh = [0; 4];
        let mut coords = fields.next()?.split_ascii_whitespace();
        for n in &mut xywh {
            *n = coords
                .next()?
                .parse::<i32>()
                .ok()
                .filter(|n| n.unsigned_abs() <= 8192)?;
        }
        if xywh[2] <= 0 || xywh[3] <= 0 || coords.next().is_some() {
            return None;
        }
        let scores: [Score; 7] = fields
            .take(8)
            .map(Score::parse)
            .collect::<Option<Vec<_>>>()?
            .try_into()
            .ok()?;
        Some(Self { xywh, scores })
    }
    fn best(&self) -> &Score {
        self.scores.iter().fold(
            &self.scores[0],
            |top, s| if s.value > top.value { s } else { top },
        )
    }
    fn draw(&self, c: &mut Canvas, p: &Preview) {
        let [x, y, w, h] = self.xywh;
        let (l, t) = p.project(x, y);
        let (r, b) = p.project(x + w, y + h);
        let (l, t) = (l.max(p.x), t.max(p.y));
        let (r, b) = (r.min(p.x + p.w - 1), b.min(p.y + p.h - 1));
        if l >= r || t >= b {
            return;
        }
        let top = self.best();
        for (a, b, x, y) in [(l, t, r, t), (r, t, r, b), (r, b, l, b), (l, b, l, t)] {
            c.line(a, b, x, y, 2, top.color());
        }
        let w = p.w.min(114);
        let (x, y) = (
            l.min(p.x + p.w - w),
            (t - 25).clamp(p.y, (p.y + p.h - 24).max(p.y)),
        );
        c.rect(x, y, w, 24, 6, BG);
        c.center(
            x + w / 2,
            y + 12,
            &format!("{} {}", top.label, top.percent()),
            15,
            top.color(),
            w - 6,
        );
    }
}
impl Viewer {
    fn details(&self, c: &mut Canvas, p: &Preview) {
        if !self.clean {
            for face in &self.faces {
                face.draw(c, p);
            }
        }
        if let Some(first) = self.faces.first() {
            c.media(434, 99, 58, 58, "@first", false);
            c.text(504, 114, "首张面孔", 18, TEXT, 112);
            c.text(504, 141, "七类表情", 15, DIM, 112);
            for (i, s) in first.scores.iter().enumerate() {
                let y = 178 + 35 * i as i32;
                c.text(433, y, &s.label, 16, TEXT, 52);
                c.rect(487, y - 4, 72, 9, 4, "#436473");
                let w = (s.value * 72 + 500) / 1000;
                if w > 0 {
                    c.rect(487, y - 4, w, 9, 4, s.color());
                }
                c.center(591, y, &s.percent(), 15, s.color(), 56);
            }
        } else {
            c.center(522, 215, "未检测到面孔", 20, TEXT, 190);
            c.center(522, 251, "请正对镜头", 16, DIM, 185);
            c.center(522, 281, "并保持光线充足", 16, DIM, 185);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const ROW: &str =
        "2 14 86 75|angry,30|disgust,10|fear,10|happy,830|neutral,80|sad,20|surprise,20";
    #[test]
    fn seven_values_and_confidence() {
        let f = Face::parse(ROW).unwrap();
        assert_eq!(f.best().label, "开心");
        assert_eq!(f.best().percent(), "83%");
        assert_eq!(f.best().color(), MINT);
        assert_eq!(f.scores[0].color(), AMBER);
        assert!(Face::parse(&ROW.replace("830", "1001")).is_none());
        assert!(Face::parse("0 7 54 90|happy,502").is_none());
    }
    #[test]
    fn local_overlay_and_pause() {
        let mut v = Viewer::new();
        assert_eq!(
            v.event(&Event::Tick(0)),
            Action::Request("model".into(), APP.into())
        );
        v.frame(&format!("320 240 12\n{ROW}\n{ROW}"));
        assert_eq!(v.faces.len(), 2);
        v.draw(&mut Canvas::new());
        v.event(&Event::Tap(120, 208));
        assert!(v.clean);
        assert_eq!(
            v.event(&Event::Tap(510, 55)),
            Action::Request("freeze".into(), "1".into())
        );
        assert_eq!(
            v.event(&Event::Data("frame".into(), "640 480 99".into())),
            Action::None
        );
        assert_eq!(v.faces.len(), 2);
        assert_eq!(
            v.event(&Event::Tap(510, 55)),
            Action::Request("freeze".into(), "0".into())
        );
        v.event(&Event::Data("frame".into(), "640 480 99".into()));
        assert!(v.faces.is_empty());
        assert_eq!(v.event(&Event::Back), Action::Home);
    }
}
