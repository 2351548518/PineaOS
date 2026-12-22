//! BlueZ controls. Identifiers come only from validated service records.
//! User-facing names, text and pairing codes never become Agent node labels.
use super::{icons, hit};
use crate::{Action, Canvas, AMBER, DIM, MINT, TEXT};

#[path = "bluetooth_link.rs"]
mod link;

#[derive(PartialEq, Eq, Debug)]
struct Device {
    mac: String,
    name: String,
    kind: String,
    paired: bool,
    connected: bool,
    trusted: bool,
    rssi: i16,
    output: bool,
}

fn bit(v: &str) -> Option<bool> {
    match v {
        "0" => Some(false),
        "1" => Some(true),
        _ => None,
    }
}
fn clean(v: &str, n: usize) -> String {
    v.chars()
        .filter(|c| !c.is_control() && !matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'))
        .take(n)
        .collect()
}
impl Device {
    fn parse(f: &[&str]) -> Option<Self> {
        if f.len() < 8
            || f[1].len() != 17
            || !f[1].bytes().enumerate().all(|(i, b)| {
                if i % 3 == 2 {
                    b == b':'
                } else {
                    b.is_ascii_hexdigit()
                }
            })
        {
            return None;
        }
        let mac = f[1].to_ascii_uppercase();
        let name = clean(f[2].trim(), 80);
        Some(Self {
            name: if name.is_empty() { mac.clone() } else { name },
            mac,
            kind: clean(f[3], 20),
            paired: bit(f[4])?,
            connected: bit(f[5])?,
            trusted: bit(f[6])?,
            rssi: f[7].parse::<i16>().unwrap_or(0).clamp(-127, 0),
            output: f.get(8) == Some(&"1"),
        })
    }
    fn category(&self) -> &'static str {
        match self.kind.as_str() {
            "mouse" => "鼠标",
            "keyboard" => "键盘",
            "audio" => "音频设备",
            "phone" => "手机",
            "computer" => "电脑",
            _ => "其他设备",
        }
    }
    fn status(&self) -> &'static str {
        if self.output {
            "音频输出"
        } else if self.connected {
            "已连接"
        } else if self.paired {
            "已配对"
        } else {
            "未配对"
        }
    }
    fn signal(&self) -> String {
        if self.rssi < 0 {
            format!(" · {} dBm", self.rssi)
        } else {
            String::new()
        }
    }
}

#[derive(PartialEq, Eq, Debug)]
struct Prompt {
    id: String,
    name: String,
    note: String,
    kind: String,
}
impl Prompt {
    fn parse(f: &[&str]) -> Option<Self> {
        if f.len() != 5
            || f[1].is_empty()
            || f[1].len() > 80
            || !f[1]
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b"-_.:".contains(&b))
            || !matches!(
                f[4],
                "confirm" | "display" | "message" | "pin" | "passkey" | "service"
            )
        {
            return None;
        }
        Some(Self {
            id: f[1].into(),
            name: clean(f[2], 80),
            note: clean(f[3], 1024),
            kind: f[4].into(),
        })
    }
    fn digits(&self) -> bool {
        matches!(self.kind.as_str(), "pin" | "passkey")
    }
    fn title(&self) -> &'static str {
        match self.kind.as_str() {
            "service" => "确认服务连接",
            "display" => "配对验证码",
            "message" => "收到蓝牙消息",
            "pin" => "输入配对 PIN",
            "passkey" => "输入配对码",
            _ => "确认蓝牙配对",
        }
    }
}

