//! PineaCAM local viewfinder. Capture and hardware changes only leave this state
//! machine after explicit touch input. All device acknowledgements come from the host.
use pinea_sdk::*;

pinea_sdk::application!(Camera, "camera", Camera::new());

const RED: &str = "#FF6B71";
const ROSE: &str = "#FF939B";
const INK: &str = "#0B1F2D";
const QUIET: &str = "#7C9EAD";
const SKY: &str = "#9BD8FF";
const RES: usize = 0;
const TIMER: usize = 1;
const STAMP: usize = 2;
const RAW: usize = 3;
const LIGHT: usize = 4;
const AUDIO: usize = 5;
const INTERVAL: usize = 6;

struct Control {
    key: &'static str,
    name: &'static str,
    hint: &'static str,
    choices: &'static [(i32, &'static str)],
}

const SETTINGS: [Control; 12] = [
    Control {
        key: "resolution",
        name: "画面尺寸",
        hint: "更高分辨率会占用更多存储空间",
        choices: &[(0, "1280 × 720"), (1, "1920 × 1080"), (2, "2560 × 1440")],
    },
    Control {
        key: "timer",
        name: "自拍定时",
        hint: "按快门后倒数，再按一次取消",
        choices: &[(0, "立即拍摄"), (3, "3 秒"), (5, "5 秒"), (10, "10 秒")],
    },
    Control {
        key: "stamp",
        name: "时间水印",
        hint: "使用设备当前时间",
        choices: &[(0, "关闭"), (1, "开启")],
    },
    Control {
        key: "raw",
        name: "RAW 照片",
        hint: "保留原始数据需要更多空间",
        choices: &[(0, "关闭"), (1, "开启")],
    },
    Control {
        key: "light",
        name: "补光灯",
        hint: "打开时请避免直射眼睛",
        choices: &[(0, "关闭"), (1, "开启")],
    },
    Control {
        key: "audio",
        name: "录像声音",
        hint: "默认静音，选择录音后还需确认",
        choices: &[(0, "静音"), (1, "同时录音")],
    },
    Control {
        key: "interval",
        name: "延时摄影",
        hint: "按间隔采集画面，延时视频不录音",
        choices: &[
            (0, "关闭"),
            (1, "1 秒"),
            (2, "2 秒"),
            (5, "5 秒"),
            (10, "10 秒"),
            (30, "30 秒"),
        ],
    },
    Control {
        key: "bitrate",
        name: "视频码率",
        hint: "码率越高，视频文件通常越大",
        choices: &[
            (0, "自动"),
            (4, "4 Mbps"),
            (8, "8 Mbps"),
            (12, "12 Mbps"),
            (20, "20 Mbps"),
            (35, "35 Mbps"),
        ],
    },
    Control {
        key: "wb",
        name: "白平衡",
        hint: "根据光源调整画面色调",
        choices: &[(0, "自动"), (1, "偏暖"), (2, "偏冷")],
    },
    Control {
        key: "iso",
        name: "感光度",
        hint: "提高感光度会使画面变亮，也可能增加噪点",
        choices: &[
            (0, "自动"),
            (100, "ISO 100"),
            (200, "ISO 200"),
            (400, "ISO 400"),
            (800, "ISO 800"),
        ],
    },
    Control {
        key: "shutter",
        name: "快门速度",
        hint: "较快的快门可减少运动模糊",
        choices: &[
            (0, "自动"),
            (30, "1/30 秒"),
            (60, "1/60 秒"),
            (125, "1/125 秒"),
            (250, "1/250 秒"),
            (500, "1/500 秒"),
            (1000, "1/1000 秒"),
        ],
    },
    Control {
        key: "ev",
        name: "亮度补偿",
        hint: "相对亮度档位，未经曝光值校准",
        choices: &[(-2, "−2"), (-1, "−1"), (0, "默认"), (1, "+1"), (2, "+2")],
    },
];

#[derive(Clone, Copy, Debug, PartialEq)]
enum Feed {
    Cold,
    Loading,
    Live,
    Paused,
    Failed,
}
#[derive(Clone, Copy, Debug, PartialEq)]
enum Page {
    Preview,
    Settings,
    Values(usize),
    Allow(usize),
}
#[derive(Clone, Copy, Debug, PartialEq)]
enum Pending {
    Photo,
    Start,
    Stop,
    Option(usize, i32),
}

