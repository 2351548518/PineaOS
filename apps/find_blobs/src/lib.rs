//! Live LAB viewer. UART is opt-in and reset on pause, failure or exit.
use pinea_sdk::*;

pinea_sdk::application!(Viewer, "find_blobs", Viewer::new());
const DEFAULT: [i32; 6] = [0, 100, 25, 127, 10, 127];
const N: usize = 7;
const LABELS: [&str; 6] = ["L 下", "L 上", "A 下", "A 上", "B 下", "B 上"];
const TITLE: &str = "色块识别";

#[derive(Clone, Copy, PartialEq)]
enum Mode {
    Start,
    Opening,
    Live,
    Failed,
}

struct Viewer {
    mode: Mode,
    paused: bool,
    binary: bool,
    uart: bool,
    selected: usize,
    lab: [i32; 6],
    cursor: Option<(i32, i32)>,
    sample: Option<[i32; 6]>,
    rows: Vec<[i32; N]>,
    note: &'static str,
    now: u64,
    until: u64,
}

fn limits(index: usize) -> (i32, i32) {
    if index < 2 {
        (0, 100)
    } else {
        (-128, 127)
    }
}
fn screen(x: i32, y: i32) -> (i32, i32) {
    (16 + x.clamp(0, 319) * 6 / 5, 88 + y.clamp(0, 239) * 6 / 5)
}
fn parse<const SIZE: usize>(row: &str) -> Option<[i32; SIZE]> {
    let mut fields = row.split_ascii_whitespace();
    let mut out = [0; SIZE];
    for slot in &mut out {
        let n = fields.next()?.parse::<i32>().ok()?;
        if !(-100000..=100000).contains(&n) {
            return None;
        }
        *slot = n;
    }
    fields.next().is_none().then_some(out)
}
fn valid(lab: [i32; 6]) -> bool {
    (0..6).step_by(2).all(|i| {
        let (lo, hi) = limits(i);
        lo <= lab[i] && lab[i] <= lab[i + 1] && lab[i + 1] <= hi
    })
}
fn request(key: &str, value: &str) -> Action {
    Action::Request(key.into(), value.into())
}