#[derive(Default, PartialEq, Eq, Debug)]
struct State {
    power: bool,
    scan: bool,
    visible: bool,
    message: String,
    audio: bool,
    received: u32,
    prompt: Option<Prompt>,
    devices: Vec<Device>,
}
impl State {
    fn parse(data: &str) -> Option<Self> {
        let mut lines = data.lines();
        let f = lines.next()?.split('\t').collect::<Vec<_>>();
        if f.len() < 7 || f[0] != "S" {
            return None;
        }
        let mut state = Self {
            power: bit(f[1])?,
            scan: bit(f[2])?,
            visible: bit(f[3])?,
            message: clean(f[4], 160),
            audio: bit(f[5])?,
            received: f[6].parse().ok()?,
            ..Self::default()
        };
        for line in lines {
            let fields = line.split('\t').collect::<Vec<_>>();
            match fields[0] {
                "P" if state.prompt.is_none() => state.prompt = Some(Prompt::parse(&fields)?),
                "D" if state.devices.len() < 128 => {
                    if let Some(d) = Device::parse(&fields) {
                        if !state.devices.iter().any(|o| o.mac == d.mac) {
                            state.devices.push(d);
                        }
                    }
                }
                _ => (),
            }
        }
        Some(state)
    }
}

#[derive(PartialEq, Eq, Debug, Default)]
enum View {
    #[default]
    List,
    Device(String),
    Transfer,
}
#[derive(PartialEq, Eq, Debug, Default)]
enum Wait {
    #[default]
    Idle,
    Status,
    SkipOldStatus,
    Change,
}
const COUNT: usize = 3;
const KEYS: [&str; 12] = [
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "清空", "0", "退格",
];
#[derive(Default)]
pub(super) struct Panel {
    state: State,
    link: Option<link::Link>,
    wait: Wait,
    next: u64,
    ready: bool,
    offline: bool,
    view: View,
    page: usize,
    forgetting: bool,
    digits: String,
    message_page: usize,
}

impl Panel {
    pub fn new() -> Self {
        Self::default()
    }

    fn apply(&mut self, mut state: State) -> Action {
        if !state.power {
            self.view = View::List;
            self.forgetting = false;
            self.page = 0;
        }
        if state.prompt != self.state.prompt {
            self.digits.clear();
            self.message_page = 0;
            self.forgetting = false;
        }
        // Discovery order can change for every RSSI update. Do not reorder
        // existing rows during a scan or change the target of a detail view.
        let prev = &self.state.devices;
        if state.scan && self.state.scan {
            state.devices.sort_by_key(|d| {
                prev.iter()
                    .position(|o| o.mac == d.mac)
                    .unwrap_or(usize::MAX)
            });
        }
        if self.ready && self.state == state {
            return Action::None;
        }
        self.state = state;
        self.page = self.page.min(self.pages() - 1);
        if self.selected().is_none() {
            self.forgetting = false;
        }
        self.ready = true;
        self.offline = false;
        Action::Redraw
    }

    fn failed(&mut self) -> Action {
        let was_offline = self.offline;
        self.wait = Wait::Idle;
        self.link = None;
        self.ready = false;
        self.offline = true;
        self.forgetting = false;
        self.digits.clear();
        self.message_page = 0;
        self.state = State::default();
        self.view = View::List;
        self.page = 0;
        if was_offline {
            Action::None
        } else {
            Action::Redraw
        }
    }

