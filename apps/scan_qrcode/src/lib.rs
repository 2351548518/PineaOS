//! Offline QR, barcode and AprilTag viewer. Live events carry geometry only.
use pinea_sdk::*;

pinea_sdk::application!(Scanner, "scan_qrcode", Scanner::new());

const MODES: [(&str, &str); 3] = [("bar", "条形码"), ("qr", "二维码"), ("tag", "TAG36H11")];
const PREVIEW: (i32, i32, i32, i32) = (16, 90, 400, 300);

#[derive(PartialEq, Eq, Clone, Copy, Debug)]
enum State {
    Off,
    ArmStream,
    Live,
    Result,
    Confirm,
    Error,
}

struct Hit {
    bytes: usize,
    points: [(i32, i32); 4],
}
impl Hit {
    fn parse(row: &str) -> Option<Self> {
        let mut fields = row.split_ascii_whitespace();
        let bytes = fields.next()?.parse().ok()?;
        if !(1..=4096).contains(&bytes) {
            return None;
        }
        let mut points = [(0, 0); 4];
        for point in &mut points {
            let x: i32 = fields.next()?.parse().ok()?;
            let y: i32 = fields.next()?.parse().ok()?;
            if !(0..640).contains(&x) || !(0..480).contains(&y) {
                return None;
            }
            *point = (PREVIEW.0 + x * 5 / 8, PREVIEW.1 + y * 5 / 8);
        }
        if fields.next().is_some() {
            return None;
        }
        Some(Self { bytes, points })
    }
    fn contains(&self, x: i32, y: i32) -> bool {
        let xs = self.points.iter().map(|p| p.0);
        let ys = self.points.iter().map(|p| p.1);
        (xs.clone().min().unwrap() - 8..=xs.max().unwrap() + 8).contains(&x)
            && (ys.clone().min().unwrap() - 8..=ys.max().unwrap() + 8).contains(&y)
    }
}

struct Scanner {
    state: State,
    mode: usize,
    seq: u64,
    hits: Vec<Hit>,
    selected: usize,
    lines: Vec<String>,
    page: usize,
    viewing: bool,
    uart: bool,
    stream: bool,
    notice: &'static str,
    now: u64,
    deadline: u64,
}

fn request(key: &str, val: &str) -> Action {
    Action::Request(key.into(), val.into())
}

impl Scanner {
    fn new() -> Self {
        Self {
            state: State::Off,
            mode: 1,
            seq: 0,
            hits: Vec::new(),
            selected: 0,
            lines: Vec::new(),
            page: 0,
            viewing: false,
            uart: false,
            stream: false,
            notice: "",
            now: 0,
            deadline: 0,
        }
    }

    fn hide(&mut self) {
        self.lines.clear();
        self.viewing = false;
        self.uart = false;
        self.page = 0;
        self.notice = "";
    }

    fn reset(&mut self, state: State) {
        self.hide();
        self.stream = false;
        self.hits.clear();
        self.selected = 0;
        self.state = state;
        self.deadline = 0;
    }

    fn stop(&mut self) -> Action {
        self.reset(State::Off);
        request("qr_stop", "")
    }

    fn start(&mut self, switching: bool) -> Action {
        self.reset(State::Live);
        self.deadline = self.now.saturating_add(90_000);
        request(
            if switching { "qr_mode" } else { "qr_start" },
            MODES[self.mode].0,
        )
    }

    fn item(&self, key: &str) -> Action {
        request(key, &format!("{} {}", self.seq, self.selected))
    }

    fn frame(&mut self, raw: &str) -> Action {
        if self.state != State::Live || raw.len() > 1024 {
            return Action::None;
        }
        let mut rows = raw.lines();
        let Some((kind, serial)) = rows.next().and_then(|s| s.split_once(' ')) else {
            return Action::None;
        };
        let Ok(seq) = serial.parse::<u64>() else {
            return Action::None;
        };
        if kind != MODES[self.mode].0 || seq <= self.seq {
            return Action::None;
        }
        self.seq = seq;
        self.hits.clear();
        for row in rows.take(8) {
            let Some(hit) = Hit::parse(row) else {
                self.hits.clear();
                break;
            };
            self.hits.push(hit);
        }
        Action::Redraw
    }

