//! Drag on a live or frozen frame. Keep selection coordinates in sensor space.
use pinea_sdk::*;

const X: i32 = 100;
const Y: i32 = 85;
const W: i32 = 440;
const H: i32 = 330;
fn region(x: i32, y: i32, dx: i32, dy: i32) -> Option<[i32; 4]> {
    if !(X..X + W).contains(&x) || !(Y..Y + H).contains(&y) {
        return None;
    }
    let a = (x + dx).clamp(X, X + W);
    let b = (y + dy).clamp(Y, Y + H);
    let w = (x - a).abs();
    let h = (y - b).abs();
    if w < 14 || h < 14 {
        return None;
    }
    Some([
        (x.min(a) - X) * 640 / W,
        (y.min(b) - Y) * 480 / H,
        w * 640 / W,
        h * 480 / H,
    ])
}
fn outline(c: &mut Canvas, r: [i32; 4], ink: &str) {
    let [a, b, w, h] = r;
    let (l, t) = (X + a.clamp(0, 640) * W / 640, Y + b.clamp(0, 480) * H / 480);
    let (u, v) = (
        X + (a + w).clamp(0, 640) * W / 640,
        Y + (b + h).clamp(0, 480) * H / 480,
    );
    for (i, j, k, n) in [(l, t, u, t), (l, v, u, v), (l, t, l, v), (u, t, u, v)] {
        c.line(i, j, k, n, 3, ink);
    }
}

#[derive(Default)]
struct Tracker {
    started: bool,
    ready: bool,
    failed: bool,
    paused: bool,
    selected: Option<[i32; 4]>,
    drag: Option<[i32; 4]>,
    confidence: i32,
}
impl Tracker {
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back | Event::Tap(0..=83, 0..=79) => Action::Home,
            Event::Tick(_) if !self.started => {
                self.started = true;
                Action::Request("model".into(), "mixformer".into())
            }
            Event::Tap(444..=630, 12..=80) if self.failed => {
                *self = Self::default();
                Action::Redraw
            }
            Event::Tap(444..=630, 12..=80) if self.ready => {
                self.paused = !self.paused;
                Action::Request("freeze".into(), if self.paused { "1" } else { "0" }.into())
            }
            Event::Tap(439..=626, 421..=461) if self.ready => {
                self.selected = None;
                self.drag = None;
                Action::Request("reset".into(), String::new())
            }
            Event::Swipe(x, y, dx, dy) if self.ready => {
                self.drag = None;
                if let Some([a, b, w, h]) = region(*x, *y, *dx, *dy) {
                    self.selected = Some([a, b, w, h]);
                    self.confidence = 1000;
                    self.paused = false;
                    Action::Request("select".into(), format!("{a} {b} {w} {h}"))
                } else {
                    Action::Redraw
                }
            }
            Event::Data(k, v) if k == "frame" || k == "drag" => {
                let a: Vec<i32> = v
                    .split_whitespace()
                    .take(5)
                    .filter_map(|i| i.parse::<i32>().ok())
                    .map(|i| i.clamp(-8192, 8192))
                    .collect();
                if k == "drag" {
                    self.drag = if a.len() == 4 {
                        region(a[0], a[1], a[2], a[3])
                    } else {
                        None
                    };
                } else {
                    self.ready = true;
                    if a.len() == 5 {
                        self.selected = Some([a[0], a[1], a[2], a[3]]);
                        self.confidence = a[4];
                    }
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "vision" => {
                self.failed = v == "error";
                if self.failed {
                    self.ready = false;
                }
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn draw(&self, c: &mut Canvas) {
        c.header(
            "自学习跟踪",
            if self.failed {
                "重试"
            } else if self.paused {
                "继续"
            } else {
                "暂停"
            },
        );
        c.card(18, 85, 604, 330);
        if !self.ready {
            c.center(
                320,
                240,
                if self.failed {
                    "暂时无法使用相机或模型"
                } else {
                    "正在加载 MixFormerV2"
                },
                22,
                TEXT,
                560,
            );
            return;
        }
        c.media(X, Y, W, H, "@camera", false);
        let mut text = "在画面里拖动，框选目标".to_string();
        if let Some(r) = self.selected {
            let lost = self.confidence < 500;
            outline(c, r, if lost { AMBER } else { MINT });
            text = if lost {
                "未找到目标，可重新框选".into()
            } else {
                format!("跟踪中    {}%", self.confidence / 10)
            };
        }
        if let Some(r) = self.drag {
            outline(c, r, TEXT);
            text = "松手开始跟踪".into();
        }
        c.text(28, 443, &text, 19, TEXT, 387);
        c.button(443, 423, 180, 38, "重新选择", false);
    }
}
pinea_sdk::application!(Tracker, "self_learn_tracker", Tracker::default());

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selection() {
        assert_eq!(region(140, 110, 80, 60), region(220, 170, -80, -60));
        assert_eq!(region(100, 85, 520, 450), Some([0, 0, 640, 480]));
        assert!(region(0, 0, 200, 220).is_none());
        assert!(region(120, 130, 3, 100).is_none());
    }
    #[test]
    fn reselect() {
        let mut p = Tracker::default();
        p.event(&Event::Data("frame".into(), "".into()));
        p.event(&Event::Tap(526, 49));
        assert!(p.paused);
        assert!(matches!(
            p.event(&Event::Swipe(310, 182, -70, 118)),
            Action::Request(_, _)
        ));
        assert!(!p.paused);
        p.event(&Event::Tap(519, 433));
        assert!(p.selected.is_none());
    }
}