impl Viewer {
    fn new() -> Self {
        Self {
            mode: Mode::Start,
            paused: false,
            binary: false,
            selected: 2,
            lab: DEFAULT,
            uart: false,
            cursor: None,
            sample: None,
            rows: Vec::with_capacity(12),
            note: "",
            now: 0,
            until: 0,
        }
    }
    fn note(&mut self, s: &'static str) -> Action {
        self.note = s;
        self.until = self.now.saturating_add(2400);
        Action::Redraw
    }
    fn open(&mut self) -> Action {
        self.mode = Mode::Opening;
        self.paused = false;
        self.uart = false;
        self.binary = false;
        self.cursor = None;
        self.sample = None;
        self.rows.clear();
        self.note = "";
        request("color_open", "")
    }
    fn submit(&mut self) -> Action {
        let [l, h, a, b, x, y] = self.lab;
        self.note = "";
        request(
            "color_set",
            &format!("{} {l} {h} {a} {b} {x} {y}", self.binary as u8),
        )
    }
    fn set(&mut self, n: i32) -> Action {
        let i = self.selected;
        let (lo, hi) = limits(i);
        let value = if i % 2 == 0 {
            n.clamp(lo, self.lab[i + 1])
        } else {
            n.clamp(self.lab[i - 1], hi)
        };
        if self.lab[i] == value {
            return Action::None;
        }
        self.lab[i] = value;
        self.submit()
    }
    fn adjust(&mut self, x: i32) -> Action {
        let (lo, hi) = limits(self.selected);
        self.set(lo + ((x.clamp(80, 336) - 80) * (hi - lo) + 128) / 256)
    }
    fn pick_thresholds(&mut self) -> Action {
        let Some(sample) = self.sample else {
            return self.note("先点画面取色");
        };
        for (channel, margin) in [12, 18, 18].into_iter().enumerate() {
            let (lo, hi) = limits(channel * 2);
            let value = sample[3 + channel];
            self.lab[channel * 2] = (value - margin).max(lo);
            self.lab[channel * 2 + 1] = (value + margin).min(hi);
        }
        self.submit()
    }
    fn data(&mut self, key: &str, val: &str) -> Action {
        match key {
            "color" => {
                if let Some(lab) = parse::<6>(val).filter(|a| valid(*a)) {
                    self.lab = lab;
                    self.mode = Mode::Live;
                } else {
                    self.rows.clear();
                    self.cursor = None;
                    self.sample = None;
                    self.uart = false;
                    self.mode = Mode::Failed;
                }
            }
            "frame" | "color_preview" if self.mode == Mode::Live => {
                self.rows.clear();
                if val.len() <= 2048 {
                    self.rows
                        .extend(val.lines().take(12).filter_map(parse::<N>));
                }
            }
            "color_pixel" if self.mode == Mode::Live => {
                self.sample = parse::<6>(val).filter(|s| {
                    s[..3].iter().all(|x| (0..=255).contains(x))
                        && (0..=100).contains(&s[3])
                        && s[4..].iter().all(|x| (-128..=127).contains(x))
                });
                if self.sample.is_none() {
                    return self.note("取色失败，请重试");
                }
                self.note = "";
            }
            "color_uart" => {
                self.uart = val == "on" && !self.paused && self.mode == Mode::Live;
                return self.note(match val {
                    "on" => "串口已开启，点按可停止",
                    "off" => "已停止串口上报",
                    "disabled" => "请先在系统设置中启用串口",
                    "corners" => "无法取得真实四角，已停发",
                    "geometry" => "坐标或角度无效，已停发",
                    _ => "串口异常，已停止上报",
                });
            }
            "color_note" => {
                return self.note(match val {
                    "saved" => "已保存当前阈值",
                    "save_error" => "保存失败，本次仍有效",
                    "pixel" => "请在有效画面中取色",
                    _ => "参数无效",
                })
            }
            _ => return Action::None,
        }
        Action::Redraw
    }
    fn tap(&mut self, x: i32, y: i32) -> Action {
        if (16..80).contains(&y) {
            if (12..80).contains(&x) {
                return Action::Home;
            }
            if (448..624).contains(&x) {
                if self.mode == Mode::Failed {
                    return self.open();
                }
                if self.mode == Mode::Live {
                    self.paused = !self.paused;
                    if self.paused && self.uart {
                        self.uart = false;
                        self.note("暂停已关闭串口，继续后需重新开启");
                    }
                    return request("freeze", if self.paused { "1" } else { "0" });
                }
            }
        }
        if self.mode != Mode::Live {
            return Action::None;
        }
        if (224..434).contains(&x) && (19..76).contains(&y) {
            if self.uart {
                return request("color_uart", "off");
            }
            if self.paused {
                return self.note("请先继续预览");
            }
            return self.note("长按将向外接设备持续发送四角");
        }
        if (16..400).contains(&x) && (88..376).contains(&y) {
            self.cursor = Some((x, y));
            self.sample = None;
            return request(
                "color_pick",
                &format!("{} {}", (x - 16) * 5 / 6, (y - 88) * 5 / 6),
            );
        }
        if (410..624).contains(&x) && (89..375).contains(&y) {
            let col = if x < 515 {
                0
            } else if x >= 521 {
                1
            } else {
                return Action::None;
            };
            let row = (y - 89) / 58;
            if (y - 89) % 58 >= 52 {
                return Action::None;
            }
            match row * 2 + col {
                i @ 0..=5 => {
                    self.selected = i as usize;
                    return Action::Redraw;
                }
                6 => {
                    self.binary = !self.binary;
                    return self.submit();
                }
                7 => {
                    self.lab = DEFAULT;
                    return self.submit();
                }
                8 => return self.pick_thresholds(),
                9 => return request("color_save", ""),
                _ => {}
            }
        }
        if (406..464).contains(&y) {
            if (16..72).contains(&x) {
                return self.set(self.lab[self.selected] - 1);
            }
            if (344..400).contains(&x) {
                return self.set(self.lab[self.selected] + 1);
            }
            if (72..344).contains(&x) {
                return self.adjust(x);
            }
        }
        Action::None
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(ms) => {
                self.now = *ms;
                if self.mode == Mode::Start {
                    return self.open();
                }
                if !self.note.is_empty() && self.now >= self.until {
                    self.note = "";
                    return Action::Redraw;
                }
                Action::None
            }
            Event::Back => Action::Home,
            Event::Data(k, v) => self.data(k, v),
            Event::Tap(x, y) => self.tap(*x, *y),
            Event::Hold(224..=433, 19..=75) if self.mode == Mode::Live => {
                if self.paused {
                    return self.note("请先继续预览");
                }
                request("color_uart", if self.uart { "off" } else { "on" })
            }
            Event::Swipe(x, y, dx, _)
                if self.mode == Mode::Live && (72..344).contains(x) && (406..456).contains(y) =>
            {
                self.adjust(x.saturating_add(*dx))
            }
            Event::Hold(x, y) if self.mode == Mode::Live && (406..464).contains(y) => {
                if (16..72).contains(x) {
                    self.set(self.lab[self.selected] - 10)
                } else if (344..400).contains(x) {
                    self.set(self.lab[self.selected] + 10)
                } else {
                    Action::None
                }
            }
            _ => Action::None,
        }
    }
    fn geometry(&self, c: &mut Canvas) {
        for (i, row) in self.rows.iter().enumerate() {
            let [x, y, w, h, cx, cy, pixels] = *row;
            if w <= 0 || h <= 0 || pixels <= 0 {
                continue;
            }
            let (a, b) = screen(x, y);
            let (r, d) = screen(x + w, y + h);
            let (u, v) = screen(cx, cy);
            let color = if i == 0 { MINT } else { AMBER };
            c.line(a, b, r, b, 2, color);
            c.line(a, b, a, d, 2, color);
            c.line(a, d, r, d, 2, color);
            c.line(r, b, r, d, 2, color);
            c.line(u - 5, v, u + 5, v, 2, color);
            c.line(u, v - 5, u, v + 5, 2, color);
        }
    }
    fn summary(&self) -> String {
        if let Some([_, _, _, _, cx, cy, pixels]) = self.rows.first() {
            format!(
                "{} 个色块   ·   中心 {},{}   ·   {} 像素",
                self.rows.len(),
                cx,
                cy,
                pixels
            )
        } else {
            "未发现色块，点画面取色".into()
        }
    }
    fn draw(&self, c: &mut Canvas) {
        let action = match self.mode {
            Mode::Live if self.paused => "继续",
            Mode::Live => "暂停",
            Mode::Failed => "重试",
            _ => "",
        };
        c.header(TITLE, action);
        if self.mode != Mode::Live {
            c.card(16, 100, 608, 290);
            let note = if self.mode == Mode::Failed {
                "无法读取画面，请重试"
            } else {
                "正在打开本地镜头"
            };
            c.center(320, 216, note, 24, TEXT, 552);
            c.center(320, 270, "本地预览，不发送控制指令", 18, DIM, 560);
            return;
        }
        c.rect(224, 19, 210, 57, 18, if self.uart { AMBER } else { CARD });
        let prompt = if self.uart {
            "停止串口上报"
        } else if self.paused {
            "串口已关闭"
        } else {
            "长按开启串口上报"
        };
        c.center(329, 37, prompt, 17, if self.uart { BG } else { TEXT }, 197);
        c.center(
            329,
            61,
            "320 × 240   ·   0x08",
            14,
            if self.uart { BG } else { DIM },
            190,
        );
        c.rect(16, 88, 384, 288, 0, "#10212B");
        c.media(16, 88, 384, 288, "@camera", false);
        self.geometry(c);
        if let Some((x, y)) = self.cursor {
            c.circle(x, y, 8, TEXT);
            c.circle(x, y, 5, BG);
            c.circle(x, y, 2, AMBER);
        }
        let summary = self.summary();
        c.center(
            208,
            391,
            if self.note.is_empty() {
                &summary
            } else {
                self.note
            },
            16,
            if self.note.is_empty() { DIM } else { AMBER },
            384,
        );
        for i in 0..6 {
            let x = 410 + 111 * (i as i32 % 2);
            let y = 89 + 58 * (i as i32 / 2);
            c.button(
                x,
                y,
                103,
                52,
                &format!("{} {}", LABELS[i], self.lab[i]),
                self.selected == i,
            );
        }
        c.button(410, 263, 103, 52, "二值图", self.binary);
        c.button(521, 263, 103, 52, "重置", false);
        c.button(410, 321, 103, 52, "用取色", self.sample.is_some());
        c.button(521, 321, 103, 52, "保存", false);
        c.button(16, 406, 56, 56, "−", false);
        c.button(344, 406, 56, 56, "+", false);
        let (lo, hi) = limits(self.selected);
        let x = 80 + (self.lab[self.selected] - lo) * 256 / (hi - lo);
        c.rect(80, 432, 256, 6, 3, "#496B78");
        c.rect(80, 432, x - 80, 6, 3, MINT);
        c.circle(x, 435, 9, MINT);
        if let Some([r, g, b, l, a, v]) = self.sample {
            c.rect(411, 390, 20, 64, 8, &format!("#{r:02X}{g:02X}{b:02X}"));
            c.text(438, 407, &format!("RGB {r} {g} {b}"), 15, TEXT, 185);
            c.text(438, 439, &format!("LAB {l} {a} {v}"), 15, TEXT, 185);
        } else {
            c.center(518, 404, "点画面采集颜色", 16, DIM, 213);
            c.center(518, 437, "点右侧数值后调节", 16, DIM, 213);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use Event::*;
    fn open() -> Viewer {
        let mut v = Viewer::new();
        assert_eq!(v.event(&Tick(10)), request("color_open", ""));
        v.event(&Data("color".into(), "0 100 25 127 10 127".into()));
        assert_eq!(v.lab, DEFAULT);
        v
    }
    #[test]
    fn uart_requires_hold_and_does_not_resume_automatically() {
        let mut v = open();
        assert!(!v.uart);
        assert_eq!(v.event(&Tap(329, 43)), Action::Redraw);
        assert_eq!(v.event(&Hold(329, 43)), request("color_uart", "on"));
        assert!(!v.uart);
        v.event(&Data("color_uart".into(), "on".into()));
        assert!(v.uart);
        assert_eq!(v.event(&Tap(329, 43)), request("color_uart", "off"));
        v.event(&Data("color_uart".into(), "off".into()));
        assert!(!v.uart);
        v.event(&Data("color_uart".into(), "on".into()));
        assert_eq!(v.event(&Tap(520, 44)), request("freeze", "1"));
        assert!(!v.uart);
        assert_eq!(v.event(&Hold(329, 43)), Action::Redraw);
        assert_eq!(v.event(&Tap(520, 44)), request("freeze", "0"));
        assert!(!v.uart);
    }
    #[test]
    fn pause_select_adjust_and_save() {
        let mut v = open();
        assert_eq!(v.event(&Tap(520, 44)), request("freeze", "1"));
        v.event(&Tap(470, 102));
        assert_eq!(v.selected, 0);
        v.event(&Swipe(120, 440, 900, 0));
        assert_eq!(v.lab[0], v.lab[1]);
        assert!(valid(v.lab));
        v.event(&Tap(580, 293));
        assert_eq!(v.lab, DEFAULT);
        assert_eq!(v.event(&Tap(580, 341)), request("color_save", ""));
        assert_eq!(v.event(&Tap(520, 44)), request("freeze", "0"));
        assert_eq!(v.event(&Back), Action::Home);
    }
    #[test]
    fn sample_to_thresholds_and_binary() {
        let mut v = open();
        assert_eq!(v.event(&Tap(208, 232)), request("color_pick", "160 120"));
        v.event(&Data("color_pixel".into(), "253 7 1 53 81 68".into()));
        v.event(&Tap(460, 339));
        assert_eq!(v.lab, [41, 65, 63, 99, 50, 86]);
        v.event(&Tap(440, 280));
        assert!(v.binary);
        v.event(&Data("frame".into(), "35 41 80 60 75 71 3900".into()));
        assert_eq!(v.rows.len(), 1);
        assert!(v.summary().contains("3900"));
        v.draw(&mut Canvas::new());
    }
    #[test]
    fn clipped_results_and_retry() {
        let mut v = open();
        v.event(&Data("frame".into(), "9000000 0 0 0 0 0".into()));
        assert!(v.rows.is_empty());
        v.event(&Data("color".into(), "error".into()));
        assert_eq!(v.event(&Tap(512, 36)), request("color_open", ""));
        v.draw(&mut Canvas::new());
    }
}
