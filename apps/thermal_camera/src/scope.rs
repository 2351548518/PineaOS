// Sensor scopes share layout, scales and touch geometry at compile time.
const INK: &str = "#091E2B";
const BLUE: &str = "#8BD7FF";
const WARM: &str = "#FF9E84";
const CMAPS: [&str; 6] = ["焰紫", "热铁", "冷色", "光谱", "夜色", "灰阶"];
fn is_tof() -> bool {
    ID == "tof_camera"
}
fn night() -> bool {
    ID == "thermal256_night_vision"
}
fn req(key: &str, v: &str) -> Action {
    Action::Request(key.into(), v.into())
}
fn guide() -> (&'static str, &'static str, &'static str) {
    match ID {
        "thermal_camera" => (
            "MLX90640  ·  32 × 24",
            "I²C 7     A8 / A9     地址 0x33",
            "点「融合」会同时打开可见光镜头",
        ),
        "thermal160_camera" => (
            "TN160  ·  160 × 120",
            "UART 2     /dev/ttyS2     2 → 4 Mbps",
            "仅连接对应的热成像模组，启动会发送握手命令",
        ),
        "tof_camera" => (
            "ToF 100  ·  25 / 50 / 100",
            "SPI 2     B18 – B21     40 – 750 mm",
            "点「融合」会打开镜头并切到 50 × 50",
        ),
        _ => (
            "红外 256  ·  256 × 192",
            "I²C 7     A8 / A9   +   SPI 2     B18 – B21",
            if night() {
                "初始化约 8 秒，切到融合或可见光时才开镜头"
            } else {
                "初始化约 8 秒，请保持模组供电稳定"
            },
        ),
    }
}
#[derive(Default)]
struct Page {
    active: bool,
    sample: bool,
    ready: bool,
    paused: bool,
    hud_off: bool,
    cmap: usize,
    mode: usize,
    sr: bool,
    resolution: i32,
    notice: String,
    now: u64,
    until: u64,
    stats: [i32; 11],
    zoom: i32,
    picked: Option<(i32, i32, String)>,
}
impl Page {
    fn new() -> Self {
        Self {
            resolution: 50,
            zoom: 100,
            ..Self::default()
        }
    }
    fn note(&mut self, value: &str) -> Action {
        self.notice = value.chars().take(40).collect();
        self.until = self.now + 3500;
        Action::Redraw
    }
    fn open(&mut self, sample: bool) -> Action {
        *self = Self::new();
        self.active = true;
        self.sample = sample;
        req("sensor", if sample { "sample" } else { "connect" })
    }
    fn back(&mut self) -> Action {
        if self.hud_off {
            self.hud_off = false;
            return Action::Redraw;
        }
        Action::Home
    }
    fn tap(&mut self, x: i32, y: i32, held: bool) -> Action {
        if self.hud_off {
            self.hud_off = false;
            return Action::Redraw;
        }
        if x < 82 && y < 83 {
            return self.back();
        }
        if !self.active {
            if (354..452).contains(&y) {
                if (20..265).contains(&x) && !held {
                    return self.open(true);
                }
                if (280..620).contains(&x) && held {
                    return self.open(false);
                }
                if x >= 280 {
                    return self.note("请检查接线，长按连接模组");
                }
            }
            return Action::None;
        }
        if x >= 448 && y < 80 {
            if self.ready {
                self.paused = !self.paused;
                return req("freeze", if self.paused { "1" } else { "0" });
            }
            *self = Self::new();
            return req("sensor", "close");
        }
        if !self.ready {
            return Action::None;
        }
        if (348..441).contains(&x) && y < 80 {
            *self = Self::new();
            return req("sensor", "close");
        }
        if (18..418).contains(&x) && (87..387).contains(&y) {
            let left = if is_tof() { 68 } else { 18 };
            let w = if is_tof() { 300 } else { 400 };
            if x >= left && x < left + w {
                self.picked = Some((x, y, "".into()));
                return req(
                    "spot",
                    &format!("{} {}", (x - left) * 1000 / w, (y - 87) * 1000 / 300),
                );
            }
        }
        if (432..622).contains(&x) && (320..383).contains(&y) {
            self.hud_off = true;
            return Action::Redraw;
        }
        if !(397..460).contains(&y) {
            return Action::None;
        }
        let i = (x - 17) / 153;
        if x < 17 || i >= 4 || (x - 17) % 153 >= 145 {
            return Action::None;
        }
        if i == 3 {
            if self.sample {
                return self.note("示例只用于查看功能，不保存数据");
            }
            if !held {
                return self.note("长按保存图像与原始阵列到本机");
            }
            return req("sensor", "save");
        }
        if i == 0 {
            return req("sensor", "palette");
        }
        if i == 1 {
            if ID == "thermal160_camera" {
                self.hud_off = true;
                return Action::Redraw;
            }
            if ID == "thermal256_camera" {
                return req("sensor", "sr");
            }
            return req("sensor", "mode");
        }
        if i == 2 {
            if is_tof() {
                return req("sensor", "resolution");
            }
            if night() {
                return req("sensor", "sr");
            }
            if ID == "thermal256_camera" {
                return req("sensor", "model");
            }
            return req("sensor", "range");
        }
        Action::None
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(n) => {
                self.now = *n;
                if !self.notice.is_empty() && self.now > self.until && self.ready {
                    self.notice.clear();
                    return Action::Redraw;
                }
                Action::None
            }
            Event::Back => self.back(),
            Event::Tap(x, y) => self.tap(*x, *y, false),
            Event::Hold(x, y) => self.tap(*x, *y, true),
            Event::Swipe(x, y, dx, dy)
                if self.ready
                    && self.mode > 0
                    && self.mode != 3
                    && *x >= 20
                    && *x < 618
                    && *y >= 96
                    && *y < 316 =>
            {
                if *x >= 430 {
                    req("zoom", if *dy < 0 { "1" } else { "-1" })
                } else {
                    req(
                        "pan",
                        &format!("{} {}", dx.clamp(&-240, &240), dy.clamp(&-200, &200)),
                    )
                }
            }
            Event::Data(k, v) if k == "sensor_error" => {
                *self = Self::new();
                self.note(v)
            }
            Event::Data(k, v) if k == "note" => self.note(v),
            Event::Data(k, v) if k == "sr_error" => {
                self.sr = false;
                self.note(v)
            }
            Event::Data(k, v) if k == "spot" => {
                if let Some((_, _, text)) = &mut self.picked {
                    *text = v.clone();
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "state" => {
                let mut s = v.split_whitespace().filter_map(|r| r.parse::<i32>().ok());
                self.cmap = s.next().unwrap_or(0).clamp(0, 5) as usize;
                self.mode = s.next().unwrap_or(0).clamp(0, 3) as usize;
                self.sr = s.next() == Some(1);
                self.resolution = s.next().unwrap_or(50);
                self.zoom = s.next().unwrap_or(100);
                self.picked = None;
                Action::Redraw
            }
            Event::Data(k, v) if k == "frame" && self.active => {
                let (values, spot) = v.split_once('|').unwrap_or((v.as_str(), ""));
                if let Some((_, _, text)) = &mut self.picked {
                    text.clear();
                    text.push_str(spot);
                }
                let mut a = values
                    .split_whitespace()
                    .filter_map(|q| q.parse::<i32>().ok());
                for n in &mut self.stats {
                    let Some(value) = a.next() else {
                        return Action::None;
                    };
                    *n = value.clamp(-99999, 99999);
                }
                if !self.ready {
                    self.notice.clear();
                }
                self.ready = true;
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn measure(&self, t: i32) -> String {
        if t == -99999 {
            "—".into()
        } else if is_tof() {
            format!("{t} mm")
        } else {
            format!("{:.1}°C", t as f32 / 10.)
        }
    }
    fn intro(&self, c: &mut Canvas) {
        let (model, wire, hint) = guide();
        c.header(TITLE, if self.active { "取消" } else { "" });
        c.card(19, 91, 602, 246);
        c.rect(39, 113, 142, 121, 19, INK);
        for y in 0..6 {
            for x in 0..8 {
                let score = (x - 4) * (x - 4) + (y - 2) * (y - 2);
                let color = match score {
                    0..=1 => "#FFE891",
                    2..=4 => WARM,
                    5..=9 => "#A76090",
                    10..=18 => "#5F608F",
                    _ => "#334A6B",
                };
                c.rect(51 + x * 15, 130 + y * 15, 12, 12, 3, color)
            }
        }
        c.text(205, 143, model, 22, TEXT, 398);
        c.text(205, 195, wire, 16, DIM, 399);
        c.center(320, 261, hint, 16, BLUE, 555);
        c.center(
            320,
            302,
            if self.notice.is_empty() {
                "连接将占用对应的硬件接口"
            } else {
                &self.notice
            },
            17,
            AMBER,
            560,
        );
        if self.active {
            c.center(320, 404, "正在建立连接…", 21, MINT, 580);
        } else {
            c.button(20, 357, 245, 89, "查看模拟样图", false);
            c.button(280, 357, 340, 89, "长按连接模组", true);
        }
    }
    fn draw(&self, c: &mut Canvas) {
        if !self.ready {
            self.intro(c);
            return;
        }
        if self.hud_off {
            c.media(
                if is_tof() { 80 } else { 0 },
                0,
                if is_tof() { 480 } else { 640 },
                480,
                "@sensor",
                false,
            );
            c.rect(18, 16, 160, 36, 12, INK);
            c.center(
                98,
                34,
                if self.sample {
                    "模拟 · 点按恢复"
                } else {
                    "点按恢复"
                },
                15,
                MINT,
                150,
            );
            return;
        }
        c.header(TITLE, if self.paused { "恢复" } else { "定格" });
        c.button(346, 22, 92, 51, "断开", false);
        let s = self.stats;
        let left = if is_tof() { 68 } else { 18 };
        let w = if is_tof() { 300 } else { 400 };
        c.rect(18, 87, 400, 300, 16, INK);
        c.media(left, 87, w, 300, "@sensor", false);
        if self.mode != 3 {
            for (ix, iy, tone, temp) in [
                (s[3], s[4], BLUE, s[1]),
                (s[5], s[6], WARM, s[2]),
                (500, 500, TEXT, s[0]),
            ] {
                if temp == -99999 {
                    continue;
                }
                let (x, y) = (
                    left + w * ix.clamp(0, 999) / 1000,
                    87 + 300 * iy.clamp(0, 999) / 1000,
                );
                for (radius, stroke, color) in [(10, 4, INK), (9, 2, tone)] {
                    c.line(x - radius, y, x + radius, y, stroke, color);
                    c.line(x, y - radius, x, y + radius, stroke, color)
                }
            }
        }
        c.rect(27, 95, 134, 33, 11, INK);
        c.center(
            94,
            111,
            if self.sample {
                "模拟数据"
            } else if self.paused {
                "定格"
            } else {
                "实时采集"
            },
            16,
            if self.sample { AMBER } else { MINT },
            126,
        );
        if let Some((x, y, val)) = &self.picked {
            c.circle(*x, *y, 6, MINT);
            c.rect(121, 336, 191, 37, 10, INK);
            c.center(216, 355, val, 17, TEXT, 183);
        }
        if !self.notice.is_empty() {
            c.rect(22, 338, 392, 44, 13, INK);
            c.center(218, 359, &self.notice, 16, AMBER, 375);
        }
        c.card(430, 87, 192, 300);
        let status = if self.mode == 1 || self.mode == 2 {
            format!("配准  {}%", self.zoom)
        } else {
            format!("{} × {}", s[7], s[8])
        };
        c.center(526, 114, &status, 17, TEXT, 175);
        for (i, key, tone) in [(0, "中心", MINT), (1, "最小", BLUE), (2, "最大", WARM)] {
            let y = 161 + i as i32 * 47;
            c.text(442, y, key, 16, DIM, 52);
            c.center(558, y, &self.measure(s[i]), 18, tone, 111);
        }
        c.line(445, 285, 607, 285, 1, "#416474");
        let lower = if self.mode == 1 || self.mode == 2 {
            "右栏滑动缩放".into()
        } else {
            format!("{} fps", s[9])
        };
        c.center(526, 307, &lower, 15, DIM, 174);
        c.button(442, 326, 167, 49, "全屏", false);
        let mut labels = [
            CMAPS[self.cmap].to_string(),
            ["主图", "融合", "边缘", "可见光"][self.mode].into(),
            if s[10] > 0 {
                "固定范围".into()
            } else {
                "自动范围".into()
            },
            "长按保存".into(),
        ];
        let sr = if self.sr { "超分开" } else { "超分关" };
        if self.mode == 0 {
            labels[1] = if is_tof() {
                "深度".into()
            } else {
                "热像".into()
            };
        }
        if night() {
            labels[2] = sr.into()
        }
        if ID == "thermal256_camera" {
            labels[1] = sr.into();
            labels[2] = format!("模型 {}", self.resolution)
        }
        if ID == "thermal160_camera" {
            labels[1] = "全屏".into()
        }
        if is_tof() {
            labels[2] = format!("{} × {}", self.resolution, self.resolution)
        }
        for (i, label) in labels.iter().enumerate() {
            c.button(
                18 + i as i32 * 153,
                399,
                145,
                58,
                label,
                i == 1 && self.mode != 0,
            )
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn hardware_requires_hold() {
        let mut page = Page::new();
        assert_eq!(page.event(&Event::Tap(439, 386)), Action::Redraw);
        assert!(!page.active);
        assert_eq!(page.event(&Event::Hold(439, 386)), req("sensor", "connect"));
        assert_eq!(page.event(&Event::Tap(514, 43)), req("sensor", "close"));
        assert_eq!(page.event(&Event::Back), Action::Home);
    }
    #[test]
    fn sample_cannot_save_or_connect() {
        let mut p = Page::new();
        assert_eq!(p.event(&Event::Tap(54, 400)), req("sensor", "sample"));
        p.event(&Event::Data(
            "frame".into(),
            "100 100 100 0 0 0 0 320 240 0 0".into(),
        ));
        assert_eq!(p.event(&Event::Hold(533, 420)), Action::Redraw);
        assert_eq!(p.event(&Event::Tap(529, 52)), req("freeze", "1"));
        assert!(p.sample);
    }
}
