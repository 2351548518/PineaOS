// One renderer for four device-backed previews. ID and TITLE are per-crate constants.
const INK: &str = "#0A2330";
const BLUE: &str = "#90CBFF";
fn req(k: &str, v: &str) -> Action {
    Action::Request(k.into(), v.into())
}
fn recognizer() -> bool {
    ID == "face_recognizer"
}
fn label() -> &'static str {
    match ID {
        "usb_pose_mario" => "USB 键盘",
        "usb_hand_ctrl" => "USB 触摸板",
        "face_tracking" => "双轴云台",
        _ => "本地人脸库",
    }
}
fn guide() -> &'static str {
    match ID {
        "usb_pose_mario" => "侧倾移动 · 跳起 S · 蹲下 ↓ · 举手 Z",
        "usb_hand_ctrl" => "食指定位 · 拇指与中指捏合按下",
        "face_tracking" => "绿色准星标示跟踪目标",
        _ => "单人正对镜头后，可长按确认学习",
    }
}
struct Page {
    started: bool,
    ready: bool,
    failed: bool,
    paused: bool,
    enabled: bool,
    marks: bool,
    half: bool,
    confirm: &'static str,
    notice: &'static str,
    now: u64,
    until: u64,
    frames: u64,
    fps: u64,
    epoch: u64,
    dims: (i32, i32),
    ms: i32,
    count: i32,
    summary: String,
    detail: String,
    boxes: Vec<[i32; 6]>,
}
impl Page {
    fn new() -> Self {
        Self {
            started: false,
            ready: false,
            failed: false,
            paused: false,
            enabled: false,
            marks: true,
            half: false,
            confirm: "",
            notice: "",
            now: 0,
            until: 0,
            frames: 0,
            fps: 0,
            epoch: 0,
            dims: (4, 3),
            ms: 0,
            count: 0,
            summary: String::new(),
            detail: String::new(),
            boxes: Vec::with_capacity(10),
        }
    }
    fn begin(&mut self) -> Action {
        *self = Self::new();
        self.started = true;
        req("model", ID)
    }
    fn note(&mut self, s: &'static str) -> Action {
        self.notice = s;
        self.until = self.now + 3200;
        Action::Redraw
    }
    fn frame(&mut self, s: &str) -> Action {
        let mut rows = s.lines();
        let mut dims = rows
            .next()
            .unwrap_or("")
            .split_whitespace()
            .filter_map(|d| d.parse::<i32>().ok());
        let (Some(w), Some(h), Some(ms)) = (dims.next(), dims.next(), dims.next()) else {
            return Action::None;
        };
        if !(16..=4096).contains(&w) || !(16..=4096).contains(&h) {
            return Action::None;
        }
        self.dims = (w, h);
        self.ms = ms;
        let mut head = rows.next().unwrap_or("").split('|');
        self.count = head.next().and_then(|s| s.parse().ok()).unwrap_or(0);
        self.summary.clear();
        self.detail.clear();
        self.summary.push_str(head.next().unwrap_or(""));
        self.detail.push_str(head.next().unwrap_or(""));
        let active = head.next() == Some("on");
        if self.enabled && !active {
            self.note("输出已停止，请检查连接或重新授权");
        }
        self.enabled = active;
        self.boxes.clear();
        for row in rows.take(10) {
            let mut b = [0; 6];
            let mut ns = row.split_whitespace().filter_map(|d| d.parse::<i32>().ok());
            if b.iter_mut().all(|x| {
                if let Some(n) = ns.next() {
                    *x = n;
                    n.unsigned_abs() <= 8192
                } else {
                    false
                }
            }) {
                self.boxes.push(b);
            }
        }
        self.frames += 1;
        if self.now.saturating_sub(self.epoch) >= 650 {
            self.fps = self.frames * 1000 / (self.now - self.epoch);
            self.epoch = self.now;
            self.frames = 0;
        }
        Action::Redraw
    }
    fn back(&mut self) -> Action {
        if self.confirm != "" {
            self.confirm = "";
            return Action::Redraw;
        }
        Action::Home
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(ms) => {
                self.now = *ms;
                if !self.started {
                    return self.begin();
                }
                if self.now >= self.until && self.notice != "" {
                    self.notice = "";
                    return Action::Redraw;
                }
                Action::None
            }
            Event::Data(k, v) if k == "vision" => {
                self.ready = v == "ready";
                self.failed = !self.ready;
                if self.failed {
                    self.confirm = "";
                    self.enabled = false;
                }
                Action::Redraw
            }
            Event::Data(k, v) if k == "frame" && self.ready && !self.paused => self.frame(v),
            Event::Data(k, v) if k == "control" => match v.as_str() {
                "enabled" => {
                    self.enabled = true;
                    self.note("已启用，暂停预览即断开")
                }
                "disabled" => {
                    self.enabled = false;
                    self.note("输出已停止")
                }
                "full" => {
                    self.half = false;
                    Action::Redraw
                }
                "half" => {
                    self.half = true;
                    Action::Redraw
                }
                "single" => self.note("需要一人正对镜头，请再试一次"),
                "known" => self.note("该人脸已经学习"),
                "saved" => self.note("已在本机保存新模板"),
                "cleared" => self.note("本应用的本地模板已清空"),
                "storage" => self.note("本地模板不可用，请检查存储"),
                "limit" => self.note("模板库已满，最多 32 人"),
                _ => {
                    self.enabled = false;
                    self.note(if ID == "face_tracking" {
                        "云台未启用，请检查 B2 / B3"
                    } else {
                        "连接失败，请检查 USB 设备模式"
                    })
                }
            },
            Event::Back | Event::Tap(0..=81, 0..=82) => self.back(),
            Event::Tap(22..=298, 335..=416) if self.confirm != "" => self.back(),
            Event::Hold(324..=616, 335..=416) if self.confirm != "" => {
                let op = self.confirm;
                self.confirm = "";
                req("control", op)
            }
            _ if self.confirm != "" => Action::None,
            Event::Tap(444..=627, 13..=80) => {
                if self.failed {
                    return self.begin();
                }
                if !self.ready {
                    return Action::None;
                }
                self.paused = !self.paused;
                self.enabled = false;
                self.frames = 0;
                self.epoch = self.now;
                req("freeze", if self.paused { "1" } else { "0" })
            }
            _ if !self.ready => Action::None,
            Event::Tap(19..=418, 92..=386) => {
                self.marks = !self.marks;
                Action::Redraw
            }
            Event::Tap(17..=320, 397..=459) => {
                if recognizer() {
                    self.confirm = "clear"
                } else if ID == "usb_hand_ctrl" {
                    if self.enabled {
                        return self.note("请先停用触摸板再切换范围");
                    }
                    return req("control", if self.half { "full" } else { "half" });
                } else {
                    self.marks = !self.marks;
                }
                Action::Redraw
            }
            Event::Tap(329..=622, 397..=459) => {
                if self.enabled {
                    return req("control", "off");
                }
                if self.paused {
                    return self.note("请先继续预览");
                }
                self.confirm = if recognizer() { "learn" } else { "on" };
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn prompt(&self, c: &mut Canvas) {
        let (title, a, b) = match self.confirm {
            "clear" => (
                "清空本应用的人脸库？",
                "仅删除本应用保存的人脸特征。",
                "删除后需重新学习，无法撤销。",
            ),
            "learn" => (
                "将这张脸加入本机人脸库？",
                "请先获得镜头前本人同意，确保画面仅有一人。",
                "只保存本地特征及编号，不保存照片。",
            ),
            _ if ID == "face_tracking" => (
                "允许云台转动？",
                "B2 和 B3 将输出 PWM，启动时舵机会移动。",
                "检查线路和活动空间，45 秒后自动停用。",
            ),
            _ if ID == "usb_hand_ctrl" => (
                "用手势控制电脑？",
                "食指移动光标，拇指和中指捏合时按下。",
                "确认 USB 连接的设备可信，2 分钟后自动停用。",
            ),
            _ => (
                "向电脑发送体感按键？",
                "身体动作将触发方向键、S 和 Z。",
                "确认已切换至目标窗口，2 分钟后自动停用。",
            ),
        };
        c.header(TITLE, "");
        c.card(20, 92, 600, 214);
        c.center(320, 143, title, 24, TEXT, 552);
        c.center(320, 205, a, 18, DIM, 550);
        c.center(320, 254, b, 17, AMBER, 555);
        c.button(22, 335, 276, 81, "取消", false);
        c.button(324, 335, 292, 81, "长按确认", true);
    }
    fn draw(&self, c: &mut Canvas) {
        if self.confirm != "" {
            self.prompt(c);
            return;
        }
        c.header(
            TITLE,
            if self.failed {
                "重试"
            } else if self.paused {
                "继续预览"
            } else if self.ready {
                "暂停"
            } else {
                ""
            },
        );
        if !self.ready {
            c.card(20, 95, 600, 345);
            c.circle(320, 209, 44, INK);
            c.circle(320, 209, 23, if self.failed { AMBER } else { MINT });
            c.circle(320, 209, 13, INK);
            c.center(
                320,
                299,
                if self.failed {
                    "相机或模型暂不可用"
                } else {
                    "准备本机模型"
                },
                22,
                TEXT,
                525,
            );
            c.center(
                320,
                343,
                if self.failed {
                    "检查镜头占用和模型文件后，点重试"
                } else {
                    "在设备上处理画面"
                },
                17,
                DIM,
                525,
            );
            return;
        }
        let (w, h) = self.dims;
        let pw = if 4 * h <= 3 * w { 400 } else { 300 * w / h }.max(2);
        let ph = (pw * h / w).min(300).max(2);
        let x = 218 - pw / 2;
        let y = 238 - ph / 2;
        c.rect(18, 88, 400, 300, 15, INK);
        c.media(x, y, pw, ph, "@camera", false);
        if self.marks {
            for &[a, b, u, v, score, idx] in &self.boxes {
                let l = x + (a * pw / w).clamp(0, pw - 1);
                let t = y + (b * ph / h).clamp(0, ph - 1);
                let r = x + ((a + u) * pw / w).clamp(0, pw - 1);
                let z = y + ((b + v) * ph / h).clamp(0, ph - 1);
                if r <= l || z <= t {
                    continue;
                }
                let tone = if recognizer() && idx == 0 {
                    AMBER
                } else {
                    MINT
                };
                for (px, dx) in [(l, 1), (r, -1)] {
                    for (py, dy) in [(t, 1), (z, -1)] {
                        c.line(px, py, px + dx * ((r - l) / 3).min(14), py, 2, tone);
                        c.line(px, py, px, py + dy * ((z - t) / 3).min(14), 2, tone);
                    }
                }
                if ID == "face_tracking" {
                    let (mx, my) = ((l + r) / 2, (t + z) / 2);
                    c.circle(mx, my, 5, tone);
                    c.circle(mx, my, 2, INK);
                }
                if recognizer() {
                    let desc = if idx == 0 {
                        "未登记".to_string()
                    } else {
                        format!("#{}  {}%", idx, score)
                    };
                    let (lx, ty) = (l.min(x + pw - 99), (t - 29).max(y));
                    c.rect(lx, ty, 98, 27, 9, INK);
                    c.center(lx + 49, ty + 13, &desc, 15, tone, 94);
                }
            }
        }
        c.card(430, 88, 192, 300);
        let tone = if self.enabled { AMBER } else { MINT };
        c.circle(454, 115, 5, tone);
        c.text(
            469,
            115,
            if self.paused {
                "已暂停"
            } else if self.enabled {
                "正在控制"
            } else if recognizer() {
                "本机比对"
            } else {
                "仅预览"
            },
            17,
            tone,
            143,
        );
        c.center(526, 173, &self.summary, 22, TEXT, 174);
        c.center(526, 207, &self.detail, 16, DIM, 175);
        c.line(448, 235, 604, 235, 1, "#487184");
        for (i, (k, val)) in [
            ("目标", format!("{}", self.count)),
            ("帧率", format!("{} fps", self.fps)),
            ("采集", format!("{} ms", self.ms)),
        ]
        .iter()
        .enumerate()
        {
            let cy = 263 + 40 * i as i32;
            c.text(448, cy, k, 16, DIM, 60);
            c.center(557, cy, val, 17, BLUE, 93);
        }
        let left = if recognizer() {
            "清空模板"
        } else if ID == "usb_hand_ctrl" {
            if self.half {
                "范围 · 右半屏"
            } else {
                "范围 · 全屏"
            }
        } else if self.marks {
            "隐藏标记"
        } else {
            "显示标记"
        };
        let right = if recognizer() {
            "学习人脸".into()
        } else {
            format!("{}{}", if self.enabled { "停用" } else { "启用" }, label())
        };
        c.button(18, 398, 299, 60, left, false);
        c.button(329, 398, 293, 60, &right, !self.enabled);
        if !self.notice.is_empty() {
            c.rect(34, 333, 368, 43, 15, INK);
            c.center(218, 354, self.notice, 16, AMBER, 354);
        } else if self.now < 4800 {
            c.rect(34, 94, 368, 36, 12, INK);
            c.center(218, 112, guide(), 15, TEXT, 357);
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn ready() -> Page {
        let mut p = Page::new();
        assert_eq!(p.event(&Event::Tick(0)), req("model", ID));
        p.event(&Event::Data("vision".into(), "ready".into()));
        p.event(&Event::Data(
            "frame".into(),
            "640 480 32\n1|subject|sample|off\n7 6 120 80 95 1".into(),
        ));
        p
    }
    #[test]
    fn explicit_consent() {
        let mut p = ready();
        assert!(!p.enabled);
        assert_eq!(p.event(&Event::Tap(512, 421)), Action::Redraw);
        assert_eq!(p.event(&Event::Tap(512, 375)), Action::None);
        assert_eq!(
            p.event(&Event::Hold(512, 375)),
            req("control", if recognizer() { "learn" } else { "on" })
        );
        assert_eq!(p.event(&Event::Hold(512, 375)), Action::None);
    }
    #[test]
    fn preview_freeze_and_back() {
        let mut p = ready();
        p.enabled = true;
        assert_eq!(p.event(&Event::Tap(514, 42)), req("freeze", "1"));
        assert!(!p.enabled);
        assert_eq!(p.event(&Event::Tap(514, 42)), req("freeze", "0"));
        assert_eq!(p.event(&Event::Back), Action::Home);
    }
}