    fn data(&mut self, key: &str, val: &str) -> Action {
        match key {
            "frame" => return self.frame(val),
            "qr_state" => match val {
                "error" => self.reset(State::Error),
                "uart_off" => {
                    self.reset(State::Off);
                    self.notice = "串口不可用或上报已停止，请检查连接";
                }
                "locked" if self.state == State::Live && self.selected < self.hits.len() => {
                    self.stream = false;
                    self.state = State::Result;
                    self.deadline = self.now.saturating_add(60_000);
                }
                "stale" => return self.stop(),
                _ => return Action::None,
            },
            "qr_text" if self.state == State::Result && self.viewing => {
                self.viewing = false;
                let Some((allow, text)) = val.split_once('\n') else {
                    return self.stop();
                };
                if text.is_empty() || text.len() > 16384 || !matches!(allow, "0" | "1") {
                    return self.stop();
                }
                self.uart = allow == "1";
                // Keep all lines pageable, including long links. No URL handlers.
                for line in text.lines() {
                    let mut part = String::new();
                    let mut n = 0;
                    for ch in line.chars().filter(|c| !c.is_control()) {
                        if n == 24 {
                            self.lines.push(std::mem::take(&mut part));
                            n = 0;
                        }
                        part.push(ch);
                        n += 1;
                    }
                    self.lines.push(part);
                }
                self.deadline = self.now.saturating_add(60_000);
            }
            "qr_sent" if self.state == State::Confirm => {
                self.state = State::Result;
                self.uart = false;
                self.notice = match val {
                    "ok" => "已提交给串口，未验证对端接收",
                    "blocked" => "串口不可用，未发送",
                    _ => "发送未确认，不自动重试",
                };
            }
            _ => return Action::None,
        }
        Action::Redraw
    }

    fn back(&mut self) -> Action {
        match self.state {
            State::Off | State::Error => Action::Home,
            State::Confirm => {
                self.state = State::Result;
                Action::Redraw
            }
            State::Result if !self.lines.is_empty() => {
                self.hide();
                request("qr_hide", "")
            }
            _ => self.stop(),
        }
    }

    fn next_page(&mut self, step: isize) -> Action {
        self.page = self
            .page
            .saturating_add_signed(step)
            .min(self.lines.len().saturating_sub(1) / 5);
        Action::Redraw
    }

    fn result_tap(&mut self, x: i32, y: i32) -> Action {
        if (448..623).contains(&x) && (19..76).contains(&y) {
            return self.start(false);
        }
        if self.lines.is_empty() {
            if (344..406).contains(&y) {
                if (170..470).contains(&x) {
                    self.viewing = true;
                    return self.item("qr_view");
                }
                if self.hits.len() > 1 {
                    if (18..156).contains(&x) {
                        self.selected = (self.selected + self.hits.len() - 1) % self.hits.len();
                    } else if (484..622).contains(&x) {
                        self.selected = (self.selected + 1) % self.hits.len();
                    }
                    return Action::Redraw;
                }
            }
        } else if (395..458).contains(&y) {
            if (16..145).contains(&x) {
                return self.next_page(-1);
            }
            if (495..624).contains(&x) {
                return self.next_page(1);
            }
            if (166..474).contains(&x) && self.uart {
                self.state = State::Confirm;
                return Action::Redraw;
            }
        }
        Action::None
    }

