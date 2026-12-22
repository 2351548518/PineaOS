//! Compact settings for the 640 × 480 display. Only the main screen owns
//! navigation. An unconfirmed change never leaves this Rust state machine.
use crate::{Action, Canvas, Event, TEXT, DIM, MINT, AMBER};
use std::collections::BTreeMap;
use std::fs;
#[path = "wifi.rs"]
mod wifi;
#[path = "reachability.rs"]
mod reachability;
#[path = "bluetooth.rs"]
mod bluetooth;
#[path = "icons.rs"]
mod icons;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Page {
    Main,
    Info,
    Network,
    Bluetooth,
    Display,
    Sound,
    Clock,
    Locale,
    Boot,
    Usb,
    Comm,
    Camera,
    Runtime,
    MaixPy,
    Desktop,
    About,
    Power,
}
use Page::*;

const PER_SHEET: usize = 8;
const TILES: [(Page, &str, &str); PER_SHEET * 2] = [
    (Network, "网络", "Wi-Fi 与 IP 地址"),
    (Display, "显示", "屏幕亮度"),
    (Bluetooth, "蓝牙", "设备连接与传输"),
    (Sound, "声音", "扬声器与麦克风"),
    (Clock, "日期与时间", "时区设置"),
    (Locale, "语言", "系统语言"),
    (Desktop, "桌面", "壁纸与快速启动"),
    (Boot, "开机自启", "启动应用"),
    (Info, "设备信息", "内存与存储"),
    (Usb, "USB 连接", "网卡与外设"),
    (Comm, "通信", "串口与协议"),
    (Camera, "AI ISP", "相机画质增强"),
    (Runtime, "运行库", "本机版本与文件"),
    (MaixPy, "MaixPy", "版本检查"),
    (About, "关于", "系统与硬件"),
    (Power, "电源", "重启与关机"),
];
fn tile_pos(n: usize) -> (i32, i32) {
    (16 + 308 * (n % 2) as i32, 83 + 85 * (n / 2) as i32)
}
const SHEETS: usize = TILES.len() / PER_SHEET;
impl Page {
    fn title(self) -> &'static str {
        TILES.iter().find(|v| v.0 == self).map_or("设置", |v| v.1)
    }
    fn key(self) -> &'static str {
        match self {
            Info => "info",
            Network => "network",
            Sound => "sound",
            Clock => "clock",
            Locale => "locale",
            Boot => "boot",
            Usb => "usb",
            Comm => "comm",
            Camera => "camera",
            Runtime => "runtime",
            MaixPy => "maixpy",
            About => "about",
            Power => "power",
            _ => "summary",
        }
    }
}

#[derive(Default)]
struct Meters {
    mem: u64,
    total: u64,
    uptime: u64,
    cpu: Option<u64>,
    npu: Option<u64>,
    temp: Option<u64>,
}
fn number(path: &str) -> Option<u64> {
    fs::read_to_string(path).ok()?.trim().parse().ok()
}
fn mhz(n: Option<u64>, div: u64) -> String {
    n.map_or_else(|| "—".into(), |v| format!("{} MHz", v / div))
}
impl Meters {
    fn memory_mib(data: &str, key: &str) -> u64 {
        data.lines()
            .find_map(|line| line.strip_prefix(key))
            .and_then(|value| value.split_whitespace().next()?.parse::<u64>().ok())
            .unwrap_or(0)
            / 1024
    }
    fn available() -> u64 {
        Self::memory_mib(
            &fs::read_to_string("/proc/meminfo").unwrap_or_default(),
            "MemAvailable:",
        )
    }
    fn read() -> Self {
        let mut m = Self::default();
        if let Ok(data) = fs::read_to_string("/proc/meminfo") {
            m.mem = Self::memory_mib(&data, "MemAvailable:");
            m.total = Self::memory_mib(&data, "MemTotal:");
        }
        m.uptime = fs::read_to_string("/proc/uptime")
            .unwrap_or_default()
            .split('.')
            .next()
            .and_then(|s| s.parse().ok())
            .unwrap_or(0);
        m.cpu = number("/sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq");
        m.npu = number("/sys/class/devfreq/3800000.ax_npu/cur_freq");
        m.temp = number("/sys/class/thermal/thermal_zone0/temp");
        m
    }
    fn same_readings(&self, other: &Self) -> bool {
        // Uptime is presented in whole minutes. The sensors are independent
        // of the storage figures returned by the settings adapter.
        self.mem == other.mem
            && self.total == other.total
            && self.uptime / 60 == other.uptime / 60
            && self.cpu == other.cpu
            && self.npu == other.npu
            && self.temp == other.temp
    }
    fn up(&self) -> String {
        format!("{} 时 {} 分", self.uptime / 3600, self.uptime % 3600 / 60)
    }
}

struct Choice {
    key: &'static str,
    id: String,
    label: String,
}
const LANGUAGES: [(&str, &str); 4] = [
    ("zh", "简体中文"),
    ("en", "English"),
    ("zh-tw", "繁體中文"),
    ("ja", "日本語"),
];
const LEVELS: [(&str, &str); 2] = [("speaker", "扬声器"), ("mic", "麦克风")];
const USB_ITEMS: [(&str, &str); 7] = [
    ("mode", "USB 模式"),
    ("rndis", "RNDIS 网卡"),
    ("ncm", "NCM 网卡"),
    ("uvc", "USB 视频"),
    ("hid_keyboard", "HID 键盘"),
    ("hid_mouse", "HID 鼠标"),
    ("hid_touchpad", "HID 触摸板"),
];
const PORTS: [(&str, &str); 5] = [
    ("default", "默认 UART4"),
    ("uart1", "UART1"),
    ("uart2", "UART2"),
    ("uart3", "UART3"),
    ("uart4", "UART4"),
];
pub struct Settings {
    page: Page,
    sheet: usize,
    bt: Option<bluetooth::Panel>,
    fields: BTreeMap<String, String>,
    fields_current: bool,
    meters: Meters,
    refresh: u64,
    light: Option<i32>,
    picking: bool,
    pending: Option<Choice>,
    result: &'static str,
    writing: bool,
    network_watch: Option<crate::network_watch::Watch>,
    network_hidden: bool,
    probe: reachability::Probe,
    wireless: Option<wifi::Wireless>,
}

fn hit(x: i32, y: i32, l: i32, t: i32, w: i32, h: i32) -> bool {
    (l..l + w).contains(&x) && (t..t + h).contains(&y)
}
fn request(key: &str, value: &str) -> Action {
    Action::Request(key.into(), value.into())
}
fn state(v: &str) -> &str {
    match v {
        "1" | "on" | "true" | "yes" | "enable" => "已开启",
        "0" | "off" | "false" | "no" | "disable" => "已关闭",
        _ => v,
    }
}
fn city(zone: &str) -> &str {
    match zone {
        "Asia/Shanghai" => "上海",
        "Asia/Hong_Kong" => "香港",
        "Asia/Tokyo" => "东京",
        "Asia/Singapore" => "新加坡",
        "Europe/London" => "伦敦",
        "Etc/UTC" => "协调世界时",
        _ => zone,
    }
}