    fn send(&mut self, cmd: String) -> Action {
        if self.changing() || !self.ready {
            return Action::None;
        }
        if !self.link.as_ref().is_some_and(|l| l.send(cmd)) {
            return self.failed();
        }
        self.wait = if self.wait == Wait::Status {
            Wait::SkipOldStatus
        } else {
            Wait::Change
        };
        Action::Redraw
    }
    fn changing(&self) -> bool {
        matches!(self.wait, Wait::Change | Wait::SkipOldStatus)
    }
    pub fn tick(&mut self, now: u64) -> Action {
        if self.wait != Wait::Idle {
            let Some(result) = self.link.as_ref().and_then(|l| l.poll()) else {
                return Action::None;
            };
            if self.wait == Wait::SkipOldStatus {
                self.wait = Wait::Change;
                return Action::None;
            }
            self.next = now.saturating_add(1800);
            let Some(state) = result else {
                return self.failed();
            };
            let changed = self.changing();
            self.wait = Wait::Idle;
            self.next = now.saturating_add(if changed {
                280
            } else if state.scan || state.visible || state.prompt.is_some() {
                650
            } else {
                1300
            });
            let redraw = self.apply(state);
            return if changed { Action::Redraw } else { redraw };
        }
        if now < self.next {
            return Action::None;
        }
        if self.link.is_none() {
            self.link = link::Link::open();
        }
        if !self.link.as_ref().is_some_and(|l| l.send("status".into())) {
            self.next = now.saturating_add(1800);
            return self.failed();
        }
        self.wait = Wait::Status;
        Action::None
    }
    fn pages(&self) -> usize {
        self.state.devices.len().div_ceil(COUNT).max(1)
    }
    fn selected(&self) -> Option<&Device> {
        let View::Device(mac) = &self.view else {
            return None;
        };
        self.state.devices.iter().find(|v| v.mac == *mac)
    }
    fn turn(&mut self, delta: i32) -> Action {
        let (current, pages) = if let Some(p) = &self.state.prompt {
            if p.kind != "message" {
                return Action::None;
            }
            (&mut self.message_page, message_pages(&p.note))
        } else {
            if self.view != View::List || self.forgetting {
                return Action::None;
            }
            let count = self.pages();
            (&mut self.page, count)
        };
        let n = (*current as i32 + delta).clamp(0, pages as i32 - 1) as usize;
        if n == *current {
            return Action::None;
        }
        *current = n;
        Action::Redraw
    }
    pub fn swipe(&mut self, dx: i32, dy: i32) -> Action {
        if self.changing() || dx.unsigned_abs().max(dy.unsigned_abs()) < 48 {
            return Action::None;
        }
        self.turn(if dx.unsigned_abs() > dy.unsigned_abs() {
            -dx.signum()
        } else {
            -dy.signum()
        })
    }
    pub fn back(&mut self) -> Option<Action> {
        if let Some(p) = &self.state.prompt {
            return Some(self.send(format!("reject {}", p.id)));
        }
        if self.forgetting {
            self.forgetting = false;
        } else if self.view != View::List {
            self.view = View::List;
        } else {
            return None;
        }
        Some(Action::Redraw)
    }
    pub fn tap(&mut self, x: i32, y: i32) -> Action {
        if self.changing() {
            return Action::None;
        }
        if !self.ready {
            if self.offline && hit(x, y, 150, 299, 340, 70) {
                self.next = 0;
                self.offline = false;
                return Action::Redraw;
            }
            return Action::None;
        }
        if let Some(p) = &self.state.prompt {
            if hit(x, y, 18, 394, 290, 64) {
                return self.send(format!("reject {}", p.id));
            }
            if hit(x, y, 332, 394, 290, 64) && p.kind != "display" {
                if p.digits() {
                    if self.digits.is_empty() {
                        return Action::None;
                    }
                    return self.send(format!("accept {} {}", p.id, self.digits));
                }
                return self.send(format!("accept {}", p.id));
            }
            if p.digits() {
                for (i, k) in KEYS.iter().enumerate() {
                    let (l, t) = key_pos(i);
                    if hit(x, y, l, t, 192, 43) {
                        match *k {
                            "清空" => self.digits.clear(),
                            "退格" => {
                                self.digits.pop();
                            }
                            _ if self.digits.len() < 6 => self.digits.push_str(k),
                            _ => return Action::None,
                        }
                        return Action::Redraw;
                    }
                }
            }
            if p.kind == "message" {
                if message_pages(&p.note) == 1 && hit(x, y, 18, 328, 604, 56) {
                    return self.send(format!("accept {} copy", p.id));
                }
                if hit(x, y, 18, 330, 180, 55) {
                    return self.turn(-1);
                }
                if hit(x, y, 442, 330, 180, 55) {
                    return self.turn(1);
                }
            }
            return Action::None;
        }
        let s = &self.state;
        match &self.view {
            View::List => {
                if hit(x, y, 18, 87, 194, 62) {
                    return self.send(format!("power {}", u8::from(!s.power)));
                }
                if !s.power {
                    return Action::None;
                }
                if hit(x, y, 223, 87, 194, 62) {
                    return self.send(format!("scan {}", u8::from(!s.scan)));
                }
                if hit(x, y, 428, 87, 194, 62) {
                    return self.send(format!("visible {}", u8::from(!s.visible)));
                }
                for i in 0..COUNT {
                    if hit(x, y, 18, 185 + 66 * i as i32, 604, 60) {
                        if let Some(d) = s.devices.get(self.page * COUNT + i) {
                            self.view = View::Device(d.mac.clone());
                            return Action::Redraw;
                        }
                    }
                }
                if hit(x, y, 18, 395, 165, 62) {
                    return self.turn(-1);
                }
                if hit(x, y, 457, 395, 165, 62) {
                    return self.turn(1);
                }
                if hit(x, y, 193, 395, 254, 62) {
                    self.view = View::Transfer;
                    return Action::Redraw;
                }
            }
            View::Transfer => {
                if hit(x, y, 18, 386, 604, 68) {
                    return self.send(format!("visible {}", u8::from(!s.visible)));
                }
            }
            View::Device(_) => {
                let Some(d) = self.selected() else {
                    return Action::None;
                };
                if self.forgetting {
                    if hit(x, y, 18, 394, 290, 64) {
                        self.forgetting = false;
                        return Action::Redraw;
                    }
                    if hit(x, y, 332, 394, 290, 64) && d.paired {
                        let cmd = format!("remove {}", d.mac);
                        self.forgetting = false;
                        self.view = View::List;
                        return self.send(cmd);
                    }
                    return Action::None;
                }
                if hit(x, y, 18, 232, 290, 65) {
                    let op = if d.connected {
                        "disconnect"
                    } else if d.paired {
                        "connect"
                    } else {
                        "pair"
                    };
                    return self.send(format!("{op} {}", d.mac));
                }
                if hit(x, y, 332, 232, 290, 65) && d.paired {
                    return self.send(format!("trust {} {}", d.mac, u8::from(!d.trusted)));
                }
                if hit(x, y, 18, 308, 290, 65) {
                    if d.paired {
                        self.forgetting = true;
                        return Action::Redraw;
                    }
                    if d.connected {
                        return self.send(format!("pair {}", d.mac));
                    }
                }
                if hit(x, y, 332, 308, 290, 65)
                    && d.kind == "audio"
                    && s.audio
                    && ((d.paired && d.connected) || d.output)
                {
                    return self.send(format!("audio {}", if d.output { "0" } else { &d.mac }));
                }
            }
        }
        Action::None
    }
}