struct Camera {
    feed: Feed,
    page: Page,
    video: bool,
    fps: u32,
    values: [i32; 12],
    pending: Option<Pending>,
    now: u64,
    countdown: Option<u64>,
    recording: Option<u64>,
    exit_after_stop: bool,
    muted: bool,
    thumbnail: bool,
    grid: bool,
    timer_shortcut: bool,
    notice: Option<(&'static str, u64, bool)>,
}

fn request(key: &str, value: &str) -> Action {
    Action::Request(key.into(), value.into())
}
fn hit(x: i32, y: i32, l: i32, t: i32, w: i32, h: i32) -> bool {
    (l..l + w).contains(&x) && (t..t + h).contains(&y)
}
fn elapsed(ms: u64) -> String {
    let s = ms / 1000;
    if s < 3600 {
        format!("{:02}:{:02}", s / 60, s % 60)
    } else {
        format!("{}:{:02}:{:02}", s / 3600, s / 60 % 60, s % 60)
    }
}

impl Camera {
    fn new() -> Self {
        Self {
            feed: Feed::Cold,
            page: Page::Preview,
            video: false,
            fps: 0,
            values: [1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            pending: None,
            now: 0,
            countdown: None,
            recording: None,
            exit_after_stop: false,
            muted: true,
            thumbnail: false,
            grid: false,
            timer_shortcut: false,
            notice: None,
        }
    }
    fn startup(&mut self) -> Action {
        let now = self.now;
        *self = Self::new();
        self.now = now;
        self.feed = Feed::Loading;
        request("model", "camera")
    }
    fn note(&mut self, msg: &'static str, warning: bool) -> Action {
        self.notice = Some((
            msg,
            self.now.saturating_add(if warning { 3600 } else { 2050 }),
            warning,
        ));
        Action::Redraw
    }
    fn go(&mut self, page: Page) -> Action {
        self.timer_shortcut = self.page == Page::Preview && page == Page::Values(TIMER);
        self.page = page;
        self.notice = None;
        Action::Redraw
    }
    fn start_capture(&mut self) -> Action {
        self.countdown = None;
        if self.feed != Feed::Live || self.recording.is_some() || self.pending.is_some() {
            return Action::None;
        }
        self.notice = None;
        if self.video {
            self.pending = Some(Pending::Start);
            request("capture", "start")
        } else {
            self.pending = Some(Pending::Photo);
            request("capture", "photo")
        }
    }
    fn stop(&mut self, exit: bool) -> Action {
        self.exit_after_stop |= exit;
        if self.pending.is_some() || self.recording.is_none() {
            return Action::None;
        }
        self.pending = Some(Pending::Stop);
        request("capture", "stop")
    }
    fn cancel(&mut self) -> Action {
        self.countdown = None;
        self.note("已取消倒计时", false)
    }
    fn back(&mut self) -> Action {
        if self.countdown.is_some() {
            return self.cancel();
        }
        if self.recording.is_some() || self.pending == Some(Pending::Start) {
            return self.stop(true);
        }
        if self.pending.is_some() {
            return Action::None;
        }
        match self.page {
            Page::Preview => Action::Home,
            Page::Settings => self.go(Page::Preview),
            Page::Values(TIMER) if self.timer_shortcut => self.go(Page::Preview),
            Page::Values(_) => self.go(Page::Settings),
            Page::Allow(i) => self.go(Page::Values(i)),
        }
    }
    fn tick(&mut self, now: u64) -> Action {
        let prev = self.now;
        self.now = now.max(prev);
        if self.feed == Feed::Cold {
            return self.startup();
        }
        if let Some(end) = self.countdown {
            if self.now >= end {
                return self.start_capture();
            }
            if end.saturating_sub(prev) / 100 != (end - self.now) / 100 {
                return Action::Redraw;
            }
        }
        if self.notice.is_some_and(|(_, until, _)| self.now >= until) {
            self.notice = None;
            return Action::Redraw;
        }
        if self.recording.is_some() && self.now / 500 != prev / 500 {
            return Action::Redraw;
        }
        Action::None
    }
    fn option(&mut self, i: usize, val: i32) -> Action {
        if self.recording.is_some() || self.pending.is_some() {
            return Action::None;
        }
        if i == TIMER {
            self.values[i] = val;
            return self.back();
        }
        if val == self.values[i] {
            return self.go(Page::Settings);
        }
        if (i == AUDIO || i == LIGHT) && val == 1 && self.page != Page::Allow(i) {
            return self.go(Page::Allow(i));
        }
        self.pending = Some(Pending::Option(i, val));
        request("option", &format!("{} {val}", SETTINGS[i].key))
    }
    fn option_reply(&mut self, v: &str) -> Action {
        let Some(Pending::Option(i, wanted)) = self.pending else {
            return Action::None;
        };
        self.pending = None;
        self.page = Page::Settings;
        if let Some((key, actual)) = v.split_once(' ') {
            if key == SETTINGS[i].key && actual.parse::<i32>().ok() == Some(wanted) {
                self.values[i] = wanted;
                return self.note("已应用", false);
            }
        }
        self.note("设备未确认设置，保留原值", true)
    }
    fn capture_reply(&mut self, v: &str) -> Action {
        let exiting = self.exit_after_stop;
        self.exit_after_stop = false;
        let pending = self.pending;
        if !matches!(pending, Some(Pending::Option(..))) {
            self.pending = None;
        }
        match v {
            "recording" | "muted" => {
                self.recording.get_or_insert(self.now);
                self.video = true;
                self.page = Page::Preview;
                self.muted = v == "muted" || self.values[AUDIO] == 0 || self.values[INTERVAL] != 0;
                if exiting {
                    return self.stop(true);
                }
                if v == "muted" {
                    self.note("麦克风不可用，正在静音录像", true)
                } else {
                    Action::Redraw
                }
            }
            "photo" => {
                self.thumbnail = true;
                self.note("照片已保存", false)
            }
            "video" | "partial" | "error" | "space" => {
                self.recording = None;
                self.countdown = None;
                self.muted = true;
                if exiting && v == "video" {
                    return Action::Home;
                }
                match v {
                    "video" => self.note("视频已保存", false),
                    "partial" => self.note("仅保存了视频，没有音轨", true),
                    "space" => self.note("存储空间不足，请检查相册", true),
                    _ => self.note("拍摄失败，请检查存储或相机", true),
                }
            }
            "busy" => self.note("相机正忙，请稍后重试", true),
            _ => self.note("未收到有效拍摄状态", true),
        }
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(ms) => self.tick(*ms),
            Event::Back | Event::Tap(0..=82, 0..=80) => self.back(),
            Event::Tap(x, y) => self.tap(*x, *y),
            Event::Data(k, v) if k == "vision" => {
                if v == "error" {
                    self.feed = Feed::Failed;
                    self.countdown = None;
                    self.pending = None;
                    self.page = Page::Preview;
                    if self.recording.is_some() {
                        return self.stop(false);
                    }
                }
                Action::Redraw
            }
            Event::Data(k, v)
                if k == "frame" && matches!(self.feed, Feed::Live | Feed::Loading) =>
            {
                self.feed = Feed::Live;
                self.fps = v.parse::<u32>().unwrap_or(0).min(999);
                if self.page == Page::Preview {
                    Action::Redraw
                } else {
                    Action::None
                }
            }
            Event::Data(k, v) if k == "capture" => self.capture_reply(v),
            Event::Data(k, v) if k == "option" => self.option_reply(v),
            _ => Action::None,
        }
    }