    fn tap(&mut self, x: i32, y: i32) -> Action {
        if self.state == State::ArmStream {
            if (42..289).contains(&x) && (330..395).contains(&y) {
                return self.stop();
            }
            return Action::None;
        }
        if self.state == State::Off && (448..623).contains(&x) && (19..76).contains(&y) {
            self.reset(State::ArmStream);
            self.deadline = self.now.saturating_add(30_000);
            return Action::Redraw;
        }
        if self.state == State::Confirm {
            if (42..289).contains(&x) && (330..395).contains(&y) {
                return self.back();
            }
            return Action::None;
        }
        if (14..80).contains(&x) && (16..81).contains(&y) {
            return self.back();
        }
        if self.state == State::Result {
            return self.result_tap(x, y);
        }
        if (403..462).contains(&y) {
            for i in 0..3 {
                let left = 16 + i as i32 * 206;
                if (left..left + 196).contains(&x) && self.mode != i {
                    self.mode = i;
                    return if self.state == State::Live {
                        self.start(true)
                    } else {
                        Action::Redraw
                    };
                }
            }
        }
        if self.state == State::Live {
            if (448..623).contains(&x) && (19..76).contains(&y) {
                return self.stop();
            }
            let pick =
                if (444..610).contains(&x) && (310..371).contains(&y) && !self.hits.is_empty() {
                    Some(0)
                } else {
                    self.hits.iter().position(|p| p.contains(x, y))
                };
            if let Some(i) = pick {
                self.selected = i;
                return self.item("qr_lock");
            }
        } else if (128..512).contains(&x) && (303..370).contains(&y) {
            return self.start(false);
        }
        Action::None
    }

    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(ms) => {
                self.now = *ms;
                if self.deadline != 0 && self.now >= self.deadline {
                    let a = self.stop();
                    self.notice = "已自动关闭并清空结果";
                    return a;
                }
                Action::None
            }
            Event::Data(key, value) => self.data(key, value),
            Event::Tap(x, y) => self.tap(*x, *y),
            Event::Hold(x, y)
                if self.state == State::ArmStream
                    && (314..598).contains(x)
                    && (330..395).contains(y) =>
            {
                self.reset(State::Live);
                self.stream = true;
                self.deadline = self.now.saturating_add(90_000);
                request("qr_stream", MODES[self.mode].0)
            }
            Event::Hold(x, y)
                if self.state == State::Confirm
                    && self.uart
                    && (314..598).contains(x)
                    && (330..395).contains(y) =>
            {
                self.uart = false;
                self.item("qr_confirm_uart")
            }
            Event::Back => self.back(),
            Event::Swipe(_, _, dx, dy)
                if self.state == State::Result
                    && !self.lines.is_empty()
                    && dx.unsigned_abs() > 48
                    && dx.unsigned_abs() > dy.unsigned_abs() =>
            {
                self.next_page(if *dx < 0 { 1 } else { -1 })
            }
            _ => Action::None,
        }
    }

    fn corners(c: &mut Canvas, x: i32, y: i32, w: i32, h: i32) {
        for (px, py, sx, sy) in [
            (x, y, 1, 1),
            (x + w, y, -1, 1),
            (x + w, y + h, -1, -1),
            (x, y + h, 1, -1),
        ] {
            c.line(px, py, px + sx * 18, py, 4, MINT);
            c.line(px, py, px, py + sy * 18, 4, MINT);
        }
    }

    fn live(&self, c: &mut Canvas) {
        c.header(
            if self.stream {
                "串口连续上报中"
            } else {
                "本地扫描"
            },
            "关闭镜头",
        );
        c.rect(16, 90, 400, 300, 0, "#092531");
        c.media(16, 90, 400, 300, "@camera", false);
        let (x, y, w, h) = if self.mode == 0 {
            (83, 197, 266, 86)
        } else {
            (116, 165, 200, 150)
        };
        Self::corners(c, x, y, w, h);
        if self.hits.is_empty() {
            let phase = (self.now % 2200) as i32;
            let line = y + 8 + (1100 - (1100 - phase).abs()) * (h - 16) / 1100;
            c.line(x + 8, line, x + w - 8, line, 2, MINT);
        }
        for (idx, hit) in self.hits.iter().enumerate() {
            for n in 0..4 {
                let (a, b) = hit.points[n];
                let (x, y) = hit.points[(n + 1) % 4];
                c.line(a, b, x, y, 3, AMBER);
            }
            let (x, y) = hit.points[0];
            c.circle(x.clamp(31, 400), y.clamp(105, 375), 14, BG);
            c.center(
                x.clamp(31, 400),
                y.clamp(105, 375),
                &(idx + 1).to_string(),
                16,
                AMBER,
                26,
            );
        }
        c.card(430, 90, 194, 300);
        c.center(527, 126, MODES[self.mode].1, 20, MINT, 172);
        c.center(
            527,
            173,
            &format!("识别到 {} 个", self.hits.len()),
            21,
            TEXT,
            174,
        );
        let hint = if self.hits.is_empty() {
            "将目标放入框内"
        } else {
            "点标记选择目标"
        };
        c.center(527, 220, hint, 17, TEXT, 177);
        if self.stream {
            c.center(527, 254, "UART 自动发送", 18, AMBER, 176);
            c.center(527, 282, "关镜头或切换即停", 15, AMBER, 176);
        } else {
            c.center(527, 256, "内容默认隐藏", 16, DIM, 176);
        }
        if self.hits.is_empty() {
            c.center(527, 340, "本地识别中", 18, DIM, 170);
        } else {
            c.button(444, 310, 166, 61, "查看结果", true);
        }
    }

    fn result(&self, c: &mut Canvas) {
        let hit = &self.hits[self.selected];
        if self.state == State::Confirm {
            c.card(16, 72, 608, 344);
            c.center(320, 122, "发送到串口设备？", 27, TEXT, 562);
            c.center(
                320,
                184,
                &format!("第 {} 项  ·  {} 字节", self.selected + 1, hit.bytes),
                21,
                MINT,
                555,
            );
            c.center(
                320,
                231,
                "将发送这一项的完整内容，可能包含账号或口令。",
                19,
                TEXT,
                565,
            );
            c.center(
                320,
                267,
                "请确认已检查内容并信任相连的设备。",
                19,
                AMBER,
                560,
            );
            c.button(42, 330, 247, 65, "取消", false);
            c.button(314, 330, 284, 65, "长按发送一次", true);
            return;
        }
        c.header("扫描结果", "重新扫描");
        if self.lines.is_empty() {
            c.card(16, 92, 608, 226);
            c.center(
                320,
                139,
                &format!(
                    "{}    {} / {}",
                    MODES[self.mode].1,
                    self.selected + 1,
                    self.hits.len()
                ),
                24,
                MINT,
                570,
            );
            c.center(
                320,
                191,
                &format!("内容已隐藏  ·  {} 字节", hit.bytes),
                22,
                TEXT,
                560,
            );
            c.center(320, 241, "镜头已关闭，结果可能含有隐私信息。", 18, DIM, 570);
            c.center(
                320,
                277,
                "原文仅在本机显示，链接不会自动打开。",
                18,
                DIM,
                570,
            );
            if self.hits.len() > 1 {
                c.button(18, 344, 138, 62, "上一项", false);
                c.button(484, 344, 138, 62, "下一项", false);
            }
            c.button(170, 344, 300, 62, "显示原文", true);
            c.center(320, 438, "一分钟后自动清空", 16, DIM, 570);
        } else {
            c.card(16, 90, 608, 247);
            for (i, line) in self.lines.iter().skip(self.page * 5).take(5).enumerate() {
                c.text(38, 121 + 38 * i as i32, line, 20, TEXT, 560);
            }
            c.center(
                320,
                311,
                &format!(
                    "第 {} / {} 页   ·   返回隐藏内容",
                    self.page + 1,
                    self.lines.len().div_ceil(5)
                ),
                16,
                MINT,
                556,
            );
            let hint = if !self.notice.is_empty() {
                self.notice
            } else if self.uart {
                "仅在确认后通过 UART 发送选中项"
            } else {
                "仅本机查看，串口未启用或此项不支持发送"
            };
            c.center(320, 366, hint, 17, DIM, 570);
            if self.page > 0 {
                c.button(16, 395, 129, 63, "上一页", false);
            }
            if self.page * 5 + 5 < self.lines.len() {
                c.button(495, 395, 129, 63, "下一页", false);
            }
            if self.uart {
                c.button(166, 395, 308, 63, "通过串口发送", false);
            }
        }
    }

    fn draw(&self, c: &mut Canvas) {
        match self.state {
            State::ArmStream => {
                c.card(16, 54, 608, 372);
                c.center(
                    320,
                    100,
                    &format!("连续上报{}？", MODES[self.mode].1),
                    26,
                    TEXT,
                    562,
                );
                c.center(
                    320,
                    155,
                    "将开启镜头，自动向串口设备发送每个新码。",
                    20,
                    AMBER,
                    570,
                );
                c.center(
                    320,
                    198,
                    "可能包含账号或口令，不会逐条询问。",
                    19,
                    AMBER,
                    570,
                );
                c.center(
                    320,
                    240,
                    "请只对准获准发送的内容，确认串口设备可信。",
                    18,
                    TEXT,
                    570,
                );
                c.center(
                    320,
                    284,
                    "限本次 90 秒。关镜头、查看结果、切换或退出即停。",
                    17,
                    DIM,
                    570,
                );
                c.button(42, 330, 247, 65, "取消", false);
                c.button(314, 330, 284, 65, "长按开启并发送", true);
                return;
            }
            State::Confirm | State::Result => return self.result(c),
            State::Live => self.live(c),
            State::Off | State::Error => {
                c.header(
                    "本地扫描",
                    if self.state == State::Off {
                        "连续上报"
                    } else {
                        ""
                    },
                );
                c.card(16, 90, 608, 300);
                Self::corners(c, 281, 113, 78, 53);
                c.line(288, 140, 352, 140, 2, MINT);
                let caption = if self.state == State::Error {
                    "镜头或识别服务不可用"
                } else if self.notice.is_empty() {
                    "仅扫描你有权查看的内容"
                } else {
                    self.notice
                };
                c.center(320, 205, caption, 23, TEXT, 564);
                c.center(
                    320,
                    245,
                    "开始后会使用镜头识别，画面不保存、不上传。",
                    18,
                    DIM,
                    570,
                );
                c.center(
                    320,
                    274,
                    "结果默认隐藏，单独确认后才会发送到串口。",
                    18,
                    DIM,
                    570,
                );
                c.button(
                    128,
                    303,
                    384,
                    67,
                    &format!("开始扫描{}", MODES[self.mode].1),
                    true,
                );
            }
        }
        for (n, (_, name)) in MODES.iter().enumerate() {
            c.button(16 + 206 * n as i32, 403, 196, 59, name, n == self.mode);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn data(p: &mut Scanner, k: &str, v: &str) -> Action {
        p.event(&Event::Data(k.into(), v.into()))
    }
    fn tap(p: &mut Scanner, x: i32, y: i32) -> Action {
        p.event(&Event::Tap(x, y))
    }
    const ROW: &str = "qr 8\n15 0 0 320 0 320 240 0 240\n20 400 200 550 200 550 420 400 420";

    #[test]
    fn stream_is_opt_in_and_does_not_survive_switch_or_lock() {
        let mut p = Scanner::new();
        assert_eq!(tap(&mut p, 520, 44), Action::Redraw);
        assert_eq!(tap(&mut p, 420, 360), Action::None);
        assert_eq!(tap(&mut p, 160, 360), request("qr_stop", ""));
        assert!(!p.stream);
        tap(&mut p, 520, 44);
        assert_eq!(p.event(&Event::Hold(420, 360)), request("qr_stream", "qr"));
        assert!(p.stream);
        assert_eq!(tap(&mut p, 530, 430), request("qr_mode", "tag"));
        assert!(!p.stream);
        tap(&mut p, 520, 44);
        tap(&mut p, 320, 430);
        tap(&mut p, 520, 44);
        p.event(&Event::Hold(420, 360));
        data(&mut p, "frame", ROW);
        tap(&mut p, 520, 330);
        data(&mut p, "qr_state", "locked");
        assert!(!p.stream);
        assert_eq!(p.state, State::Result);
    }

    #[test]
    fn camera_is_opt_in() {
        let mut p = Scanner::new();
        assert_eq!(p.event(&Event::Tick(100)), Action::None);
        assert_eq!(data(&mut p, "frame", ROW), Action::None);
        assert_eq!(tap(&mut p, 86, 430), Action::Redraw);
        assert_eq!(tap(&mut p, 300, 334), request("qr_start", "bar"));
        assert_eq!(tap(&mut p, 530, 430), request("qr_mode", "tag"));
        assert_eq!(p.event(&Event::Back), request("qr_stop", ""));
        assert_eq!(p.event(&Event::Back), Action::Home);
    }

    fn locked() -> Scanner {
        let mut p = Scanner::new();
        assert_eq!(tap(&mut p, 245, 350), request("qr_start", "qr"));
        data(&mut p, "frame", ROW);
        assert_eq!(tap(&mut p, 311, 294), request("qr_lock", "8 1"));
        data(&mut p, "qr_state", "locked");
        p
    }

    #[test]
    fn report_requires_view_confirmation_and_hold() {
        let mut p = locked();
        assert_eq!(data(&mut p, "qr_text", "1\nignored"), Action::None);
        assert_eq!(tap(&mut p, 320, 367), request("qr_view", "8 1"));
        data(&mut p, "qr_text", "1\nHELLO");
        assert_eq!(tap(&mut p, 311, 421), Action::Redraw);
        assert_eq!(tap(&mut p, 420, 360), Action::None);
        assert_eq!(
            p.event(&Event::Hold(420, 360)),
            request("qr_confirm_uart", "8 1")
        );
        assert_eq!(p.event(&Event::Hold(420, 360)), Action::None);
        data(&mut p, "qr_sent", "ok");
        assert_eq!(p.state, State::Result);
        assert_eq!(p.event(&Event::Back), request("qr_hide", ""));
        assert!(p.lines.is_empty());
        assert_eq!(p.event(&Event::Tick(60_001)), request("qr_stop", ""));
        assert!(p.hits.is_empty());
    }

    #[test]
    fn network_text_inert_and_pageable() {
        let mut p = locked();
        tap(&mut p, 320, 367);
        data(
            &mut p,
            "qr_text",
            &format!("0\nhttps://example.invalid/{}", "字".repeat(180)),
        );
        assert_eq!(tap(&mut p, 300, 425), Action::None);
        assert_eq!(p.event(&Event::Swipe(220, 256, -80, 1)), Action::Redraw);
        assert_eq!(p.page, 1);
        assert_eq!(tap(&mut p, 500, 44), request("qr_start", "qr"));
        assert!(p.lines.is_empty());
    }

    #[test]
    fn stale_frames_and_bad_points_are_ignored() {
        let mut p = Scanner::new();
        tap(&mut p, 206, 350);
        data(&mut p, "frame", ROW);
        assert_eq!(p.hits.len(), 2);
        assert_eq!(data(&mut p, "frame", "tag 90"), Action::None);
        assert_eq!(data(&mut p, "frame", "qr 7"), Action::None);
        data(&mut p, "frame", "qr 10\n2 0 0 1 1 640 0 0 0");
        assert!(p.hits.is_empty());
        assert_eq!(p.event(&Event::Tick(90_001)), request("qr_stop", ""));
    }
}