impl Settings {
    pub fn new() -> Self {
        Self {
            page: Main,
            sheet: 0,
            bt: None,
            fields: BTreeMap::new(),
            fields_current: false,
            meters: Meters::default(),
            refresh: 0,
            light: None,
            picking: false,
            pending: None,
            result: "",
            writing: false,
            network_watch: None,
            network_hidden: false,
            probe: Default::default(),
            wireless: None,
        }
    }
    pub(super) fn can_idle(&self) -> bool {
        !matches!(self.page, Bluetooth | Desktop)
            && self.wireless.is_none()
            && !self.writing
            && self.pending.is_none()
    }
    fn update_meters(&mut self, meters: Meters) {
        if !self.meters.same_readings(&meters) {
            self.fields_current = false;
        }
        self.meters = meters;
    }
    fn field<'a>(&'a self, key: &str) -> &'a str {
        self.fields
            .get(key)
            .filter(|v| !v.is_empty())
            .map_or("—", String::as_str)
    }
    fn page_no(&self) -> i32 {
        self.field("page").parse::<i32>().unwrap_or(0).clamp(0, 999)
    }
    fn page_count(&self) -> i32 {
        self.field("pages")
            .parse::<i32>()
            .unwrap_or(1)
            .clamp(1, 1000)
    }
    fn sheet_items(&self) -> &'static [(Page, &'static str, &'static str)] {
        &TILES[self.sheet * PER_SHEET..(self.sheet + 1) * PER_SHEET]
    }
    fn turn(&mut self, delta: i32) -> Action {
        let next = (self.sheet as i32 + delta).clamp(0, SHEETS as i32 - 1) as usize;
        if next == self.sheet {
            return Action::None;
        }
        self.sheet = next;
        self.refresh = 0;
        Action::Redraw
    }
    fn enter(&mut self, page: Page) -> Action {
        self.fields.clear();
        self.fields_current = false;
        self.page = page;
        self.network_watch = None;
        self.network_hidden = false;
        self.probe = Default::default();
        self.wireless = None;
        self.bt = None;
        self.result = "";
        self.picking = false;
        self.pending = None;
        self.writing = false;
        self.refresh = 0;
        match page {
            Main => Action::Redraw,
            Bluetooth => {
                self.bt = Some(bluetooth::Panel::new());
                Action::Redraw
            }
            Info => {
                self.meters = Meters::read();
                request("settings", "info")
            }
            Desktop => {
                self.page = Main;
                request("shade", "")
            }
            Display => request("brightness", "read"),
            _ => request("settings", page.key()),
        }
    }
    fn choices(&mut self, target: i32) -> Action {
        let page = target.clamp(0, self.page_count() - 1);
        if self.picking && self.page_no() == page {
            return Action::None;
        }
        self.fields.clear();
        self.fields_current = false;
        self.picking = true;
        self.result = "";
        let kind = if self.page == Boot { "boot" } else { "zones" };
        request("settings", &format!("{kind}/{page}"))
    }
    fn back(&mut self) -> Action {
        if let Some(bt) = &mut self.bt {
            if let Some(a) = bt.back() {
                return a;
            }
        }
        if self.writing && self.page != MaixPy {
            return Action::None;
        }
        if self.pending.take().is_some() {
            self.result = "";
            self.writing = false;
            Action::Redraw
        } else if self.picking {
            self.enter(self.page)
        } else if self.page == Main {
            Action::Home
        } else {
            self.enter(Main)
        }
    }
    fn propose(&mut self, key: &'static str, id: &str, label: &str) -> Action {
        self.pending = Some(Choice {
            key,
            id: id.into(),
            label: label.into(),
        });
        self.result = "";
        Action::Redraw
    }
    fn toggle(&mut self, key: &'static str, name: &str) -> Action {
        let (id, word) = match (key, self.field(key)) {
            ("mode", "host") => ("device", "切换为设备模式"),
            ("mode", "device") => ("host", "切换为主机模式"),
            ("method", "none") => ("uart", "启用串口通信"),
            ("method", "uart") => ("none", "停用串口通信"),
            (_, "1") => ("0", "关闭"),
            (_, "0") => ("1", "开启"),
            _ => {
                self.result = "当前配置无法安全更改";
                return Action::Redraw;
            }
        };
        if matches!(key, "rndis" | "ncm")
            && id == "0"
            && self.field(if key == "rndis" { "ncm" } else { "rndis" }) != "1"
        {
            self.result = "请保留至少一张 USB 网卡";
            return Action::Redraw;
        }
        self.propose(key, id, &format!("{word}{name}"))
    }
    fn tap(&mut self, x: i32, y: i32) -> Action {
        if hit(x, y, 12, 16, 68, 64) {
            return self.back();
        }
        if let Some(choice) = &self.pending {
            if hit(x, y, 26, 354, 282, 72) {
                return self.back();
            }
            if self.page != Power && !self.writing && hit(x, y, 332, 354, 282, 72) {
                self.writing = true;
                if self.page == MaixPy {
                    return request("version", "maixpy");
                }
                return request("settings_set", &format!("{}:{}", choice.key, choice.id));
            }
            return Action::None;
        }
        if self.picking {
            if hit(x, y, 18, 392, 180, 62) {
                return self.choices(self.page_no() - 1);
            }
            if hit(x, y, 442, 392, 180, 62) {
                return self.choices(self.page_no() + 1);
            }
            for i in 0..6 {
                if hit(x, y, 18 + 306 * (i % 2), 92 + 99 * (i / 2), 298, 89) {
                    if let (Some(id), Some(name)) = (
                        self.fields.get(&format!("id{i}")),
                        self.fields.get(&format!("name{i}")),
                    ) {
                        let key = if self.page == Clock {
                            "timezone"
                        } else {
                            "boot"
                        };
                        self.pending = Some(Choice {
                            key,
                            id: id.clone(),
                            label: name.clone(),
                        });
                        self.result = "";
                        return Action::Redraw;
                    }
                }
            }
            return Action::None;
        }
        if hit(x, y, 448, 16, 176, 64) {
            return request("shade", "");
        }
        match self.page {
            Main => {
                if hit(x, y, 16, 417, 200, 48) {
                    return self.turn(-1);
                }
                if hit(x, y, 424, 417, 200, 48) {
                    return self.turn(1);
                }
                for (i, (p, _, _)) in self.sheet_items().iter().enumerate() {
                    let (l, t) = tile_pos(i);
                    if hit(x, y, l, t, 300, 78) {
                        return self.enter(*p);
                    }
                }
            }
            Bluetooth => return self.bt.as_mut().map_or(Action::None, |bt| bt.tap(x, y)),
            Display => {
                let step = if hit(x, y, 23, 278, 183, 68) {
                    -10
                } else if hit(x, y, 434, 278, 183, 68) {
                    10
                } else {
                    0
                };
                let value = if hit(x, y, 32, 174, 577, 76) {
                    Some(10 + ((x - 48).clamp(0, 544) * 90 + 272) / 544)
                } else if step != 0 {
                    self.light.map(|old| (old + step).clamp(10, 100))
                } else if hit(x, y, 224, 278, 192, 68) {
                    Some(60)
                } else {
                    None
                };
                if let Some(n) = value {
                    self.result = "";
                    return request("brightness", &n.to_string());
                }
                if hit(x, y, 24, 384, 592, 68) {
                    return request("shade", "");
                }
            }
            Sound => {
                for (i, (key, name)) in LEVELS.iter().enumerate() {
                    let y0 = 90 + i as i32 * 135;
                    if !hit(x, y, 30, y0 + 54, 580, 72) {
                        continue;
                    }
                    if let Ok(old) = self.field(key).parse::<u8>() {
                        let n = if x < 119 {
                            i32::from(old).saturating_sub(5).max(0)
                        } else if x > 521 {
                            (i32::from(old) + 5).min(100)
                        } else {
                            ((x - 134).clamp(0, 372) * 100 + 186) / 372
                        };
                        if n == i32::from(old) || old > 100 {
                            return Action::None;
                        }
                        self.pending = Some(Choice {
                            key,
                            id: n.to_string(),
                            label: format!("{name}  {old}% → {n}%"),
                        });
                        self.result = "";
                        return Action::Redraw;
                    }
                }
                if hit(x, y, 24, 393, 592, 60) {
                    return self.enter(Sound);
                }
            }
            Locale => {
                for (i, (id, name)) in LANGUAGES.iter().enumerate() {
                    let n = i as i32;
                    if hit(x, y, 18 + 306 * (n % 2), 124 + 111 * (n / 2), 298, 99)
                        && *id != self.field("locale")
                    {
                        self.pending = Some(Choice {
                            key: "locale",
                            id: id.to_string(),
                            label: name.to_string(),
                        });
                        self.result = "";
                        return Action::Redraw;
                    }
                }
                if hit(x, y, 24, 393, 592, 60) {
                    return self.enter(Locale);
                }
            }
            Network => {
                if hit(x, y, 18, 368, 194, 81) {
                    self.network_watch = None;
                    self.wireless = Some(wifi::Wireless::new());
                    return request("wifi", "scan");
                }
                if hit(x, y, 223, 368, 194, 81) {
                    self.network_watch = None;
                    self.wireless = Some(wifi::Wireless::qr_prompt());
                    return Action::Redraw;
                }
                if hit(x, y, 428, 368, 194, 81) {
                    return self.enter(Network);
                }
            }
            Power => {
                if hit(x, y, 34, 216, 572, 66) {
                    return self.enter(Power);
                }
                if self.field("guard") == "idle" {
                    if hit(x, y, 20, 335, 291, 93) {
                        return self.propose("power", "reboot", "重新启动设备");
                    }
                    if hit(x, y, 329, 335, 291, 93) {
                        return self.propose("power", "poweroff", "关闭设备");
                    }
                }
            }
            Usb => {
                if hit(x, y, 328, 313, 294, 67) {
                    return self.enter(Usb);
                }
                if self.field("guard") != "idle" {
                    return Action::None;
                }
                for (i, (key, label)) in USB_ITEMS.iter().enumerate() {
                    if hit(
                        x,
                        y,
                        18 + 310 * (i % 2) as i32,
                        88 + 75 * (i / 2) as i32,
                        294,
                        67,
                    ) {
                        return self.toggle(key, if *key == "mode" { "" } else { label });
                    }
                }
            }
            Comm => {
                if hit(x, y, 18, 95, 604, 76) {
                    return self.toggle("method", "");
                }
                for (i, (port, label)) in PORTS.iter().enumerate() {
                    if hit(
                        x,
                        y,
                        18 + 205 * (i % 3) as i32,
                        223 + 75 * (i / 3) as i32,
                        194,
                        65,
                    ) && self.field("port") != *port
                    {
                        return self.propose("port", port, label);
                    }
                }
                if hit(x, y, 428, 298, 194, 65) {
                    return self.enter(Comm);
                }
            }
            Boot | Clock if hit(x, y, 20, 368, 600, 81) => return self.choices(0),
            Info if hit(x, y, 20, 368, 600, 81) => return request("shade", ""),
            Camera if hit(x, y, 20, 368, 600, 81) => return self.toggle("isp", " AI ISP"),
            MaixPy if hit(x, y, 20, 368, 600, 81) => {
                return self.propose("version", "pypi.org", "查询 MaixPy 发布版本")
            }
            Runtime | About if hit(x, y, 20, 368, 600, 81) => return self.enter(self.page),
            _ => (),
        }
        Action::None
    }
    pub fn event(&mut self, e: &Event) -> Action {
        if let Some(w) = &mut self.wireless {
            if matches!(e,Event::Data(k,v) if k=="wifi" && v=="exit") {
                return self.enter(Network);
            }
            return w.event(e);
        }
        match e {
            Event::Back => self.back(),
            Event::Hold(332..=613, 354..=425) if self.page == Power && !self.writing => {
                if let Some(p) = &self.pending {
                    self.writing = true;
                    return request("settings_set", &format!("power:{}", p.id));
                }
                Action::None
            }
            Event::Tap(x, y) => self.tap(*x, *y),
            Event::Swipe(_, _, dx, dy)
                if self.page == Main
                    && dx.unsigned_abs() >= 48
                    && dx.unsigned_abs() > dy.unsigned_abs() =>
            {
                self.turn(-dx.signum())
            }
            Event::Swipe(_, _, dx, dy) if self.page == Bluetooth => self
                .bt
                .as_mut()
                .map_or(Action::None, |bt| bt.swipe(*dx, *dy)),
            Event::Swipe(_, _, dx, dy) if self.picking && self.pending.is_none() => {
                let delta = if dx.unsigned_abs() >= 60 && dx.unsigned_abs() > dy.unsigned_abs() {
                    -dx.signum()
                } else if dy.unsigned_abs() >= 68 {
                    -10 * dy.signum()
                } else {
                    0
                };
                self.choices(self.page_no() + delta)
            }
            Event::Swipe(x, y, dx, dy)
                if self.page == Sound
                    && self.pending.is_none()
                    && dx.unsigned_abs() > dy.unsigned_abs()
                    && dx.unsigned_abs() > 28 =>
            {
                if hit(*x, *y, 119, 144, 403, 72) || hit(*x, *y, 119, 279, 403, 72) {
                    return self.tap(x.saturating_add(*dx).clamp(134, 506), *y);
                }
                Action::None
            }
            Event::Swipe(x, y, dx, dy)
                if self.page == Display
                    && dx.unsigned_abs() > dy.unsigned_abs()
                    && dx.unsigned_abs() > 50 =>
            {
                if hit(*x, *y, 32, 174, 577, 76) {
                    return self.tap(x.saturating_add(*dx).clamp(48, 592), 205);
                }
                Action::None
            }
            Event::Data(k, v) if k == "focus" && self.page == Network => {
                let hidden = v != "1";
                if hidden == self.network_hidden {
                    return Action::None;
                }
                self.network_hidden = hidden;
                self.network_watch = None;
                self.refresh = 0;
                if hidden {
                    Action::None
                } else {
                    request("settings", "network")
                }
            }
            Event::Data(k, v) if k == "settings" || (k == "network" && self.page == Network) => {
                // Only the live native provider returns "network". A fixture
                // or a fallback adapter never opens a netlink subscription.
                if k == "network" && !self.network_hidden {
                    self.network_watch
                        .get_or_insert_with(crate::network_watch::Watch::open);
                } else {
                    self.network_watch = None;
                }
                let mut fields = BTreeMap::new();
                for (k, v) in v.split('|').filter_map(|kv| kv.split_once('=')).take(32) {
                    if k.len() <= 24 && v.len() <= 160 {
                        fields.insert(k.into(), v.into());
                    }
                }
                let changed = if self.network_watch.is_some() {
                    self.probe.update(&fields)
                } else if self.page == Network && !self.network_hidden {
                    self.probe.reset()
                } else {
                    false
                };
                if !changed && self.fields_current && fields == self.fields {
                    return Action::None;
                }
                self.fields = fields;
                self.fields_current = true;
                Action::Redraw
            }
            Event::Data(k, v) if k == "brightness" => {
                if let Some(n) = v.parse::<f32>().ok().filter(|n| (0.0..=100.0).contains(n)) {
                    self.light = Some(n.round() as i32);
                    self.result = "";
                } else {
                    self.light = None;
                    self.result = "设备未返回有效亮度，请重新打开显示页";
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "version" && self.page == MaixPy && self.writing => {
                self.writing = false;
                self.pending = None;
                if v == "error" {
                    self.result = "查询失败，请检查网络或系统时间";
                } else {
                    self.fields.insert("latest".into(), v.clone());
                    self.result = "已查询 PyPI 公开版本，不会自动安装";
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "settings_result" && self.writing => {
                self.writing = false;
                if self.page == Power {
                    self.pending = None;
                    self.fields.clear();
                    self.result = match v.as_str() {
                        "submitted" => "已向系统提交请求，请等待设备响应",
                        "blocked" => "连接保护生效，请断开远程连接后重试",
                        _ => "无法确认系统是否接受请求",
                    };
                    Action::Redraw
                } else if v == "ok" {
                    let a = self.enter(self.page);
                    self.result = if self.page == Usb {
                        "已保存，设备下次启动时生效"
                    } else {
                        "已保存"
                    };
                    a
                } else {
                    self.result = if v == "blocked" {
                        "远程连接保护生效，请先断开连接"
                    } else {
                        "未能确认更改，请取消并重新读取"
                    };
                    Action::Redraw
                }
            }
            Event::Tick(now) if self.page == Bluetooth => {
                self.bt.as_mut().map_or(Action::None, |bt| bt.tick(*now))
            }
            Event::Tick(now) if !self.picking && !self.network_hidden => {
                let link_change = self.network_watch.as_mut().is_some_and(|w| w.changed(*now));
                if *now < self.refresh && !link_change {
                    return Action::None;
                }
                // enter() has already sampled the detail page. The first
                // tick only arms its deadline, even late in a long session.
                let first = self.refresh == 0;
                let quick =
                    self.page == Clock || (self.network_watch.is_some() && self.probe.pending());
                self.refresh = now.saturating_add(if quick { 1000 } else { 5000 });
                match self.page {
                    Clock | Network | Info if first && !link_change => Action::None,
                    Clock | Network => request("settings", self.page.key()),
                    Info => {
                        self.update_meters(Meters::read());
                        request("settings", "info")
                    }
                    Main if self.sheet == 1 => {
                        let previous = self.meters.mem;
                        self.meters.mem = Meters::available();
                        if previous != self.meters.mem {
                            Action::Redraw
                        } else {
                            Action::None
                        }
                    }
                    _ => Action::None,
                }
            }
            _ => Action::None,
        }
    }

    fn draw_picker(&self, c: &mut Canvas) {
        c.header(
            if self.page == Clock {
                "选择时区"
            } else {
                "选择自启应用"
            },
            "",
        );
        for i in 0..6 {
            let key = format!("name{i}");
            if let Some(name) = self.fields.get(&key) {
                let x = 18 + 306 * (i % 2);
                let y = 92 + 99 * (i / 2);
                let id = self.field(&format!("id{i}"));
                let label = if self.page == Clock { city(id) } else { name };
                c.card(x, y, 298, 89);
                c.text(x + 15, y + 29, label, 20, TEXT, 266);
                c.text(x + 15, y + 61, id, 15, DIM, 266);
            }
        }
        if self.fields.contains_key("error") {
            c.center(320, 205, "无法读取选项，请返回重试", 20, AMBER, 584);
        }
        let n = self.page_no();
        c.button(18, 392, 180, 62, "上一页", n > 0);
        c.button(442, 392, 180, 62, "下一页", n + 1 < self.page_count());
        c.center(
            320,
            413,
            &format!("{} / {}", n + 1, self.page_count()),
            19,
            TEXT,
            210,
        );
        c.center(
            320,
            441,
            if self.page_count() > 10 {
                "上下滑动跳十页"
            } else {
                "左右滑动翻页"
            },
            15,
            DIM,
            222,
        );
    }
    fn draw_change(&self, c: &mut Canvas, choice: &Choice) {
        let boot = self.page == Boot;
        let title = match self.page {
            Boot => "确认开机自启",
            Locale => "确认更改语言",
            Sound => "确认更改音量",
            Usb => "确认 USB 配置",
            Comm => "确认通信配置",
            Camera => "确认 AI ISP",
            Power => "系统电源",
            MaixPy => "联网查询版本",
            _ => "确认更改时区",
        };
        c.header(title, "");
        c.card(24, 105, 592, 222);
        c.center(
            320,
            155,
            if self.page == Clock {
                city(&choice.id)
            } else {
                &choice.label
            },
            26,
            MINT,
            551,
        );
        let extra = match self.page {
            Sound => "仅修改默认值，不启动音频设备",
            Power => "长按下方确认按钮执行，操作无法撤销",
            Usb => "下次启动生效，设备模式变化可能使 USB SSH 不可用",
            Camera => "下次相机初始化时生效",
            _ => &choice.id,
        };
        c.center(320, 198, extra, 18, DIM, 551);
        let notice = if self.page == Locale {
            "支持系统语言的应用下次打开时生效，桌面仍使用中文"
        } else if self.page == Sound {
            "下次打开音频设备时生效，具体音量取决于应用"
        } else if self.page == Power {
            "请保存文件并停止采集，操作会中断所有任务"
        } else if self.page == Usb {
            "不会立即切换 USB 或重启设备"
        } else if self.page == Camera {
            "开启后会占用 NPU 资源，推理速度可能下降"
        } else if self.page == Comm {
            "仅更新应用默认配置，不会打开串口或发送数据"
        } else if self.page == MaixPy {
            "仅查公开版本，不代表本板可升级，不会安装软件"
        } else if !boot {
            "时区会影响系统时间显示与定时任务"
        } else if choice.id.is_empty() {
            "下次开机后将停留在桌面"
        } else {
            "应用可能自动启动镜头、麦克风或网络服务"
        };
        c.center(320, 251, notice, 18, TEXT, 550);
        c.center(
            320,
            293,
            if self.result.is_empty() && boot && !choice.id.is_empty() {
                "下次开机将直接运行此应用"
            } else {
                self.result
            },
            16,
            AMBER,
            550,
        );
        c.button(26, 354, 282, 72, "取消", false);
        let label = if self.writing {
            "处理中"
        } else {
            match self.page {
                Power => "长按确认",
                MaixPy => "确认查询",
                _ => "确认更改",
            }
        };
        c.button(332, 354, 282, 72, label, true);
    }
    fn draw_home(&self, c: &mut Canvas) {
        for (i, (p, name, caption)) in self.sheet_items().iter().enumerate() {
            let (x, y) = tile_pos(i);
            c.node("tile", x + 150, y + 39, name, false);
            c.card(x, y, 300, 78);
            icons::tile(c, *p, x + 39, y + 39);
            c.text(x + 79, y + 25, name, 23, TEXT, 184);
            if *p == Info && self.meters.mem > 0 {
                c.text(
                    x + 79,
                    y + 55,
                    &format!("{} MiB 可用", self.meters.mem),
                    16,
                    DIM,
                    184,
                );
            } else {
                c.text(x + 79, y + 55, caption, 16, DIM, 184);
            }
            icons::chevron(c, x + 275, y + 39, 1, DIM);
        }
        for (x, title, dir, active) in [
            (116, "上一页", -1, self.sheet > 0),
            (524, "下一页", 1, self.sheet + 1 < SHEETS),
        ] {
            if active {
                c.node("button", x, 442, title, false);
            }
            let ink = if active { MINT } else { "#698899" };
            icons::chevron(c, x + 48 * dir, 442, dir, ink);
            c.center(x, 442, title, 18, ink, 85);
        }
        for i in 0..SHEETS {
            let x = 320 + 32 * i as i32 - 16 * (SHEETS as i32 - 1);
            if i == self.sheet {
                c.rect(x - 13, 437, 26, 10, 5, MINT);
            } else {
                c.circle(x, 442, 5, "#56788A");
            }
        }
    }
    fn draw_info(&self, c: &mut Canvas) {
        let m = &self.meters;
        let free = self.field("free");
        let available = if m.total == 0 {
            "—".to_string()
        } else {
            format!("{} MiB", m.mem)
        };
        for (x, key, val, tot) in [
            (
                18,
                "可用内存",
                available,
                format!("系统可用总量 {} MiB", m.total),
            ),
            (
                326,
                "剩余存储",
                format!("{free} GiB"),
                format!("总容量 {} GiB", self.field("size")),
            ),
        ] {
            c.card(x, 92, 296, 122);
            c.text(x + 16, 115, key, 17, DIM, 267);
            c.text(x + 16, 153, &val, 24, MINT, 266);
            c.text(x + 16, 192, &tot, 16, DIM, 266);
        }
        c.card(18, 226, 604, 125);
        let temp = m
            .temp
            .map_or_else(|| "—".into(), |v| format!("{:.1} °C", v as f32 / 1000.));
        for (idx, (label, val)) in [
            ("开机时长", m.up()),
            ("CPU", mhz(m.cpu, 1000)),
            ("NPU", mhz(m.npu, 1000000)),
            ("芯片温度", temp),
        ]
        .iter()
        .enumerate()
        {
            let x = 94 + idx as i32 * 150;
            c.center(x, 259, label, 17, DIM, 142);
            c.center(x, 309, val, 19, TEXT, 142);
        }
        c.button(20, 368, 600, 81, "桌面壁纸与快速启动", true);
    }
    fn draw_light(&self, c: &mut Canvas) {
        c.node("slider", 320, 207, "亮度", false);
        let n = self.light.unwrap_or(10);
        c.card(18, 97, 604, 161);
        c.text(43, 138, "背光亮度", 21, TEXT, 279);
        c.text(
            469,
            138,
            &self.light.map_or("—".into(), |n| format!("{n}%")),
            26,
            MINT,
            136,
        );
        c.rect(48, 200, 544, 14, 7, "#436473");
        let width = 544 * (n - 10).max(0) / 90;
        if width > 0 {
            c.rect(48, 200, width, 14, 7.min(width / 2), MINT);
        }
        c.circle(48 + width, 207, 15, TEXT);
        c.button(23, 278, 183, 68, "调暗", false);
        c.button(224, 278, 192, 68, "60%", true);
        c.button(434, 278, 183, 68, "调亮", false);
        let msg = if self.result.is_empty() {
            "轻点或拖动调节亮度，最低 10%"
        } else {
            self.result
        };
        c.center(
            320,
            366,
            msg,
            16,
            if self.result.is_empty() { DIM } else { AMBER },
            578,
        );
        c.button(24, 384, 592, 68, "桌面壁纸与快速启动", false);
    }

    fn draw_pref(&self, c: &mut Canvas) {
        let (note, action) = if self.page == Locale {
            let current = self.field("locale");
            c.text(24, 100, "应用默认语言", 18, DIM, 560);
            for (i, (id, name)) in LANGUAGES.iter().enumerate() {
                let n = i as i32;
                c.button(
                    18 + 306 * (n % 2),
                    124 + 111 * (n / 2),
                    298,
                    99,
                    name,
                    current == *id,
                );
            }
            ("仅支持系统语言的应用会切换，桌面仍使用中文", "重新读取语言")
        } else {
            for (i, (key, name)) in LEVELS.iter().enumerate() {
                let y = 90 + i as i32 * 135;
                let n = self
                    .field(key)
                    .parse::<i32>()
                    .ok()
                    .filter(|v| (0..=100).contains(v));
                c.card(18, y, 604, 127);
                c.text(39, y + 31, name, 21, TEXT, 310);
                c.center(
                    557,
                    y + 31,
                    &n.map_or("—".into(), |v| format!("{v}%")),
                    22,
                    MINT,
                    117,
                );
                c.button(32, y + 55, 80, 60, "−", false);
                c.button(528, y + 55, 80, 60, "+", false);
                c.rect(134, y + 79, 372, 13, 6, "#436473");
                if let Some(v) = n {
                    let w = v * 372 / 100;
                    if w > 0 {
                        c.rect(134, y + 79, w, 13, 6.min(w / 2), MINT);
                    }
                    c.circle(134 + w, y + 85, 13, TEXT);
                }
            }
            ("滑动选择或点按加减，下次打开音频设备生效。", "重新读取音量")
        };
        let failed = self.fields.contains_key("error")
            || (self.page == Sound && LEVELS.iter().any(|(key, _)| self.field(key) == "—"));
        let msg = if failed {
            "设备未返回有效配置，请重新读取"
        } else if self.result.is_empty() {
            note
        } else {
            self.result
        };
        c.center(
            320,
            372,
            msg,
            16,
            if failed {
                AMBER
            } else if self.result.is_empty() {
                DIM
            } else {
                MINT
            },
            608,
        );
        c.button(24, 393, 592, 60, action, false);
    }

    fn draw_network(&self, c: &mut Canvas) {
        for (i, (name, key)) in [
            ("Wi-Fi 地址", "wlan0"),
            ("无线信号", "signal"),
            ("无线网关", "gateway"),
            ("以太网", "eth0"),
            ("USB 网卡 0", "usb0"),
            ("USB 网卡 1", "usb1"),
        ]
        .iter()
        .enumerate()
        {
            let x = 18 + 310 * (i % 2) as i32;
            let y = 89 + 79 * (i / 2) as i32;
            c.card(x, y, 294, 72);
            c.text(x + 17, y + 21, name, 16, DIM, 256);
            c.text(x + 17, y + 49, self.field(key), 19, TEXT, 256);
        }
        let ((wifi, a), (map, b)) = self
            .probe
            .labels(self.field("wlan0"), self.field("gateway"));
        c.circle(40, 344, 5, a);
        c.text(56, 344, wifi, 17, a, 151);
        c.rect(213, 332, 1, 24, 0, "#426272");
        c.circle(236, 344, 5, b);
        c.text(252, 344, map, 17, b, 370);
        c.button(18, 368, 194, 81, "选择 Wi-Fi", true);
        c.button(223, 368, 194, 81, "扫码配网", false);
        c.button(428, 368, 194, 81, "重新检测", false);
    }
    fn draw_usb(&self, c: &mut Canvas) {
        for (i, (key, name)) in USB_ITEMS.iter().enumerate() {
            let x = 18 + 310 * (i % 2) as i32;
            let y = 88 + 75 * (i / 2) as i32;
            let label = match self.field(key) {
                "device" => "设备",
                "host" => "主机",
                v => state(v),
            };
            c.card(x, y, 294, 67);
            c.text(x + 15, y + 33, name, 18, TEXT, 158);
            c.center(
                x + 235,
                y + 33,
                label,
                17,
                if label == "已开启" { MINT } else { DIM },
                109,
            );
        }
        c.button(328, 313, 294, 67, "重新检查连接", false);
        c.center(
            320,
            401,
            &format!(
                "只读    大容量存储 {}    ADB {}",
                state(self.field("mass_storage")),
                state(self.field("hid_adb"))
            ),
            16,
            DIM,
            590,
        );
        let msg = if self.field("guard") != "idle" {
            "检测到远程会话或状态不明，仅允许查看"
        } else if self.result.is_empty() {
            "点按更改下次启动配置，请保留至少一张 USB 网卡"
        } else {
            self.result
        };
        c.center(320, 437, msg, 17, AMBER, 600);
    }
    fn draw_comm(&self, c: &mut Canvas) {
        let method = match self.field("method") {
            "uart" => "已启用",
            "none" => "已关闭",
            _ => "未知",
        };
        c.button(
            18,
            95,
            604,
            76,
            &format!("串口通信   ·   {method}   ·   点按切换"),
            method == "已启用",
        );
        c.text(24, 197, "应用默认串口", 17, DIM, 598);
        for (i, (port, name)) in PORTS.iter().enumerate() {
            c.button(
                18 + 205 * (i % 3) as i32,
                223 + 75 * (i / 3) as i32,
                194,
                65,
                name,
                self.field("port") == *port,
            );
        }
        c.button(428, 298, 194, 65, "重新读取", false);
        c.center(
            320,
            395,
            "不修改引脚映射或调试串口，应用下次初始化时生效。",
            16,
            DIM,
            594,
        );
        c.center(320, 436, self.result, 16, AMBER, 600);
    }
    fn draw_power(&self, c: &mut Canvas) {
        let idle = self.field("guard") == "idle";
        c.card(18, 92, 604, 210);
        c.center(
            320,
            131,
            "重启或关机将停止正在运行的所有任务",
            20,
            TEXT,
            570,
        );
        let msg = if !self.result.is_empty() {
            self.result
        } else if idle {
            "继续前请先保存文件"
        } else {
            "检测到远程会话或状态不明，电源操作已锁定"
        };
        c.center(320, 181, msg, 17, AMBER, 575);
        c.button(34, 216, 572, 66, "重新检查连接", false);
        c.button(20, 335, 291, 93, "重新启动", idle);
        c.button(329, 335, 291, 93, "关机", false);
    }
    pub fn draw(&self, c: &mut Canvas) {
        if let Some(w) = &self.wireless {
            return w.draw(c);
        }
        if let Some(choice) = &self.pending {
            return self.draw_change(c, choice);
        }
        if self.picking {
            return self.draw_picker(c);
        }
        c.header(self.page.title(), "控制中心");
        let f = |key| self.field(key);
        let (rows, hint, action): (Vec<(&str, &str)>, &str, &str) = match self.page {
            Main => return self.draw_home(c),
            Bluetooth => {
                if let Some(bt) = &self.bt {
                    bt.draw(c);
                }
                return;
            }
            Info => return self.draw_info(c),
            Display => return self.draw_light(c),
            Network => return self.draw_network(c),
            Sound | Locale => return self.draw_pref(c),
            Clock => (
                vec![("本地时间", f("clock")), ("当前时区", f("zone"))],
                "时区名称使用地区与城市，已运行的应用可能需要重新打开。",
                "选择时区",
            ),
            Boot => (
                vec![("当前启动项", f("boot"))],
                "从已安装的应用中选择，或恢复直接进入桌面。下次开机生效。",
                "选择启动项",
            ),
            Usb => return self.draw_usb(c),
            Comm => return self.draw_comm(c),
            Camera => (
                vec![("AI ISP", state(f("isp")))],
                "AI ISP 可改善画质，同时会占用部分 NPU 资源。",
                "切换 AI ISP",
            ),
            Runtime => (
                vec![
                    ("运行库版本", f("lib")),
                    ("系统版本", f("os")),
                    ("库文件大小", f("size")),
                ],
                "本页仅检查已安装文件，暂不支持单独升级运行库。",
                "重新读取",
            ),
            MaixPy => (
                vec![
                    ("本机 MaixPy", f("py")),
                    ("运行库版本", f("lib")),
                    ("PyPI 公开版本", f("latest")),
                ],
                "公开版本未经本板兼容性验证，本页不提供安装。",
                "联网查询 PyPI 版本",
            ),
            About => (
                vec![
                    ("设备", f("device")),
                    ("域名", f("host")),
                    ("系统版本", f("os")),
                    ("MaixPy", f("py")),
                    ("运行库", f("lib")),
                ],
                "本页不显示设备凭证。",
                "刷新设备信息",
            ),
            Power => return self.draw_power(c),
            Desktop => return,
        };
        c.card(18, 91, 604, 236);
        let step = 222 / rows.len() as i32;
        for (i, (k, v)) in rows.iter().enumerate() {
            let y = 98 + step / 2 + step * (i as i32);
            c.text(38, y, k, 18, DIM, 168);
            c.text(219, y, v, 19, TEXT, 381);
            if i > 0 {
                c.line(37, y - step / 2, 602, y - step / 2, 1, "#335664");
            }
        }
        let failed = self.fields.contains_key("error");
        let note = if failed {
            "设备未提供可靠读数，请重新读取"
        } else if self.result.is_empty() {
            hint
        } else {
            self.result
        };
        c.center(
            320,
            347,
            note,
            16,
            if failed {
                AMBER
            } else if self.result.is_empty() {
                DIM
            } else {
                MINT
            },
            602,
        );
        c.button(20, 368, 600, 81, action, true);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn data(s: &mut Settings, k: &str, v: &str) -> Action {
        s.event(&Event::Data(k.into(), v.into()))
    }

    #[test]
    fn only_live_network_can_watch_and_leaving_drops_the_subscription() {
        let mut s = Settings::new();
        let read = request("settings", "network");
        let payload = "wlan0=192.0.2.4";
        assert_eq!(data(&mut s, "network", payload), Action::None);
        assert!(s.network_watch.is_none());
        assert_eq!(s.enter(Network), read);
        data(&mut s, "settings", payload);
        assert!(s.network_watch.is_none());
        assert_eq!(data(&mut s, "network", payload), Action::None);
        assert!(s.network_watch.is_some());
        assert_eq!(data(&mut s, "settings", payload), Action::None);
        assert!(s.network_watch.is_none());
        for x in [105, 306] {
            s.enter(Network);
            data(&mut s, "network", payload);
            assert!(s.network_watch.is_some());
            s.tap(x, 400);
            assert!(s.wireless.is_some() && s.network_watch.is_none());
        }
        s.enter(Network);
        data(&mut s, "network", payload);
        s.back();
        assert!(s.network_watch.is_none());
    }

    #[test]
    fn manual_probe_reopens_network_without_changing_wifi() {
        let mut s = Settings::new();
        let read = request("settings", "network");
        assert_eq!(s.enter(Network), read);
        let payload = "wlan0=192.0.2.40|gateway=192.0.2.1|signal=-39 dBm";
        assert_eq!(data(&mut s, "network", payload), Action::Redraw);
        assert!(s.network_watch.is_some());
        let mut c = Canvas::new();
        c.watch(true);
        s.draw(&mut c);
        assert!(c.snapshot().contains("重新检测"));
        assert!(!c.snapshot().contains("192.0.2."));
        assert_eq!(s.tap(530, 405), read);
        assert!(s.network_watch.is_none() && s.wireless.is_none());
        assert_eq!(data(&mut s, "network", payload), Action::Redraw);
        assert_eq!(data(&mut s, "network", payload), Action::None);
    }

    #[test]
    fn covered_network_suspends_reads_and_rearms_timer_on_return() {
        let mut s = Settings::new();
        let read = request("settings", "network");
        s.enter(Network);
        data(&mut s, "network", "wlan0=未连接");
        assert_eq!(data(&mut s, "focus", "0"), Action::None);
        assert!(s.network_watch.is_none());
        assert_eq!(s.event(&Event::Tick(10_000)), Action::None);
        assert_eq!(data(&mut s, "focus", "1"), read);
        assert_eq!(data(&mut s, "focus", "1"), Action::None);
        data(&mut s, "network", "wlan0=未连接");
        assert!(s.network_watch.is_some());
        assert_eq!(s.event(&Event::Tick(10_001)), Action::None);
        // Test builds have no live sockets. The normal timer still works.
        assert_eq!(s.event(&Event::Tick(15_001)), read);
    }

    #[test]
    fn detail_entry_only_reads_once_and_rearms_on_manual_refresh() {
        let mut s = Settings::new();
        for (page, interval) in [(Clock, 1000u64), (Network, 5000), (Info, 5000)] {
            let read = request("settings", page.key());
            for start in [0u64, 91_000] {
                assert_eq!(s.enter(page), read);
                assert_eq!(data(&mut s, "settings", "error=1"), Action::Redraw);
                assert_eq!(s.event(&Event::Tick(start)), Action::None);
                assert_eq!(s.event(&Event::Tick(start + interval - 1)), Action::None);
                assert_eq!(s.event(&Event::Tick(start + interval)), read);
                assert_eq!(s.event(&Event::Tick(start + interval + 1)), Action::None);
            }
        }
    }

    #[test]
    fn unchanged_fields_skip_redraw_but_new_pages_and_link_changes_do_not() {
        let mut s = Settings::new();
        for _ in 0..2 {
            s.enter(Network);
            assert_eq!(
                data(&mut s, "settings", "wlan0=192.0.2.4|signal=-60 dBm"),
                Action::Redraw
            );
            assert_eq!(
                data(&mut s, "settings", "signal=-60 dBm|wlan0=192.0.2.4"),
                Action::None
            );
            assert_eq!(data(&mut s, "settings", "wlan0=未连接"), Action::Redraw);
            assert_eq!(s.field("signal"), "—");
        }
        s.enter(Clock);
        assert_eq!(data(&mut s, "settings", ""), Action::Redraw);
        assert_eq!(data(&mut s, "settings", ""), Action::None);
        s.choices(0);
        assert_eq!(data(&mut s, "settings", ""), Action::Redraw);
        assert_eq!(s.back(), request("settings", "clock"));
        assert_eq!(data(&mut s, "settings", ""), Action::Redraw);
    }

    #[test]
    fn meter_changes_refresh_even_with_identical_storage() {
        let mut s = Settings::new();
        s.page = Info;
        let disk = "free=1.0|size=8.0";
        assert_eq!(data(&mut s, "settings", disk), Action::Redraw);
        let sample = |uptime, temp| Meters {
            uptime,
            temp,
            ..Meters::default()
        };
        s.update_meters(sample(59, None));
        assert_eq!(data(&mut s, "settings", disk), Action::None);
        s.update_meters(sample(60, None));
        assert_eq!(data(&mut s, "settings", disk), Action::Redraw);
        s.update_meters(sample(65, Some(41_000)));
        assert_eq!(data(&mut s, "settings", disk), Action::Redraw);
        s.update_meters(sample(70, Some(41_000)));
        assert_eq!(data(&mut s, "settings", disk), Action::None);
        assert_eq!(
            data(&mut s, "settings", "free=0.9|size=8.0"),
            Action::Redraw
        );
    }

    #[test]
    fn second_sheet_only_updates_available_memory() {
        let mem = "MemTotal: 123456 kB\nMemFree: 9 kB\nMemAvailable:  20480 kB\n";
        assert_eq!(Meters::memory_mib(mem, "MemAvailable:"), 20);
        assert_eq!(
            Meters::memory_mib("MemAvailable: unknown", "MemAvailable:"),
            0
        );
        let mut s = Settings::new();
        s.meters.uptime = u64::MAX;
        s.meters.temp = Some(u64::MAX);
        s.turn(1);
        s.event(&Event::Tick(120));
        assert_eq!(s.refresh, 5120);
        assert_eq!(s.meters.uptime, u64::MAX);
        assert_eq!(s.meters.temp, Some(u64::MAX));
    }

    #[test]
    fn allow_idle_only_while_not_waiting_for_input_or_work() {
        let mut s = Settings::new();
        assert!(s.can_idle());
        s.turn(1);
        assert!(s.can_idle());
        s.enter(Network);
        assert!(s.can_idle());
        s.tap(320, 401);
        assert!(!s.can_idle());
        s.enter(MaixPy);
        assert!(s.can_idle());
        s.tap(120, 417);
        assert!(!s.can_idle());
        s.tap(480, 385);
        assert!(!s.can_idle());
        data(&mut s, "version", "9.9.9");
        assert!(s.can_idle());
    }

    #[test]
    fn settings_grid_and_back() {
        let mut s = Settings::new();
        let mut c = Canvas::new();
        for (i, (page, _, _)) in TILES.iter().enumerate() {
            if i == PER_SHEET {
                assert_eq!(s.event(&Event::Swipe(450, 220, -148, 5)), Action::Redraw);
            }
            let (x, y) = tile_pos(i % PER_SHEET);
            let a = s.event(&Event::Tap(x + 150, y + 39));
            assert_eq!(if *page == Desktop { Main } else { *page }, s.page);
            match page {
                Desktop => assert_eq!(a, request("shade", "")),
                Bluetooth => assert_eq!(a, Action::Redraw),
                Display => assert_eq!(a, request("brightness", "read")),
                _ => assert_eq!(a, request("settings", page.key())),
            }
            s.draw(&mut c);
            assert_eq!(s.event(&Event::Tap(535, 50)), request("shade", ""));
            assert_eq!(
                s.event(&Event::Back),
                if *page == Desktop {
                    Action::Home
                } else {
                    Action::Redraw
                }
            );
            assert_eq!(s.page, Main);
        }
        assert_eq!(s.event(&Event::Back), Action::Home);
    }

    #[test]
    fn home_navigation_publishes_only_visible_controls() {
        let mut s = Settings::new();
        let mut c = Canvas::new();
        c.watch(true);
        s.draw(&mut c);
        assert!(c.snapshot().contains("tile 474 122 0 显示"));
        assert!(c.snapshot().contains("tile 166 207 0 蓝牙"));
        assert!(!c.snapshot().contains("电源"));
        assert_eq!(c.snapshot().matches("tile ").count(), PER_SHEET);
        assert_eq!(s.event(&Event::Swipe(320, 200, 90, 9)), Action::None);
        assert_eq!(s.event(&Event::Swipe(320, 200, -90, 100)), Action::None);
        assert_eq!(s.event(&Event::Tap(524, 442)), Action::Redraw);
        c.clear();
        s.draw(&mut c);
        assert_eq!(c.snapshot().matches("tile ").count(), PER_SHEET);
        assert!(c.snapshot().contains("tile 474 377 0 电源"));
        assert!(!c.snapshot().contains("蓝牙"));
        assert_eq!(s.event(&Event::Tap(166, 122)), request("settings", "info"));
        assert_eq!(s.event(&Event::Back), Action::Redraw);
        assert_eq!(s.sheet, 1);
        assert_eq!(s.event(&Event::Tap(116, 442)), Action::Redraw);
        assert_eq!(s.sheet, 0);
        assert!(s.bt.is_none());
    }

    #[test]
    fn light_is_bounded_and_never_reuses_failed_readback() {
        let mut s = Settings::new();
        assert_eq!(s.enter(Display), request("brightness", "read"));
        data(&mut s, "brightness", "95");
        assert_eq!(s.tap(517, 300), request("brightness", "100"));
        assert_eq!(
            s.event(&Event::Swipe(540, 200, -700, 5)),
            request("brightness", "10")
        );
        assert_eq!(
            s.event(&Event::Swipe(540, 200, 150, 5)),
            request("brightness", "100")
        );
        data(&mut s, "brightness", "NaN");
        assert_eq!(s.tap(517, 300), Action::None);
    }

    #[test]
    fn timezone_requires_confirmation_and_verified_readback() {
        let mut s = Settings::new();
        s.enter(Clock);
        assert_eq!(s.tap(300, 400), request("settings", "zones/0"));
        data(
            &mut s,
            "settings",
            "id0=Asia/Tokyo|name0=东京|page=0|pages=16",
        );
        assert_eq!(s.event(&Event::Tick(6000)), Action::None);
        assert_eq!(s.tap(90, 120), Action::Redraw);
        assert_eq!(s.tap(90, 380), Action::Redraw);
        assert!(s.pending.is_none());
        assert_eq!(s.tap(90, 120), Action::Redraw);
        assert_eq!(
            s.tap(407, 380),
            request("settings_set", "timezone:Asia/Tokyo")
        );
        assert_eq!(s.tap(407, 380), Action::None);
        assert_eq!(s.event(&Event::Back), Action::None);
        assert_eq!(data(&mut s, "settings_result", "error"), Action::Redraw);
        assert!(s.pending.is_some());
        assert_eq!(
            s.tap(407, 380),
            request("settings_set", "timezone:Asia/Tokyo")
        );
        assert_eq!(
            data(&mut s, "settings_result", "ok"),
            request("settings", "clock")
        );
        assert!(!s.picking);
        let clock = "zone=Asia/Tokyo|clock=08:15:12";
        assert_eq!(data(&mut s, "settings", clock), Action::Redraw);
        assert_eq!(s.event(&Event::Tick(7200)), Action::None);
        assert_eq!(s.event(&Event::Tick(8200)), request("settings", "clock"));
        assert_eq!(data(&mut s, "settings", clock), Action::None);
        assert_eq!(s.result, "已保存");
    }

    #[test]
    fn startup_default_and_pages() {
        let mut s = Settings::new();
        s.enter(Boot);
        assert_eq!(s.tap(300, 400), request("settings", "boot/0"));
        data(&mut s, "settings", "page=0|pages=2");
        assert_eq!(
            s.event(&Event::Swipe(234, 140, -180, 8)),
            request("settings", "boot/1")
        );
        data(&mut s, "settings", "page=1|pages=2");
        assert_eq!(s.tap(520, 430), Action::None);
        assert_eq!(s.tap(120, 430), request("settings", "boot/0"));
        data(&mut s, "settings", "id0=|name0=只进入桌面|page=0|pages=2");
        assert_eq!(s.tap(120, 145), Action::Redraw);
        assert_eq!(s.tap(470, 401), request("settings_set", "boot:"));
    }

    #[test]
    fn sound_and_locale_changes_are_local_until_explicit_confirmation() {
        let mut s = Settings::new();
        s.enter(Sound);
        data(&mut s, "settings", "speaker=32|mic=54");
        assert_eq!(s.tap(550, 180), Action::Redraw);
        assert_eq!(s.event(&Event::Back), Action::Redraw);
        assert_eq!(s.event(&Event::Swipe(390, 304, -290, 9)), Action::Redraw);
        assert_eq!(s.tap(452, 377), request("settings_set", "mic:0"));
        data(&mut s, "settings_result", "ok");
        s.enter(Locale);
        data(&mut s, "settings", "locale=zh");
        assert_eq!(s.tap(102, 161), Action::None);
        assert_eq!(s.tap(442, 161), Action::Redraw);
        assert_eq!(s.tap(452, 377), request("settings_set", "locale:en"));
    }

    #[test]
    fn usb_and_power_require_current_guard_and_confirmation() {
        let mut s = Settings::new();
        s.enter(Usb);
        data(&mut s, "settings", "guard=busy|mode=device|rndis=1|ncm=0");
        assert_eq!(s.tap(100, 125), Action::None);
        data(&mut s, "settings", "guard=idle|mode=device|rndis=1|ncm=0");
        assert_eq!(s.tap(490, 108), Action::Redraw);
        assert!(s.pending.is_none());
        assert_eq!(s.tap(128, 168), Action::Redraw);
        assert_eq!(s.tap(422, 386), request("settings_set", "ncm:1"));
        s.enter(Power);
        data(&mut s, "settings", "guard=busy");
        assert_eq!(s.tap(510, 356), Action::None);
        data(&mut s, "settings", "guard=idle");
        assert_eq!(s.tap(510, 356), Action::Redraw);
        assert_eq!(s.tap(512, 380), Action::None);
        assert_eq!(
            s.event(&Event::Hold(512, 380)),
            request("settings_set", "power:poweroff")
        );
        assert_eq!(s.event(&Event::Hold(512, 380)), Action::None);
        data(&mut s, "settings_result", "submitted");
        assert!(!s.result.contains("已关机"));
    }

    #[test]
    fn online_wifi_can_scan_or_rescan_qr_before_switching() {
        let mut s = Settings::new();
        s.enter(Network);
        data(&mut s, "settings", "wlan0=192.0.2.5|signal=-42 dBm");
        assert_eq!(s.event(&Event::Tap(112, 401)), request("wifi", "scan"));
        data(
            &mut s,
            "wifi",
            "list online\n0 current-psk -40 Existing\n1 open -55 Guest",
        );
        assert_eq!(s.event(&Event::Tap(90, 218)), request("wifi", "select 1"));
        assert_eq!(data(&mut s, "wifi", "confirm"), Action::Redraw);
        assert_eq!(s.event(&Event::Back), request("wifi", "back"));
        data(
            &mut s,
            "wifi",
            "list reconnect\n0 psk -40 Existing\n1 open -55 Guest",
        );
        assert_eq!(s.event(&Event::Back), request("wifi", "exit"));
        for _ in 0..2 {
            assert_eq!(data(&mut s, "wifi", "exit"), request("settings", "network"));
            data(&mut s, "settings", "wlan0=192.0.2.5|signal=-42 dBm");
            assert_eq!(s.event(&Event::Tap(320, 401)), Action::Redraw);
            assert_eq!(s.event(&Event::Tap(456, 404)), request("wifi", "qr"));
            assert_eq!(data(&mut s, "wifi", "qr"), Action::Redraw);
            assert_eq!(
                data(&mut s, "wifi", "found psk New network"),
                Action::Redraw
            );
            assert_eq!(s.event(&Event::Tap(110, 401)), request("wifi", "exit"));
        }
    }

    #[test]
    fn disconnected_network_accepts_a_new_hotspot_without_returning_home() {
        let mut s = Settings::new();
        s.enter(Network);
        data(&mut s, "settings", "wlan0=未连接");
        let mut c = Canvas::new();
        s.draw(&mut c);
        assert_eq!(s.event(&Event::Tap(112, 401)), request("wifi", "scan"));
        data(&mut s, "wifi", "list reconnect\n0 psk -40 Laptop");
        assert_eq!(s.event(&Event::Tap(100, 155)), request("wifi", "select 0"));
        data(&mut s, "wifi", "edit");
        data(&mut s, "wifi", "length 8");
        assert_eq!(s.event(&Event::Tap(512, 421)), request("wifi", "continue"));
        data(&mut s, "wifi", "confirm");
        assert_eq!(s.event(&Event::Tap(100, 404)), request("wifi", "back"));
        data(&mut s, "wifi", "resume 8");
        assert_eq!(s.event(&Event::Back), request("wifi", "back"));
        data(&mut s, "wifi", "list reconnect\n0 psk -40 Laptop");
        assert_eq!(s.event(&Event::Back), request("wifi", "exit"));
        assert_eq!(data(&mut s, "wifi", "exit"), request("settings", "network"));
    }

    #[test]
    fn qr_and_release_lookups_only_start_after_user_confirmation() {
        let mut s = Settings::new();
        s.enter(Network);
        assert_eq!(s.tap(320, 401), Action::Redraw);
        assert_eq!(s.event(&Event::Tap(430, 390)), request("wifi", "qr"));
        assert_eq!(s.event(&Event::Back), request("wifi", "exit"));
        assert_eq!(data(&mut s, "wifi", "exit"), request("settings", "network"));
        s.enter(MaixPy);
        assert_eq!(s.tap(120, 417), Action::Redraw);
        assert_eq!(s.tap(480, 385), request("version", "maixpy"));
        data(&mut s, "version", "9.9.9");
        assert_eq!(s.field("latest"), "9.9.9");
    }
}