    fn tap(&mut self, x: i32, y: i32) -> Action {
        if self.pending.is_some() {
            return Action::None;
        }
        let top = hit(x, y, 442, 10, 188, 70);
        let shutter = hit(x, y, 517, 170, 115, 116);
        if self.recording.is_some() {
            return if top || shutter {
                self.stop(false)
            } else if y >= 378 {
                self.note("请先停止录像", true)
            } else {
                Action::None
            };
        }
        if self.countdown.is_some() {
            return if top || shutter || hit(x, y, 130, 140, 252, 190) {
                self.cancel()
            } else {
                Action::None
            };
        }
        match self.page {
            Page::Settings => {
                if top {
                    return self.go(Page::Preview);
                }
                for i in 0..SETTINGS.len() {
                    if hit(
                        x,
                        y,
                        16 + 205 * (i % 3) as i32,
                        87 + 81 * (i / 3) as i32,
                        197,
                        73,
                    ) {
                        return self.go(Page::Values(i));
                    }
                }
                return Action::None;
            }
            Page::Values(i) => {
                if top {
                    return self.go(Page::Preview);
                }
                for (j, (val, _)) in SETTINGS[i].choices.iter().enumerate() {
                    if hit(
                        x,
                        y,
                        16 + 205 * (j % 3) as i32,
                        162 + 95 * (j / 3) as i32,
                        197,
                        82,
                    ) {
                        return self.option(i, *val);
                    }
                }
                return Action::None;
            }
            Page::Allow(i) => {
                if hit(x, y, 20, 358, 290, 82) {
                    return self.back();
                }
                if hit(x, y, 330, 358, 290, 82) {
                    return self.option(i, 1);
                }
                return Action::None;
            }
            Page::Preview => {}
        }
        if top {
            match self.feed {
                Feed::Failed => return self.startup(),
                Feed::Live => {
                    self.feed = Feed::Paused;
                    self.notice = None;
                    return request("freeze", "1");
                }
                Feed::Paused => {
                    self.feed = Feed::Live;
                    self.notice = None;
                    return request("freeze", "0");
                }
                _ => return Action::None,
            }
        }
        if hit(x, y, 321, 382, 147, 76) || self.thumbnail && hit(x, y, 520, 296, 112, 68) {
            return Action::Open("photos".into());
        }
        if !matches!(self.feed, Feed::Paused | Feed::Live) {
            return Action::None;
        }
        if hit(x, y, 476, 382, 147, 76) {
            return self.go(Page::Settings);
        }
        if hit(x, y, 11, 382, 147, 76) || hit(x, y, 166, 382, 147, 76) {
            self.video = x >= 166;
            self.notice = None;
            return Action::Redraw;
        }
        if hit(x, y, 520, 90, 112, 67) {
            return self.go(Page::Values(TIMER));
        }
        if hit(x, y, 0, 82, 512, 288) || (!self.thumbnail && hit(x, y, 520, 296, 112, 68)) {
            self.grid = !self.grid;
            return Action::Redraw;
        }
        if shutter {
            if self.feed != Feed::Live {
                return self.note("请先继续预览", true);
            }
            let delay = self.values[TIMER] as u64 * 1000;
            if delay == 0 {
                return self.start_capture();
            }
            self.notice = None;
            self.countdown = Some(self.now.saturating_add(delay));
            return Action::Redraw;
        }
        Action::None
    }
    fn draw(&self, c: &mut Canvas) {
        match self.page {
            Page::Preview => self.preview(c),
            Page::Settings => self.settings(c),
            Page::Values(i) => self.choices(c, i),
            Page::Allow(i) => self.consent(c, i),
        }
    }
    fn header(&self, c: &mut Canvas) {
        let action = if self.recording.is_some() {
            "停止录像"
        } else if self.countdown.is_some() {
            "取消倒计时"
        } else {
            match self.feed {
                Feed::Live => "暂停",
                Feed::Paused => "继续",
                Feed::Failed => "重试",
                _ => "",
            }
        };
        c.header("相机", action);
        c.rect(171, 22, 260, 50, 24, INK);
        if let Some(start) = self.recording {
            let t = self.now.saturating_sub(start);
            c.circle(198, 47, 7, if t % 1000 < 650 { RED } else { "#AD444C" });
            c.center(271, 47, &elapsed(t), 21, TEXT, 115);
            c.line(337, 34, 337, 60, 1, "#345662");
            c.center(
                382,
                47,
                if self.muted { "静音" } else { "录音中" },
                16,
                if self.muted { DIM } else { ROSE },
                85,
            );
        } else {
            let quality = ["720p", "1080p", "1440p"][self.values[RES] as usize];
            let status = match self.feed {
                Feed::Cold | Feed::Loading => "启动中".into(),
                Feed::Failed => "相机不可用".into(),
                Feed::Paused => "已暂停".into(),
                Feed::Live => format!("{} fps", self.fps),
            };
            c.circle(
                194,
                47,
                5,
                if self.feed == Feed::Live { MINT } else { AMBER },
            );
            c.center(248, 47, quality, 18, TEXT, 84);
            c.line(299, 34, 299, 60, 1, "#345662");
            c.center(362, 47, &status, 17, DIM, 118);
        }
    }
    fn preview(&self, c: &mut Canvas) {
        self.header(c);
        c.rect(0, 82, 512, 288, 0, INK);
        if matches!(self.feed, Feed::Live | Feed::Paused) {
            c.media(0, 82, 512, 288, "@camera", false);
            if self.grid {
                for i in 1..=2 {
                    c.line(512 * i / 3, 82, 512 * i / 3, 369, 1, "#A0BCC4");
                    c.line(0, 82 + 96 * i, 511, 82 + 96 * i, 1, "#A0BCC4");
                }
            }
            self.badges(c);
            if let Some(deadline) = self.countdown {
                let left = deadline.saturating_sub(self.now);
                c.circle(256, 209, 54, INK);
                let progress = 10 - (left.saturating_sub(1) % 1000) / 100;
                for j in 0..10 {
                    c.rect(
                        182 + j * 15,
                        268,
                        12,
                        4,
                        2,
                        if j < (progress as i32) { MINT } else { QUIET },
                    );
                }
                c.center(256, 209, &left.div_ceil(1000).to_string(), 55, MINT, 91);
                c.rect(165, 283, 182, 36, 18, INK);
                c.center(256, 301, "再次按快门取消", 17, TEXT, 168);
            }
        } else {
            c.circle(256, 198, 36, CARD);
            icon(c, 256, 198, 0, MINT, CARD);
            let msg = if self.feed == Feed::Failed {
                "相机不可用，请点右上角重试"
            } else {
                "正在打开相机"
            };
            c.center(256, 265, msg, 19, TEXT, 460);
        }
        if let Some((msg, _, warn)) = self.notice {
            let w = (msg.chars().count() as i32 * 19 + 40).clamp(160, 492);
            c.rect(256 - w / 2, 311, w, 44, 22, INK);
            c.center(256, 333, msg, 17, if warn { AMBER } else { MINT }, w - 20);
        }
        self.rail(c);
        let locked = self.recording.is_some() || self.countdown.is_some();
        for (i, label) in ["照片", "录像", "相册", "设置"].iter().enumerate() {
            let x = 11 + 155 * i as i32;
            let checked = (i == 0 && !self.video) || (i == 1 && self.video);
            let fill = if checked {
                if self.video {
                    ROSE
                } else {
                    MINT
                }
            } else {
                CARD
            };
            let fg = if checked {
                INK
            } else if locked {
                QUIET
            } else {
                TEXT
            };
            c.rect(x, 382, 147, 76, 25, fill);
            icon(c, x + 41, 420, i, fg, fill);
            c.center(x + 95, 420, label, 20, fg, 77);
        }
    }
    fn badges(&self, c: &mut Canvas) {
        let mut x = 12;
        let mut badge = |text: &str, ink: &str, w: i32| {
            c.rect(x, 94, w, 31, 14, INK);
            c.center(x + w / 2, 109, text, 15, ink, w - 8);
            x += w + 6;
        };
        if self.feed == Feed::Paused {
            badge("预览暂停", AMBER, 89)
        }
        if self.values[LIGHT] == 1 {
            badge("补光", AMBER, 55)
        }
        if self.values[STAMP] == 1 {
            badge("水印", TEXT, 55)
        }
        if self.video {
            if self.recording.is_none() {
                if self.values[AUDIO] == 1 && self.values[INTERVAL] == 0 {
                    badge("含录音", ROSE, 74)
                } else {
                    badge("静音", DIM, 54)
                }
            }
            if self.values[INTERVAL] > 0 {
                badge(&format!("间隔 {} 秒", self.values[INTERVAL]), MINT, 108)
            }
        } else if self.values[RAW] == 1 {
            badge("RAW", MINT, 65)
        }
    }
    fn rail(&self, c: &mut Canvas) {
        let rec = self.recording.is_some();
        let timer = self.countdown.is_some();
        let enabled = self.feed == Feed::Live;
        if rec {
            c.center(576, 125, "录制中", 18, ROSE, 115);
        } else {
            let t = self.values[TIMER];
            c.rect(525, 97, 102, 54, 19, CARD);
            c.circle(547, 125, 10, if t > 0 { MINT } else { DIM });
            c.circle(547, 125, 8, CARD);
            c.line(547, 125, 547, 120, 2, DIM);
            c.line(547, 125, 551, 126, 2, DIM);
            c.center(
                592,
                125,
                if t == 0 {
                    "定时"
                } else {
                    SETTINGS[TIMER]
                        .choices
                        .iter()
                        .find(|(v, _)| *v == t)
                        .map_or("定时", |v| v.1)
                },
                17,
                if t > 0 { MINT } else { TEXT },
                61,
            );
        }
        c.circle(576, 224, 49, if enabled || rec { TEXT } else { QUIET });
        c.circle(576, 224, 45, INK);
        if rec || timer {
            c.rect(555, 203, 42, 42, 10, if rec { RED } else { AMBER });
        } else {
            c.circle(
                576,
                224,
                38,
                if !enabled {
                    QUIET
                } else if self.video {
                    RED
                } else {
                    TEXT
                },
            );
        }
        let label = if rec {
            "停止"
        } else if timer {
            "取消"
        } else if self.video {
            "开始录像"
        } else {
            "拍照"
        };
        c.center(576, 290, label, 16, if enabled { TEXT } else { QUIET }, 116);
        if self.thumbnail {
            c.rect(526, 303, 100, 58, 4, MINT);
            c.media(528, 305, 96, 54, "@thumb", false);
        } else {
            c.rect(525, 307, 102, 50, 18, CARD);
            for i in 0..=3 {
                let ink = if self.grid { MINT } else { DIM };
                c.line(538 + i * 7, 322, 538 + i * 7, 343, 1, ink);
                c.line(538, 322 + i * 7, 559, 322 + i * 7, 1, ink);
            }
            c.center(
                591,
                332,
                "网格",
                16,
                if self.grid { MINT } else { TEXT },
                59,
            );
        }
    }
    fn settings(&self, c: &mut Canvas) {
        c.header("拍摄设置", "完成");
        for (i, opt) in SETTINGS.iter().enumerate() {
            let (x, y) = (16 + 205 * (i % 3) as i32, 87 + 81 * (i / 3) as i32);
            let value = self.values[i];
            let title = if i == AUDIO && self.values[INTERVAL] != 0 {
                "延时静音"
            } else {
                opt.choices
                    .iter()
                    .find(|(n, _)| *n == value)
                    .map_or("未知", |v| v.1)
            };
            let ink = if matches!(i, AUDIO | LIGHT) && value != 0 {
                AMBER
            } else if i == INTERVAL || i == 7 {
                SKY
            } else {
                MINT
            };
            c.card(x, y, 197, 73);
            c.text(x + 16, y + 21, opt.name, 16, DIM, 158);
            c.text(x + 16, y + 50, title, 19, ink, 163);
            c.line(x + 172, y + 30, x + 179, y + 37, 2, QUIET);
            c.line(x + 179, y + 37, x + 172, y + 44, 2, QUIET);
        }
        let (msg, _, warn) = self.notice.unwrap_or(("设置适用于当前相机会话", 0, false));
        c.center(320, 434, msg, 17, if warn { AMBER } else { DIM }, 600);
    }
    fn choices(&self, c: &mut Canvas, i: usize) {
        let opt = &SETTINGS[i];
        c.header(opt.name, "完成");
        let hint = match i {
            AUDIO if self.values[INTERVAL] != 0 => "此选择只对普通录像生效，延时摄影不录音",
            9 if self.values[10] != 0 => "手动快门仍在使用，感光度会锁定当前读数",
            10 if self.values[9] != 0 => "手动感光度仍在使用，快门会锁定当前读数",
            _ => opt.hint,
        };
        c.text(24, 115, hint, 18, DIM, 590);
        for (j, (v, name)) in opt.choices.iter().enumerate() {
            let (x, y) = (16 + 205 * (j % 3) as i32, 162 + 95 * (j / 3) as i32);
            c.button(x, y, 197, 82, name, *v == self.values[i]);
        }
    }
    fn consent(&self, c: &mut Canvas, i: usize) {
        let (title, desc, note, yes) = if i == AUDIO {
            (
                "允许录像时录音？",
                "普通录像开始后，麦克风会采集周围声音。",
                "延时摄影不录音，下次打开相机默认静音。",
                "允许录音",
            )
        } else {
            (
                "打开补光灯？",
                "确认后将立即开启设备补光灯。",
                "请避免直射眼睛。",
                "打开补光灯",
            )
        };
        c.header("拍摄设置", "");
        c.card(18, 97, 604, 236);
        c.center(320, 153, title, 25, TEXT, 552);
        c.center(320, 219, desc, 19, AMBER, 554);
        c.center(320, 275, note, 17, DIM, 550);
        c.button(20, 358, 290, 82, "取消", false);
        c.button(330, 358, 290, 82, yes, true);
    }
}

fn icon(c: &mut Canvas, x: i32, y: i32, index: usize, fg: &str, bg: &str) {
    match index {
        0 => {
            c.rect(x - 16, y - 10, 32, 23, 5, fg);
            c.rect(x - 9, y - 14, 18, 7, 3, fg);
            c.circle(x, y + 1, 8, bg);
            c.circle(x, y + 1, 5, fg);
        }
        1 => {
            c.rect(x - 16, y - 11, 22, 22, 5, fg);
            for n in 0..8 {
                c.line(x + 8 + n, y - 4 - n, x + 8 + n, y + 4 + n, 1, fg);
            }
        }
        2 => {
            c.rect(x - 15, y - 13, 30, 26, 5, fg);
            c.rect(x - 13, y - 11, 26, 22, 3, bg);
            c.circle(x + 6, y - 5, 3, fg);
            c.line(x - 12, y + 7, x - 5, y - 2, 2, fg);
            c.line(x - 5, y - 2, x + 5, y + 9, 2, fg);
            c.line(x + 2, y + 5, x + 8, y, 2, fg);
            c.line(x + 8, y, x + 12, y + 5, 2, fg);
        }
        _ => {
            for (dy, dx) in [(-9, -5), (0, 6), (9, -3)] {
                c.line(x - 13, y + dy, x + 13, y + dy, 2, fg);
                c.circle(x + dx, y + dy, 5, fg);
                c.circle(x + dx, y + dy, 2, bg);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn data(cam: &mut Camera, key: &str, val: &str) -> Action {
        cam.event(&Event::Data(key.into(), val.into()))
    }
    fn live() -> Camera {
        let mut cam = Camera::new();
        assert_eq!(cam.event(&Event::Tick(0)), request("model", "camera"));
        assert_eq!(data(&mut cam, "vision", "ready"), Action::Redraw);
        assert_eq!(data(&mut cam, "frame", "30"), Action::Redraw);
        cam
    }
    #[test]
    fn non_capturing_smoke_path() {
        let mut c = live();
        assert_eq!(c.values[AUDIO], 0);
        assert_eq!(c.values[RES], 1);
        assert_eq!(c.tap(520, 44), request("freeze", "1"));
        assert!(!matches!(c.tap(576, 224), Action::Request(..)));
        assert_eq!(data(&mut c, "frame", "12"), Action::None);
        assert_eq!(c.tap(520, 44), request("freeze", "0"));
        assert_eq!(c.tap(549, 420), Action::Redraw);
        assert_eq!(c.page, Page::Settings);
        assert_eq!(c.tap(520, 44), Action::Redraw);
        assert_eq!(c.page, Page::Preview);
        assert_eq!(c.event(&Event::Tap(46, 44)), Action::Home);
    }
    #[test]
    fn timer_is_cancelable_and_fires_exactly_once() {
        let mut c = live();
        c.tap(576, 125);
        assert_eq!(c.page, Page::Values(TIMER));
        assert_eq!(c.tap(300, 195), Action::Redraw);
        assert_eq!(c.page, Page::Preview);
        assert_eq!(c.values[TIMER], 3);
        assert_eq!(c.tap(576, 224), Action::Redraw);
        assert_eq!(c.countdown, Some(3000));
        assert_eq!(c.event(&Event::Back), Action::Redraw);
        assert_eq!(c.event(&Event::Tick(5000)), Action::Redraw);
        assert!(c.countdown.is_none() && c.pending.is_none());
        c.tap(576, 224);
        assert!(!matches!(c.event(&Event::Tick(7999)), Action::Request(..)));
        assert_eq!(c.event(&Event::Tick(8000)), request("capture", "photo"));
        assert_eq!(c.event(&Event::Tick(9000)), Action::None);
        assert_eq!(c.tap(576, 224), Action::None);
        assert!(!c.thumbnail);
        data(&mut c, "capture", "photo");
        assert!(c.thumbnail);
        assert_eq!(c.tap(571, 330), Action::Open("photos".into()));
        assert_eq!(c.tap(394, 420), Action::Open("photos".into()));
    }
    #[test]
    fn audio_and_light_are_not_enabled_by_selection_or_cancel() {
        for (i, x, key) in [(AUDIO, 540, "audio 1"), (LIGHT, 305, "light 1")] {
            let mut c = live();
            c.tap(549, 420);
            c.tap(x, 192);
            assert_eq!(c.page, Page::Values(i));
            assert_eq!(c.tap(301, 206), Action::Redraw);
            assert_eq!(c.page, Page::Allow(i));
            assert_eq!(c.tap(126, 401), Action::Redraw);
            assert_eq!(c.values[i], 0);
            c.tap(301, 206);
            assert_eq!(c.tap(488, 401), request("option", key));
            assert_eq!(c.values[i], 0);
            data(&mut c, "option", key);
            assert_eq!(c.values[i], 1);
            assert_eq!(c.page, Page::Settings);
        }
    }
    #[test]
    fn each_hardware_setting_waits_for_matching_ack() {
        for (i, opt) in SETTINGS.iter().enumerate() {
            if i == TIMER {
                continue;
            }
            for &(val, _) in opt.choices {
                let mut c = live();
                if c.values[i] == val {
                    continue;
                }
                let old = c.values[i];
                c.go(Page::Values(i));
                if i == AUDIO || i == LIGHT {
                    c.go(Page::Allow(i));
                }
                let value = format!("{} {val}", opt.key);
                assert_eq!(c.option(i, val), request("option", &value));
                assert_eq!(c.values[i], old);
                data(&mut c, "option", &value);
                assert_eq!(c.values[i], val);
            }
        }
        let mut c = live();
        c.option(RES, 2);
        data(&mut c, "option", "error");
        assert_eq!(c.values[RES], 1);
        c.option(RES, 2);
        data(&mut c, "vision", "error");
        assert_eq!(c.feed, Feed::Failed);
        assert_eq!(c.tap(520, 44), request("model", "camera"));
    }
    #[test]
    fn recording_blocks_settings_and_waits_for_stop_on_exit() {
        let mut c = live();
        c.tap(239, 420);
        assert_eq!(c.tap(576, 224), request("capture", "start"));
        assert!(c.recording.is_none());
        data(&mut c, "capture", "recording");
        assert!(c.muted);
        assert_eq!(c.tap(549, 420), Action::Redraw);
        assert_eq!(c.page, Page::Preview);
        assert!(!matches!(c.tap(394, 420), Action::Open(..)));
        assert_eq!(c.event(&Event::Back), request("capture", "stop"));
        assert_eq!(c.event(&Event::Back), Action::None);
        assert_eq!(data(&mut c, "capture", "video"), Action::Home);
        assert!(c.recording.is_none());
        assert_eq!(elapsed(65_999), "01:05");
        assert_eq!(elapsed(3_600_123), "1:00:00");
    }
    #[test]
    fn delayed_video_and_failure_notifications() {
        let mut c = live();
        c.tap(239, 420);
        c.values[TIMER] = 5;
        c.values[AUDIO] = 1;
        c.tap(576, 224);
        assert_eq!(c.event(&Event::Tick(5000)), request("capture", "start"));
        data(&mut c, "capture", "muted");
        assert!(c.muted);
        assert_eq!(c.recording, Some(5000));
        assert_eq!(c.tap(576, 224), request("capture", "stop"));
        data(&mut c, "capture", "partial");
        assert!(c.recording.is_none());
        assert!(c.notice.unwrap().2);
        c.values[INTERVAL] = 2;
        data(&mut c, "capture", "recording");
        assert!(c.muted);
        data(&mut c, "capture", "space");
        assert!(c.recording.is_none() && c.notice.unwrap().2);
    }
    #[test]
    fn screens_render_without_device_callbacks() {
        let mut c = live();
        let mut surface = Canvas::new();
        c.draw(&mut surface);
        c.tap(110, 194);
        c.tap(239, 420);
        c.values[TIMER] = 10;
        c.tap(576, 224);
        c.draw(&mut surface);
        c.event(&Event::Tick(10000));
        data(&mut c, "capture", "recording");
        c.draw(&mut surface);
        data(&mut c, "capture", "video");
        c.go(Page::Settings);
        c.draw(&mut surface);
        for i in 0..SETTINGS.len() {
            c.go(Page::Values(i));
            c.draw(&mut surface);
        }
        c.go(Page::Allow(AUDIO));
        c.draw(&mut surface);
        assert_eq!(surface.pixels.len(), 640 * 480 * 3);
    }
}
