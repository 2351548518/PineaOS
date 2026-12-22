//! Local mobilenetv2 viewer. Timings for one completed frame, in microseconds.
use pinea_sdk::*;
const MODEL: &str = "mobilenetv2";

struct Page {
    started: bool,
    ready: bool,
    failed: bool,
    paused: bool,
    show: bool,
    dims: [i32; 2],
    times: [u64; 6],
    best: Option<(u32, String)>,
}

fn header(data: &str) -> Option<([i32; 2], [u64; 6])> {
    let mut f = data.split_ascii_whitespace();
    let mut dims = [0; 2];
    for n in &mut dims {
        *n = f.next()?.parse().ok()?;
        if !(1..=4096).contains(n) {
            return None;
        }
    }
    let mut times = [0; 6];
    for n in &mut times {
        *n = f.next()?.parse().ok()?;
    }
    if f.next().is_some() || times[5] > 1 {
        return None;
    }
    Some((dims, times))
}

fn text(s: &str) -> String {
    s.chars().filter(|c| !c.is_control()).take(96).collect()
}

impl Page {
    fn new() -> Self {
        Self {
            started: false,
            ready: false,
            failed: false,
            paused: false,
            show: true,
            dims: [640, 480],
            times: [0; 6],
            best: None,
        }
    }
    fn start(&mut self) -> Action {
        self.started = true;
        self.ready = false;
        self.failed = false;
        self.paused = false;
        Action::Request("model".into(), MODEL.into())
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
            Event::Tap(18..=456, 90..=421) if self.ready => {
                self.show = !self.show;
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
                let mut lines = v.lines();
                let Some((dims, times)) = lines.next().and_then(header) else {
                    return Action::None;
                };
                self.dims = dims;
                self.times = times;
                self.best = lines.next().and_then(|line| {
                    let (value, label) = line.split_once('|')?;
                    let score = value.parse::<u32>().ok()?;
                    if score > 1000 {
                        return None;
                    }
                    Some((score, text(label)))
                });
                self.ready = true;
                Action::Redraw
            }
            _ => Action::None,
        }
    }

    fn metrics(&self, c: &mut Canvas) {
        let [capture, infer, show, total, period, exact] = self.times;
        c.card(466, 92, 156, 330);
        c.center(544, 119, "上一帧 · ms", 16, DIM, 144);
        let phases = [
            ("取景与裁剪", capture),
            ("推理", infer),
            (
                if exact == 1 {
                    "绘制与提交"
                } else {
                    "显示与调度"
                },
                show,
            ),
            ("总计", total),
        ];
        for (i, (label, us)) in phases.iter().enumerate() {
            let y = 151 + 57 * i as i32;
            c.center(544, y, label, 15, DIM, 144);
            let value = if period == 0 {
                "—".to_owned()
            } else {
                format!("{:.2}", *us as f64 / 1000.)
            };
            c.center(544, y + 24, &value, 19, TEXT, 144);
        }
        let fps = if self.paused {
            "已暂停".into()
        } else if period > 0 {
            format!("{:.1} fps", 1_000_000. / period as f64)
        } else {
            "等待下一帧".into()
        };
        c.center(544, 393, &fps, 18, MINT, 144);
    }

    fn draw(&self, c: &mut Canvas) {
        c.header(
            "AI 分类器",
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
                    "模型或镜头不可用"
                } else {
                    "正在加载本地模型"
                },
                23,
                TEXT,
                550,
            );
            c.center(320, 264, MODEL, 19, DIM, 550);
            return;
        }
        self.metrics(c);
        let [sw, sh] = self.dims;
        let scale = (436. / sw as f32).min(328. / sh as f32);
        let (w, h) = (
            (sw as f32 * scale).round() as i32,
            (sh as f32 * scale).round() as i32,
        );
        let (x, y) = (237 - w / 2, 257 - h / 2);
        c.media(x, y, w, h, "@camera", false);
        if self.show {
            // The camera-to-model FIT_COVER transformation crops the middle square.
            let side = w.min(h);
            let (l, t) = (x + (w - side) / 2, y + (h - side) / 2);
            let (r, b) = (l + side - 1, t + side - 1);
            for (a, b, u, v) in [(l, t, r, t), (l, b, r, b), (l, t, l, b), (r, t, r, b)] {
                c.line(a, b, u, v, 2, TEXT);
            }
        }
        if let Some((score, name)) = &self.best {
            c.text(22, 447, name, 18, TEXT, 470);
            c.center(
                549,
                447,
                &format!("{:.1}%", *score as f32 / 10.),
                21,
                MINT,
                140,
            );
        } else {
            c.text(22, 447, "请将主体置于画面中央", 18, DIM, 560);
        }
    }
}

pinea_sdk::application!(Page, "classifier", Page::new());

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn real_frame_packet_and_pause_contract() {
        let mut p = Page::new();
        assert_eq!(
            p.event(&Event::Tick(10)),
            Action::Request("model".into(), MODEL.into())
        );
        p.event(&Event::Data(
            "frame".into(),
            "640 480 2200 4500 3300 10000 14500 1\n931|apple".into(),
        ));
        assert_eq!(p.times, [2200, 4500, 3300, 10000, 14500, 1]);
        assert_eq!(p.best, Some((931, "apple".into())));
        assert_eq!(
            p.event(&Event::Tap(520, 44)),
            Action::Request("freeze".into(), "1".into())
        );
        assert_eq!(
            p.event(&Event::Data("frame".into(), "320 320 0 0 0 0 0 0".into())),
            Action::None
        );
        assert_eq!(
            p.event(&Event::Tap(520, 44)),
            Action::Request("freeze".into(), "0".into())
        );
        p.event(&Event::Tap(220, 200));
        assert!(!p.show);
        assert_eq!(p.event(&Event::Back), Action::Home);
    }

    #[test]
    fn malformed_header_is_rejected_and_retry_reopens() {
        let mut p = Page::new();
        assert!(header("0 480 1 1 1 1 1 1").is_none());
        assert!(header("640 480 1 1 x 1 1 1").is_none());
        p.event(&Event::Data("vision".into(), "error".into()));
        assert_eq!(
            p.event(&Event::Tap(520, 44)),
            Action::Request("model".into(), MODEL.into())
        );
    }
}