fn key_pos(i: usize) -> (i32, i32) {
    (22 + (i % 3) as i32 * 202, 196 + (i / 3) as i32 * 48)
}
const LINE_LEN: usize = 22;
const MSG_LINES: usize = 4;
fn message_pages(note: &str) -> usize {
    note.chars().count().div_ceil(LINE_LEN * MSG_LINES).max(1)
}
// Draw private controls without exporting the action or the code to Agent.
fn private_button(c: &mut Canvas, x: i32, y: i32, w: i32, h: i32, label: &str, on: bool) {
    c.rect(x, y, w, h, 16, if on { MINT } else { "#2A5263" });
    c.center(
        x + w / 2,
        y + h / 2,
        label,
        20,
        if on { "#12343B" } else { TEXT },
        w - 14,
    );
}
fn footer(c: &mut Canvas, left: &str, right: &str, enabled: bool) {
    private_button(c, 18, 394, 290, 64, left, false);
    if !right.is_empty() {
        private_button(c, 332, 394, 290, 64, right, enabled);
    }
}

impl Panel {
    pub fn draw(&self, c: &mut Canvas) {
        if !self.ready {
            icons::tile(c, super::Bluetooth, 320, 187);
            c.center(
                320,
                249,
                if self.offline {
                    "蓝牙服务暂不可用"
                } else {
                    "正在读取蓝牙状态…"
                },
                23,
                TEXT,
                590,
            );
            if self.offline {
                c.button(150, 299, 340, 70, "重新连接服务", false);
            }
            return;
        }
        if let Some(p) = &self.state.prompt {
            self.draw_prompt(c, p);
            return;
        }
        match self.view {
            View::List => self.draw_list(c),
            View::Transfer => self.draw_transfer(c),
            View::Device(_) => self.draw_device(c),
        }
    }
    fn report(&self) -> &str {
        if self.changing() {
            "正在提交…"
        } else if !self.state.message.is_empty() {
            &self.state.message
        } else if self.state.scan {
            "正在搜索附近的设备…"
        } else if self.state.power {
            "蓝牙已开启"
        } else {
            "蓝牙已关闭"
        }
    }
    fn draw_list(&self, c: &mut Canvas) {
        let s = &self.state;
        let power = s.power;
        for (x, name, on) in [
            (
                18,
                if power {
                    "蓝牙已开"
                } else {
                    "开启蓝牙"
                },
                power,
            ),
            (
                223,
                if s.scan {
                    "停止搜索"
                } else {
                    "开始搜索"
                },
                s.scan,
            ),
            (
                428,
                if s.visible {
                    "停止可发现"
                } else {
                    "设为可发现"
                },
                s.visible,
            ),
        ] {
            if power || x == 18 {
                c.button(x, 87, 194, 62, name, on);
            } else {
                c.rect(x, 87, 194, 62, 22, "#1A3C4B");
                c.center(x + 97, 118, name, 18, "#78939E", 178);
            }
        }
        c.text(23, 167, self.report(), 17, MINT, 480);
        if !power || s.devices.is_empty() {
            icons::tile(c, super::Bluetooth, 320, 238);
            let (title, hint) = if !power {
                ("蓝牙已关闭", "开启后可以搜索并连接附近的设备")
            } else if s.scan {
                ("正在搜索附近的设备…", "请让对方设备进入配对模式")
            } else if s.visible {
                ("本机可被发现", "在手机或电脑上选择 PineaCAM 配对")
            } else {
                ("暂无设备", "点「开始搜索」查找耳机、键盘等设备")
            };
            c.center(320, 300, title, 23, TEXT, 580);
            c.center(320, 344, hint, 18, DIM, 580);
        }
        if !power {
            return;
        }
        let start = self.page * COUNT;
        if !s.devices.is_empty() {
            c.center(
                566,
                167,
                &format!("{} / {}", self.page + 1, self.pages()),
                17,
                DIM,
                100,
            );
        }
        for (i, d) in s.devices.iter().skip(start).take(COUNT).enumerate() {
            let t = 185 + 66 * i as i32;
            c.card(18, t, 604, 60);
            icons::device(c, &d.kind, 51, t + 30, d.connected);
            c.text(88, t + 18, &d.name, 20, TEXT, 380);
            c.text(
                88,
                t + 44,
                &format!(
                    "{}{}{}",
                    d.category(),
                    if d.trusted { " · 已信任" } else { "" },
                    d.signal()
                ),
                15,
                DIM,
                380,
            );
            c.center(
                528,
                t + 30,
                d.status(),
                18,
                if d.connected { MINT } else { DIM },
                114,
            );
            icons::chevron(c, 599, t + 30, 1, DIM);
        }
        if self.page > 0 {
            c.button(18, 395, 165, 62, "上一页", false);
        }
        if self.page + 1 < self.pages() {
            c.button(457, 395, 165, 62, "下一页", false);
        }
        c.button(193, 395, 254, 62, "蓝牙消息传输", false);
    }
    fn draw_transfer(&self, c: &mut Canvas) {
        let s = &self.state;
        c.card(18, 88, 604, 250);
        c.text(40, 122, "接收短文本", 23, TEXT, 278);
        c.text(400, 122, &format!("已接收 {} 条", s.received), 17, DIM, 202);
        c.text(
            40,
            164,
            "1   开启可发现，手机或电脑配对 PineaCAM。",
            18,
            TEXT,
            567,
        );
        c.text(
            40,
            204,
            "2   用支持 BLE 的客户端选择 Nordic UART。",
            18,
            TEXT,
            567,
        );
        c.text(
            40,
            244,
            "3   写入 RX 发送文本，订阅 TX 获取回执。",
            18,
            TEXT,
            567,
        );
        c.text(
            40,
            299,
            "限时 2 分钟 · 每条最多 36 字 · 需配对并加密",
            17,
            DIM,
            567,
        );
        c.center(320, 361, self.report(), 17, MINT, 596);
        c.button(
            18,
            386,
            604,
            68,
            if s.visible {
                "关闭可发现，停止接收"
            } else {
                "开启可发现并接收消息"
            },
            !s.visible,
        );
    }
    fn draw_device(&self, c: &mut Canvas) {
        let Some(d) = self.selected() else {
            c.center(320, 213, "设备已不在列表中", 22, TEXT, 590);
            c.center(320, 269, "返回蓝牙列表重新搜索", 18, DIM, 590);
            c.center(320, 327, self.report(), 17, MINT, 590);
            return;
        };
        c.card(18, 88, 604, 130);
        icons::device(c, &d.kind, 60, 133, d.connected);
        c.text(100, 117, &d.name, 22, TEXT, 480);
        c.text(100, 151, &d.mac, 18, DIM, 480);
        let trust = if d.trusted { " · 已信任" } else { "" };
        c.text(
            100,
            190,
            &format!("{} · {}{}{}", d.category(), d.status(), trust, d.signal()),
            17,
            MINT,
            484,
        );
        if self.forgetting {
            c.center(320, 267, "取消与这台设备的配对？", 23, TEXT, 570);
            c.center(
                320,
                320,
                "将断开连接并移除信任，下次使用需重新配对。",
                18,
                AMBER,
                592,
            );
            footer(c, "保留", "取消配对", true);
            return;
        }
        private_button(
            c,
            18,
            232,
            290,
            65,
            if d.connected {
                "断开连接"
            } else if d.paired {
                "连接设备"
            } else {
                "配对设备"
            },
            !d.connected,
        );
        if d.paired {
            private_button(
                c,
                332,
                232,
                290,
                65,
                if d.trusted {
                    "取消信任"
                } else {
                    "信任设备"
                },
                false,
            );
            private_button(c, 18, 308, 290, 65, "取消配对", false);
        } else if d.connected {
            private_button(c, 18, 308, 290, 65, "配对设备", true);
        }
        let help = if d.kind == "audio" {
            if !self.state.audio {
                "当前系统暂不支持蓝牙音频输出"
            } else if (d.paired && d.connected) || d.output {
                private_button(
                    c,
                    332,
                    308,
                    290,
                    65,
                    if d.output {
                        "切回扬声器"
                    } else {
                        "音频切到耳机"
                    },
                    !d.output,
                );
                if d.output {
                    "已选择此设备，重新开始播放后生效"
                } else {
                    "切换后，重新开始播放即可生效"
                }
            } else {
                "完成配对并连接后可切换音频输出"
            }
        } else if d.paired {
            "信任后可允许此设备重新连接"
        } else {
            "请先让对方设备进入配对模式"
        };
        c.center(320, 404, self.report(), 18, MINT, 600);
        c.center(320, 442, help, 16, DIM, 600);
    }
    fn draw_prompt(&self, c: &mut Canvas, p: &Prompt) {
        let pending = self.changing();
        c.text(26, 111, p.title(), 22, TEXT, 238);
        c.text(271, 111, &p.name, 18, MINT, 345);
        if p.digits() {
            c.text(
                26,
                164,
                if p.note.is_empty() {
                    "请输入 1 至 6 位数字"
                } else {
                    &p.note
                },
                18,
                DIM,
                316,
            );
            c.rect(352, 139, 263, 49, 15, "#204557");
            c.center(483, 164, &self.digits, 27, TEXT, 241);
            for (i, key) in KEYS.iter().enumerate() {
                let (x, y) = key_pos(i);
                private_button(c, x, y, 192, 43, key, false);
            }
            footer(
                c,
                "拒绝",
                if pending {
                    "提交中…"
                } else {
                    "提交配对码"
                },
                !pending && !self.digits.is_empty(),
            );
        } else if p.kind == "message" {
            c.card(18, 142, 604, 177);
            let mut letters = p
                .note
                .chars()
                .skip(self.message_page * LINE_LEN * MSG_LINES);
            for i in 0..MSG_LINES {
                let line: String = letters.by_ref().take(LINE_LEN).collect();
                c.text(38, 170 + i as i32 * 40, &line, 20, TEXT, 560);
            }
            let pages = message_pages(&p.note);
            if pages > 1 {
                if self.message_page > 0 {
                    private_button(c, 18, 330, 180, 55, "上一页", false);
                }
                if self.message_page + 1 < pages {
                    private_button(c, 442, 330, 180, 55, "下一页", false);
                }
                c.center(
                    320,
                    357,
                    &format!("{} / {pages}", self.message_page + 1),
                    18,
                    DIM,
                    195,
                );
            } else {
                private_button(c, 18, 328, 604, 56, "接收并放入键盘 · 2 分钟内可粘贴", true);
            }
            footer(
                c,
                "拒绝",
                if pending {
                    "提交中…"
                } else {
                    "确认接收"
                },
                !pending,
            );
        } else {
            let display = p.kind == "display";
            c.card(18, 147, 604, 208);
            c.center(
                320,
                202,
                if display {
                    "请在对方设备上输入此配对码"
                } else if p.kind == "service" {
                    "允许此设备使用蓝牙服务？"
                } else {
                    "请核对两台设备上的配对信息"
                },
                20,
                TEXT,
                572,
            );
            c.center(320, 266, &p.note, 32, MINT, 568);
            c.center(
                320,
                323,
                if display {
                    "等待对方完成配对…"
                } else {
                    "若设备不认识或信息不一致，请拒绝"
                },
                17,
                DIM,
                576,
            );
            footer(
                c,
                "拒绝",
                if display {
                    ""
                } else if pending {
                    "提交中…"
                } else if p.kind == "service" {
                    "允许连接"
                } else {
                    "同意配对"
                },
                !pending,
            );
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    const HEAD: &str = "S\t1\t1\t1\t扫描中\t1\t4\n";
    const FIRST: &str = "D\taa:bb:cc:dd:ee:01\t私人耳机\taudio\t1\t1\t1\t-59\t0\n";
    const SECOND: &str = "D\taa:bb:cc:dd:ee:02\t测试键盘\tkeyboard\t0\t0\t0\t0\n";

    fn snapshot(rows: &str) -> State {
        State::parse(&format!("{HEAD}{rows}")).unwrap()
    }

    #[test]
    fn validates_ids_and_ignores_invalid_devices() {
        assert!(State::parse("S\ttrue\t0\t0\tbad\t0\t0").is_none());
        assert!(State::parse(&format!("{HEAD}P\tid extra\tname\tcode\tconfirm")).is_none());
        let s = snapshot(&format!("{FIRST}{FIRST}D\t0\tName\tother\t1\t1\t0\t0\n"));
        assert_eq!(s.devices.len(), 1);
        assert_eq!(s.devices[0].mac, "AA:BB:CC:DD:EE:01");
        assert_eq!(s.received, 4);
    }

    #[test]
    fn unknown_state_cannot_toggle_power_and_status_does_not_race_actions() {
        let (link, tx, rx) = link::Link::mock();
        let mut p = Panel {
            link: Some(link),
            ..Panel::new()
        };
        assert_eq!(p.tap(116, 118), Action::None);
        assert_eq!(p.tick(0), Action::None);
        assert_eq!(tx.try_recv().unwrap(), "status");
        rx.send(Some(snapshot(""))).unwrap();
        assert_eq!(p.tick(20), Action::Redraw);
        assert_eq!(p.tick(1000), Action::None);
        assert_eq!(tx.try_recv().unwrap(), "status");
        assert_eq!(p.tap(320, 118), Action::Redraw);
        assert_eq!(tx.try_recv().unwrap(), "scan 0");
        assert_eq!(p.tap(320, 118), Action::None);
        rx.send(Some(snapshot(FIRST))).unwrap();
        rx.send(State::parse("S\t1\t0\t0\t已停止\t0\t0\n")).unwrap();
        assert_eq!(p.tick(1050), Action::None);
        assert_eq!(p.tick(1100), Action::Redraw);
        assert!(!p.state.scan && p.state.devices.is_empty());
    }

    #[test]
    fn details_follow_mac_and_unpair_needs_confirmation() {
        let (link, tx, rx) = link::Link::mock();
        let mut p = Panel {
            link: Some(link),
            ..Panel::new()
        };
        p.apply(snapshot(&format!("{FIRST}{SECOND}")));
        p.tap(322, 215);
        assert_eq!(p.selected().unwrap().kind, "audio");
        p.apply(snapshot(&format!("{SECOND}{FIRST}")));
        for (x, y, verb) in [
            (451, 340, "audio AA:BB:CC:DD:EE:01"),
            (451, 262, "trust AA:BB:CC:DD:EE:01 0"),
            (90, 263, "disconnect AA:BB:CC:DD:EE:01"),
        ] {
            assert_eq!(p.tap(x, y), Action::Redraw);
            assert_eq!(tx.try_recv().unwrap(), verb);
            rx.send(Some(snapshot(FIRST))).unwrap();
            p.tick(100);
        }
        assert_eq!(p.tap(130, 338), Action::Redraw);
        assert!(tx.try_recv().is_err());
        assert_eq!(p.back(), Some(Action::Redraw));
        assert!(!p.forgetting);
        p.tap(130, 338);
        p.tap(475, 422);
        assert_eq!(tx.try_recv().unwrap(), "remove AA:BB:CC:DD:EE:01");
        assert_eq!(p.view, View::List);
    }

    #[test]
    fn copy_only_with_explicit_tap() {
        let (link, _tx, rx) = link::Link::mock();
        let mut p = Panel {
            link: Some(link),
            ..Panel::new()
        };
        p.apply(snapshot("P\t47\t合成设备\t你好\tmessage\n"));
        assert_eq!(p.tap(260, 354), Action::Redraw);
        assert_eq!(_tx.try_recv().unwrap(), "accept 47 copy");
        rx.send(Some(snapshot("P\t48\t合成设备\t服务 0000110b\tservice\n")))
            .unwrap();
        p.tick(1100);
        assert_eq!(p.tap(260, 354), Action::None);
        assert_eq!(p.tap(423, 424), Action::Redraw);
        assert_eq!(_tx.try_recv().unwrap(), "accept 48");
    }

    #[test]
    fn private_pairing_and_messages_do_not_escape_to_nodes() {
        let (link, tx, rx) = link::Link::mock();
        let mut p = Panel {
            link: Some(link),
            ..Panel::new()
        };
        let mut c = Canvas::new();
        c.watch(true);
        p.apply(snapshot(FIRST));
        p.draw(&mut c);
        assert!(!c.snapshot().contains("私人耳机"));
        c.clear();
        p.apply(snapshot("P\t12\t设备名称\t配对\tpasskey\n"));
        for n in [10, 0, 1, 2, 3, 4, 5] {
            let (l, t) = key_pos(n);
            p.tap(l + 58, t + 20);
        }
        p.draw(&mut c);
        assert_eq!(p.digits, "012345");
        assert!(c.snapshot().is_empty());
        p.tap(475, 422);
        assert_eq!(tx.try_recv().unwrap(), "accept 12 012345");
        rx.send(Some(snapshot("P\t13\t设备名称\t123456\tdisplay\n")))
            .unwrap();
        p.tick(100);
        assert!(p.digits.is_empty());
        assert_eq!(p.tap(475, 422), Action::None);
        p.back();
        assert_eq!(tx.try_recv().unwrap(), "reject 13");
        rx.send(Some(snapshot(&format!(
            "P\t14\t设备名称\t{}\tmessage\n",
            "内容".repeat(89)
        ))))
        .unwrap();
        p.tick(200);
        p.swipe(-90, 0);
        p.draw(&mut c);
        assert_eq!(p.message_page, 1);
        assert!(c.snapshot().is_empty());
        p.tap(475, 422);
        assert_eq!(tx.try_recv().unwrap(), "accept 14");
    }
}
