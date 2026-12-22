//! The editor gets the length and a temporary strip of pixels, never a password string.
use super::{hit, request};
use crate::{Action, Canvas, Event, TEXT, DIM, MINT, AMBER, BG};
use pinea_sdk::{hid_keys, ime::Key};

#[derive(PartialEq)]
enum Stage {
    Scan,
    List,
    Edit,
    Confirm,
    Save,
    QrPrompt,
    Qr,
    Connecting,
    Result,
}
use Stage::*;
struct Ap {
    id: usize,
    name: String,
    kind: String,
    rssi: i32,
    current: bool,
}
impl Ap {
    fn parse(line: &str) -> Option<Self> {
        let mut fields = line.splitn(4, ' ');
        let id = fields.next()?.parse().ok()?;
        let mode = fields.next()?;
        let (kind, current) = match mode.strip_prefix("current-") {
            Some(protocol) => (protocol, true),
            None => (mode, false),
        };
        let rssi = fields.next()?.parse::<i32>().ok()?.clamp(-127, 0);
        let name = fields.next()?;
        if name.len() > 32 || name.is_empty() || name.chars().any(char::is_control) {
            return None;
        }
        Some(Self {
            id,
            kind: kind.into(),
            rssi,
            name: name.into(),
            current,
        })
    }
    fn supported(&self) -> bool {
        matches!(self.kind.as_str(), "psk" | "open")
    }
    fn security(&self) -> &str {
        match self.kind.as_str() {
            "psk" => "WPA2",
            "open" => "开放",
            _ => "仅查看",
        }
    }
}
const LOWER: [&str; 4] = ["1234567890", "qwertyuiop", "asdfghjkl-", "zxcvbnm_."];
const SYMBOLS: [&str; 4] = ["!@#$%^&*()", r#"[]{}<>\/|?"#, "+-_=,.:;~'", "\"\x60"];
const PAGE: usize = 4;
const CELLS: usize = 26;
const CELL: i32 = 16;
const FIELD_X: i32 = 53;
const FIELD_Y: i32 = 91;
const KEY_TOP: i32 = 125;
const ROW_H: i32 = 66;
const BOTTOM: [(i32, i32); 7] = [
    (12, 84),
    (101, 85),
    (191, 53),
    (249, 76),
    (330, 50),
    (385, 85),
    (475, 153),
];
fn key_rect(row: usize, col: usize, len: usize) -> (i32, i32, i32, i32) {
    // At most 10 keys per row. Keep the QWERTY centres aligned with the
    // numeric row and share the extra space on shorter rows.
    let pitch = (620 / len as i32).min(96);
    let left = (640 - len as i32 * pitch) / 2;
    (
        left + pitch * col as i32,
        KEY_TOP + row as i32 * ROW_H,
        pitch,
        ROW_H,
    )
}

pub(super) struct Wireless {
    stage: Stage,
    aps: Vec<Ap>,
    index: usize,
    page: usize,
    status: String,
    count: usize,
    caps: bool,
    symbols: bool,
    visible: bool,
    start: usize,
    from_qr: bool,
    cursor: usize,
    covered: bool,
}
impl Drop for Wireless {
    fn drop(&mut self) {
        let _ = hid_keys::poll(false);
    }
}
fn message(code: &str) -> &'static str {
    match code {
        "ok" => "Wi-Fi 已临时接入，网络服务或设备重启后失效",
        "saved" => "Wi-Fi 已接入，启动配置已写入并读回",
        "savefail" => "Wi-Fi 已临时接入，未能保存启动配置",
        "rollback" => "启动配置恢复未确认，重启前请检查 Wi-Fi",
        "mismatch" => "未找到名称和安全类型都匹配的网络",
        "online" => "当前已连接 Wi-Fi，可选择其他网络",
        "reconnect" => "原热点已断开，可直接选择其他 Wi-Fi",
        "ap" => "设备正在共享热点，请关闭热点后重新扫描",
        "multiple" => "有多个网络正在自动连接，请检查网络配置后重新扫描",
        "busy" => "Wi-Fi 正在切换状态，请稍候或点「重新扫描」",
        "ssh" => "检测到非 USB 的 SSH 会话，结束会话后可切换",
        "unknown" => "无法确认当前连接状态，请重新扫描",
        "changed" => "网络状态已变化，请重新扫描后再试",
        "restoring" => "未能连接所选 Wi-Fi",
        "recover" => "无法确认原网络已恢复，请检查连接状态",
        "dhcp" | "restoring_dhcp" => "未能获取新 IP 地址，请检查热点的地址分配",
        "auth" | "restoring_auth" => "多次连接未成功，请核对密码和热点设置",
        "scan" => "扫描失败，请检查 Wi-Fi 是否已开启",
        "expired" => "操作已超时，请重新扫描",
        "cleanup" => "无法确认临时网络已移除，请返回查看网络状态",
        "timeout" | "restoring_timeout" => "连接超时，请检查热点是否开启及信号强度",
        "unsupported" => "不支持此安全类型，请选择 WPA2 个人网络或开放网络",
        "invalid" => "当前网络或密码不支持临时连接",
        _ => "暂时无法操作，请返回检查网络状态",
    }
}
fn result_note(code: &str) -> &'static str {
    match code {
        "restoring" | "restoring_timeout" | "restoring_auth" | "restoring_dhcp" => {
            "已恢复原自动连接配置，原热点可用时会尝试重连"
        }
        "ok" | "saved" | "savefail" => "已获取本机地址，点「返回网络」检测 MAP 连接",
        "recover" | "cleanup" | "rollback" => "请返回网络信息检查当前连接和配置",
        _ => "点「重新扫描」可再次选择 Wi-Fi",
    }
}
fn send(cmd: &str) -> Action {
    request("wifi", cmd)
}

impl Wireless {
    pub(super) fn new() -> Self {
        Self {
            stage: Scan,
            aps: Vec::new(),
            index: 0,
            page: 0,
            status: String::new(),
            count: 0,
            caps: false,
            symbols: false,
            visible: true,
            start: 0,
            cursor: 0,
            covered: false,
            from_qr: false,
        }
    }
    pub(super) fn qr_prompt() -> Self {
        let mut w = Self::new();
        w.stage = QrPrompt;
        w
    }
    fn pages(&self) -> usize {
        self.aps.len().div_ceil(PAGE).max(1)
    }
    fn selected(&self) -> Option<&Ap> {
        self.aps.get(self.index)
    }
    fn can_select(&self) -> bool {
        matches!(self.status.as_str(), "ok" | "online" | "reconnect")
    }
    fn back(&self) -> Action {
        if self.stage == Edit {
            let _ = hid_keys::poll(false);
        }
        match self.stage {
            Edit | Save => send("back"),
            Confirm if !self.from_qr => send("back"),
            _ => send("exit"),
        }
    }
    fn update(&mut self, value: &str) -> Action {
        let mut lines = value.lines();
        let (kind, arg) = lines
            .next()
            .unwrap_or("")
            .split_once(' ')
            .unwrap_or((value, ""));
        match kind {
            "scan" => *self = Self::new(),
            "qr" => self.stage = Qr,
            "found" => {
                let Some((protocol, name)) = arg.split_once(' ') else {
                    return send("exit");
                };
                let Some(ap) = Ap::parse(&format!("0 {protocol} 0 {name}")) else {
                    return send("exit");
                };
                self.aps = vec![ap];
                self.index = 0;
                self.stage = Confirm;
                self.from_qr = true;
            }
            "list" => {
                // A link-state refresh or return from the editor uses the same
                // scan batch. Preserve the page and the adapter's row order.
                // A new scan explicitly resets the page in the "scan" branch.
                let mut aps: Vec<_> = lines.take(64).filter_map(Ap::parse).collect();
                if arg != "online" {
                    for ap in &mut aps {
                        ap.current = false;
                    }
                }
                let same = self.aps.len() == aps.len()
                    && self
                        .aps
                        .iter()
                        .zip(&aps)
                        .all(|(a, b)| a.id == b.id && a.name == b.name && a.kind == b.kind);
                if !same {
                    self.page = 0;
                }
                self.aps = aps;
                self.index = 0;
                self.count = 0;
                self.cursor = 0;
                self.start = 0;
                self.from_qr = false;
                self.stage = List;
                self.status = arg.into();
            }
            "edit" if self.selected().is_some() => {
                self.count = 0;
                self.cursor = 0;
                self.start = 0;
                self.visible = true;
                self.caps = false;
                self.symbols = false;
                self.stage = Edit;
            }
            "resume"
                if self.stage == Confirm
                    && !self.from_qr
                    && self.selected().is_some_and(|ap| ap.kind == "psk") =>
            {
                let Ok(n @ 0..=63) = arg.parse::<usize>() else {
                    return send("exit");
                };
                if self.count != n {
                    self.cursor = n;
                }
                self.count = n;
                self.start = self.start.min(n.saturating_sub(CELLS));
                self.stage = Edit;
            }
            "length" if self.stage == Edit => {
                self.count = arg.parse::<usize>().unwrap_or(0).min(63);
                self.cursor = self.count;
                self.start = self.count.saturating_sub(CELLS);
            }
            "edited" if self.stage == Edit => {
                let Some((n, pos)) = arg.split_once(' ') else {
                    return send("exit");
                };
                let (Ok(n @ 0..=63), Ok(pos)) = (n.parse::<usize>(), pos.parse::<usize>()) else {
                    return send("exit");
                };
                if pos > n {
                    return send("exit");
                }
                self.count = n;
                self.move_cursor(pos);
            }
            "confirm" if self.selected().is_some() => self.stage = Confirm,
            "save" if self.selected().is_some() => self.stage = Save,
            "connecting" => self.stage = Connecting,
            "result" => {
                self.aps.clear();
                self.count = 0;
                self.cursor = 0;
                self.status = arg.into();
                self.stage = Result;
            }
            _ => return Action::None,
        }
        if self.stage != Edit {
            let _ = hid_keys::poll(false);
        }
        Action::Redraw
    }
    fn turn(&mut self, next: bool) -> Action {
        self.page = if next {
            (self.page + 1).min(self.pages() - 1)
        } else {
            self.page.saturating_sub(1)
        };
        Action::Redraw
    }
    fn keys(&self, row: usize) -> &'static str {
        if self.symbols {
            SYMBOLS[row]
        } else {
            LOWER[row]
        }
    }
    fn key(&self, c: u8) -> u8 {
        if self.caps {
            c.to_ascii_uppercase()
        } else {
            c
        }
    }
    fn scroll(&mut self, next: bool) -> Action {
        // Overlap two characters so long entries can be checked across a boundary.
        let old = self.start;
        self.start = if next {
            (old + CELLS - 2).min(self.count.saturating_sub(CELLS))
        } else {
            old.saturating_sub(CELLS - 2)
        };
        if old == self.start {
            Action::None
        } else {
            Action::Redraw
        }
    }
    fn move_cursor(&mut self, position: usize) -> Action {
        let old = (self.cursor, self.start);
        self.cursor = position.min(self.count);
        self.start = self
            .start
            .min(self.count.saturating_sub(CELLS))
            .clamp(self.cursor.saturating_sub(CELLS), self.cursor);
        if old == (self.cursor, self.start) {
            Action::None
        } else {
            Action::Redraw
        }
    }
    fn input(&mut self, k: Key) -> Action {
        if self.stage != Edit || self.covered {
            return Action::None;
        }
        match k {
            Key::Char(c @ ' '..='~') if self.count < 63 => {
                if self.cursor == self.count {
                    send(&format!("key {}", c as u8))
                } else {
                    send(&format!(
                        "insert {} {} {}",
                        self.count, self.cursor, c as u8
                    ))
                }
            }
            Key::Backspace if self.cursor > 0 => {
                if self.cursor == self.count {
                    send("delete")
                } else {
                    send(&format!("erase {} {}", self.count, self.cursor - 1))
                }
            }
            Key::Delete if self.cursor < self.count => {
                send(&format!("erase {} {}", self.count, self.cursor))
            }
            Key::Left => self.move_cursor(self.cursor.saturating_sub(1)),
            Key::Right => self.move_cursor(self.cursor + 1),
            Key::Home => self.move_cursor(0),
            Key::End => self.move_cursor(self.count),
            Key::PageUp => self.move_cursor(self.cursor.saturating_sub(CELLS - 2)),
            Key::PageDown => self.move_cursor(self.cursor + CELLS - 2),
            Key::Cancel => self.back(),
            Key::Enter | Key::Submit if self.count >= 8 => {
                let _ = hid_keys::poll(false);
                send("continue")
            }
            Key::Shift => {
                self.caps = !self.caps;
                Action::Redraw
            }
            Key::ToggleVisibility => {
                self.visible = !self.visible;
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn keyboard(&mut self, x: i32, y: i32) -> Action {
        if hit(x, y, 510, 61, 119, 62) {
            return self.input(Key::ToggleVisibility);
        }
        if hit(x, y, 12, 61, 41, 62) {
            return self.scroll(false);
        }
        if hit(x, y, FIELD_X + CELLS as i32 * CELL, 61, 41, 62) {
            return self.scroll(true);
        }
        if hit(x, y, FIELD_X, 61, CELLS as i32 * CELL, 62) {
            return self.move_cursor(self.start + ((x - FIELD_X + CELL / 2) / CELL) as usize);
        }
        for row in 0..4 {
            let keys = self.keys(row);
            for (col, key) in keys.bytes().enumerate() {
                let (l, t, w, h) = key_rect(row, col, keys.len());
                if hit(x, y, l, t, w, h) {
                    return self.input(Key::Char(self.key(key) as char));
                }
            }
        }
        for (i, (l, w)) in BOTTOM.iter().copied().enumerate() {
            if hit(x, y, l, 392, w, 68) {
                return match i {
                    0 => self.input(Key::Shift),
                    1 => {
                        self.symbols = !self.symbols;
                        Action::Redraw
                    }
                    2 => self.input(Key::Left),
                    3 => self.input(Key::Char(' ')),
                    4 => self.input(Key::Right),
                    5 => self.input(Key::Backspace),
                    _ => self.input(Key::Submit),
                };
            }
        }
        Action::None
    }
    fn tap(&mut self, x: i32, y: i32) -> Action {
        if self.stage == Edit {
            if hit(x, y, 10, 5, 160, 55) {
                return self.back();
            }
        } else if hit(x, y, 12, 16, 68, 64) {
            return self.back();
        }
        match self.stage {
            QrPrompt => {
                if hit(x, y, 22, 364, 285, 80) {
                    return send("exit");
                }
                if hit(x, y, 333, 364, 285, 80) {
                    return send("qr");
                }
            }
            Qr if hit(x, y, 22, 364, 596, 80) => return send("exit"),
            Save if hit(x, y, 22, 364, 285, 80) => return self.back(),
            List => {
                if hit(x, y, 448, 16, 176, 64) {
                    return send("scan");
                }
                if hit(x, y, 18, 391, 160, 62) {
                    return self.turn(false);
                }
                if hit(x, y, 462, 391, 160, 62) {
                    return self.turn(true);
                }
                if hit(x, y, 192, 391, 256, 62) {
                    return send("exit");
                }
                if !self.can_select() {
                    return Action::None;
                }
                for n in 0..PAGE {
                    if !hit(x, y, 18, 123 + 66 * n as i32, 604, 60) {
                        continue;
                    }
                    self.index = self.page * PAGE + n;
                    if let Some(ap) = self.selected() {
                        if ap.supported() {
                            return send(&format!("select {}", ap.id));
                        }
                    }
                }
            }
            Edit => return self.keyboard(x, y),
            Confirm => {
                if hit(x, y, 18, 364, 194, 80) {
                    return self.back();
                }
                if hit(x, y, 223, 364, 194, 80) {
                    return send("confirm");
                }
                if hit(x, y, 428, 364, 194, 80) {
                    return send("save");
                }
            }
            Result => {
                if hit(x, y, 22, 364, 285, 80) {
                    return send("exit");
                }
                if hit(x, y, 333, 364, 285, 80) {
                    return send("scan");
                }
            }
            Connecting if hit(x, y, 22, 363, 596, 80) => return send("exit"),
            _ => {}
        }
        Action::None
    }
    pub(super) fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back => self.back(),
            Event::Hold(333..=617, 364..=443) if self.stage == Save => send("save_confirm"),
            Event::Data(k, v) if k == "wifi" => self.update(v),
            Event::Data(k, v) if k == "focus" => {
                self.covered = v != "1";
                if self.covered {
                    let _ = hid_keys::poll(false);
                }
                Action::None
            }
            #[cfg(not(test))]
            Event::Tick(_) if self.stage == Edit && !self.covered => {
                hid_keys::poll(true).map_or(Action::None, |key| self.input(key))
            }
            Event::Tap(x, y) => self.tap(*x, *y),
            Event::Swipe(x, y, dx, dy)
                if self.stage == Edit
                    && hit(*x, *y, 12, 61, 498, 62)
                    && dx.unsigned_abs() > 32
                    && dx.unsigned_abs() > dy.unsigned_abs() =>
            {
                self.scroll(*dx < 0)
            }
            Event::Swipe(_, _, x, y) if self.stage == List => {
                let d = if x.unsigned_abs() > y.unsigned_abs() {
                    *x
                } else {
                    *y
                };
                if d.unsigned_abs() > 60 {
                    self.turn(d < 0)
                } else {
                    Action::None
                }
            }
            _ => Action::None,
        }
    }
    fn draw_list(&self, c: &mut Canvas) {
        c.header("附近的 Wi-Fi", "重新扫描");
        let safe = self.can_select();
        let notice = match self.status.as_str() {
            "ok" => "选择网络后，可临时连接或保存到设备",
            "online" => "可选择其他网络或重新连接，确认前保留当前连接",
            _ => message(&self.status),
        };
        c.center(320, 101, notice, 17, if safe { DIM } else { AMBER }, 590);
        if self.aps.is_empty() {
            c.center(320, 239, "没有发现可显示的网络", 20, TEXT, 558);
        }
        for (i, item) in self
            .aps
            .iter()
            .skip(self.page * PAGE)
            .take(PAGE)
            .enumerate()
        {
            let y = 123 + 66 * i as i32;
            c.card(18, y, 604, 60);
            let ink = if safe && item.supported() { MINT } else { DIM };
            c.text(
                37,
                y + 30,
                &item.name,
                19,
                if safe && item.supported() { TEXT } else { DIM },
                if item.current { 286 } else { 374 },
            );
            if item.current {
                c.rect(333, y + 14, 78, 32, 16, MINT);
                c.center(372, y + 30, "已连接", 16, BG, 70);
            }
            c.center(454, y + 30, item.security(), 16, ink, 76);
            c.center(553, y + 30, &format!("{} dBm", item.rssi), 16, DIM, 115);
        }
        c.button(18, 391, 160, 62, "上一页", self.page > 0);
        c.button(462, 391, 160, 62, "下一页", self.page + 1 < self.pages());
        c.button(
            192,
            391,
            256,
            62,
            &format!("返回网络   ·   {}/{}", self.page + 1, self.pages()),
            false,
        );
    }
    fn draw_entry(&self, c: &mut Canvas) {
        c.circle(37, 33, 22, crate::CARD);
        c.line(41, 25, 33, 33, 3, TEXT);
        c.line(33, 33, 41, 41, 3, TEXT);
        c.text(71, 33, "返回列表", 18, MINT, 81);
        c.rect(165, 20, 2, 26, 1, "#416674");
        c.text(183, 33, "密码", 17, DIM, 40);
        c.text(
            234,
            33,
            self.selected().map_or("", |ap| &ap.name),
            19,
            TEXT,
            264,
        );
        let progress = if (1..8).contains(&self.count) {
            format!("还差 {} 位", 8 - self.count)
        } else {
            format!("{} / 63", self.count)
        };
        c.center(
            566,
            33,
            &progress,
            17,
            if self.count >= 8 { MINT } else { DIM },
            110,
        );
        c.rect(12, 62, 493, 58, 16, "#507B87");
        c.rect(14, 64, 489, 54, 14, crate::CARD);
        let cells = self.count.min(CELLS) as i32;
        let width = cells * CELL;
        if self.count == 0 {
            c.text(
                FIELD_X + 5,
                FIELD_Y,
                "输入 8–63 位密码，点按可移动光标",
                17,
                DIM,
                400,
            );
        } else if self.visible {
            // The adapter draws only live, manually typed characters. No secret
            // enters SDK label caches, application commands or the network list.
            c.media(
                FIELD_X,
                FIELD_Y - 16,
                width,
                32,
                &format!("@wifi-edit/{}", self.start),
                false,
            );
        } else {
            for i in 0..cells {
                c.circle(FIELD_X + i * CELL + CELL / 2, FIELD_Y, 4, TEXT);
            }
        }
        if self.start > 0 {
            super::icons::chevron(c, 32, FIELD_Y, -1, MINT);
        }
        if self.start + CELLS < self.count {
            super::icons::chevron(c, 487, FIELD_Y, 1, MINT);
        }
        if (self.start..=self.start + cells as usize).contains(&self.cursor) {
            let x = FIELD_X + (self.cursor - self.start) as i32 * CELL;
            c.rect(x - 1, FIELD_Y - 15, 2, 30, 1, MINT);
            c.rect(x - 3, FIELD_Y + 14, 6, 3, 1, MINT);
        }
        let (bg, fg, label) = if self.visible {
            ("#2A5263", TEXT, "隐藏")
        } else {
            (MINT, BG, "显示")
        };
        c.rect(512, 62, 116, 58, 16, bg);
        // Eye and its slash are vector strokes, independent of the CJK font.
        for sign in [-1, 1] {
            let y = FIELD_Y + sign * 8;
            c.line(526, FIELD_Y, 534, y, 2, fg);
            c.line(534, y, 545, y, 2, fg);
            c.line(545, y, 553, FIELD_Y, 2, fg);
        }
        c.circle(540, FIELD_Y, 4, fg);
        if self.visible {
            c.line(529, FIELD_Y - 11, 550, FIELD_Y + 11, 5, bg);
            c.line(529, FIELD_Y - 11, 550, FIELD_Y + 11, 2, fg);
        }
        c.center(588, FIELD_Y, label, 19, fg, 52);
    }
    fn draw_keyboard(&self, c: &mut Canvas) {
        self.draw_entry(c);
        for row in 0..4 {
            let keys = self.keys(row);
            for (col, key) in keys.bytes().enumerate() {
                let (x, y, w, h) = key_rect(row, col, keys.len());
                c.rect(
                    x + 2,
                    y + 2,
                    w - 4,
                    h - 4,
                    14,
                    if row == 0 { "#2D5769" } else { crate::CARD },
                );
                c.center(
                    x + w / 2,
                    y + h / 2,
                    &char::from(self.key(key)).to_string(),
                    25,
                    TEXT,
                    w - 10,
                );
            }
        }
        let labels = [
            if self.caps { "小写" } else { "大写" },
            if self.symbols { "字母" } else { "符号" },
            "",
            "空格",
            "",
            "退格",
            "下一步",
        ];
        for (i, (x, w)) in BOTTOM.iter().copied().enumerate() {
            let selected = match i {
                0 => self.caps,
                1 => self.symbols,
                6 => self.count >= 8,
                _ => false,
            };
            let disabled = match i {
                2 | 5 => self.cursor == 0,
                4 => self.cursor == self.count,
                6 => self.count < 8,
                _ => false,
            };
            c.rect(x, 394, w, 64, 16, if selected { MINT } else { "#2A5263" });
            let fg = if selected {
                BG
            } else if disabled {
                "#92AFBB"
            } else {
                TEXT
            };
            if i == 2 || i == 4 {
                super::icons::chevron(c, x + w / 2, 426, if i == 2 { -1 } else { 1 }, fg);
            } else {
                c.center(x + w / 2, 426, labels[i], 19, fg, w - 8);
            }
        }
    }
    pub(super) fn draw(&self, c: &mut Canvas) {
        match self.stage {
            List => self.draw_list(c),
            Edit => self.draw_keyboard(c),
            QrPrompt => {
                c.header("扫码配网", "");
                c.card(22, 97, 596, 246);
                c.center(320, 159, "允许打开摄像头扫描 Wi-Fi 码？", 21, TEXT, 560);
                c.center(320, 219, "只在本机识别，画面不会保存或上传", 17, DIM, 560);
                c.center(
                    320,
                    268,
                    "扫码限时 30 秒，确认前不会切换网络",
                    17,
                    AMBER,
                    560,
                );
                c.button(22, 364, 285, 80, "取消", false);
                c.button(333, 364, 285, 80, "打开镜头", true);
            }
            Qr => {
                c.header("扫描 Wi-Fi 码", "");
                c.media(160, 95, 320, 240, "@wifi", false);
                c.button(22, 364, 596, 80, "关闭镜头并返回", false);
            }
            Save => {
                c.header("保存至设备", "");
                c.card(22, 97, 596, 246);
                c.center(
                    320,
                    136,
                    self.selected().map_or("", |ap| &ap.name),
                    19,
                    MINT,
                    548,
                );
                c.center(
                    320,
                    186,
                    "固件以明文保存密码，能访问启动分区的人可读取",
                    17,
                    AMBER,
                    560,
                );
                c.center(
                    320,
                    235,
                    "验证连接后会替换已保存的 Wi-Fi，请勿断电",
                    17,
                    TEXT,
                    560,
                );
                c.center(320, 285, "有远程连接时不写入，仍可临时接入", 16, DIM, 560);
                c.button(22, 364, 285, 80, "返回确认", false);
                c.button(333, 364, 285, 80, "长按连接并保存", true);
            }
            Scan => {
                c.header("扫描 Wi-Fi", "");
                c.card(22, 106, 596, 290);
                c.center(320, 231, "正在查找附近网络", 24, TEXT, 558);
                c.center(320, 286, "只读扫描，不会自动连接", 17, DIM, 558);
            }
            Confirm => {
                let Some(ap) = self.selected() else { return };
                c.header(
                    if ap.current {
                        "重新连接 Wi-Fi"
                    } else {
                        "确认连接 Wi-Fi"
                    },
                    "",
                );
                c.card(22, 97, 596, 246);
                c.center(320, 144, &ap.name, 20, MINT, 552);
                c.center(
                    320,
                    193,
                    if ap.kind == "open" {
                        "开放网络未加密，请谨慎使用"
                    } else {
                        "WPA2 个人网络"
                    },
                    18,
                    AMBER,
                    562,
                );
                let note = if ap.current {
                    "确认后会重新连接，期间可能短暂断网"
                } else if self.status == "reconnect" {
                    "确认后将尝试连接所选 Wi-Fi，无需先打开原热点"
                } else {
                    "若已联网，确认后将切换到此网络，期间可能短暂断网"
                };
                c.center(320, 249, note, 17, TEXT, 558);
                c.center(320, 292, "临时连接不会覆盖已保存的 Wi-Fi", 17, DIM, 558);
                let back = if self.from_qr {
                    "取消"
                } else if ap.kind == "psk" {
                    "修改密码"
                } else {
                    "返回列表"
                };
                c.button(18, 364, 194, 80, back, false);
                c.button(223, 364, 194, 80, "确认临时连接", true);
                c.button(428, 364, 194, 80, "保存选项", false);
            }
            Connecting => {
                c.header("连接 Wi-Fi", "");
                c.card(22, 97, 596, 246);
                if let Some(ap) = self.selected() {
                    c.center(320, 147, &ap.name, 19, MINT, 548);
                }
                c.center(320, 208, "正在连接并获取 IP 地址", 23, TEXT, 558);
                c.center(
                    320,
                    272,
                    "最多等待 25 秒，失败或取消时将尝试恢复原配置",
                    17,
                    DIM,
                    558,
                );
                c.button(22, 363, 596, 80, "取消连接", false);
            }
            Result => {
                c.header("网络连接", "");
                c.card(22, 97, 596, 246);
                c.center(
                    320,
                    175,
                    message(&self.status),
                    19,
                    if self.status == "ok" || self.status == "saved" {
                        MINT
                    } else {
                        AMBER
                    },
                    563,
                );
                c.center(320, 249, result_note(&self.status), 17, DIM, 552);
                c.button(22, 364, 285, 80, "返回网络", true);
                c.button(333, 364, 285, 80, "重新扫描", false);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn explicit_confirmation_and_display() {
        let mut w = Wireless::new();
        let mut c = Canvas::new();
        w.update("list ok\n0 psk -58 Foo Bar\n1 other -74 unknown");
        w.draw(&mut c);
        assert_eq!(w.tap(82, 214), Action::None);
        assert_eq!(w.tap(82, 148), send("select 0"));
        w.update("edit");
        assert_eq!(w.tap(43, 168), send("key 49"));
        assert_eq!(w.tap(511, 413), Action::None);
        w.update("length 8");
        assert_eq!(w.tap(511, 413), send("continue"));
        w.draw(&mut c);
        w.update("confirm");
        w.draw(&mut c);
        assert_eq!(w.tap(320, 405), send("confirm"));
        assert_eq!(w.tap(460, 405), send("save"));
        w.update("save");
        assert_eq!(w.tap(460, 405), Action::None);
        assert_eq!(w.event(&Event::Hold(460, 405)), send("save_confirm"));
        assert_eq!(w.event(&Event::Back), send("back"));
        assert_eq!(w.tap(110, 400), send("back"));
        assert_eq!(w.update("confirm"), Action::Redraw);
        assert_eq!(w.tap(110, 400), send("back"));
        assert_eq!(w.update("resume 8"), Action::Redraw);
        assert_eq!(w.tap(511, 413), send("continue"));
    }
    #[test]
    fn online_reconnect_or_switch_and_cancel() {
        let mut w = Wireless::new();
        let mut c = Canvas::new();
        w.update("list online\n5 current-psk -41 My Home\n8 open -62 Cafe\n9 other -54 Office");
        w.draw(&mut c);
        assert!(w.aps[0].current);
        assert_eq!(w.aps[0].name, "My Home");
        assert_eq!(w.aps[0].security(), "WPA2");
        assert_eq!(w.tap(89, 280), Action::None);
        assert_eq!(w.tap(89, 142), send("select 5"));
        assert_eq!(w.update("edit"), Action::Redraw);
        assert_eq!(w.tap(500, 421), Action::None);
        w.update("length 8");
        assert_eq!(w.tap(500, 421), send("continue"));
        assert_eq!(w.update("confirm"), Action::Redraw);
        w.draw(&mut c);
        assert_eq!(w.tap(110, 400), send("back"));
        w.update("resume 8");
        assert_eq!(w.tap(41, 47), send("back"));
        w.update("list online\n1 current-other -40 Office\n2 open -62 Cafe");
        assert_eq!(w.tap(89, 142), Action::None);
        assert_eq!(w.tap(89, 217), send("select 2"));
        w.update("confirm");
        assert_eq!(w.tap(310, 400), send("confirm"));
        w.update("connecting");
        w.draw(&mut c);
        assert_eq!(w.tap(310, 400), send("exit"));
        w.update("list online\n3 current-open -55 Cafe");
        assert_eq!(w.tap(385, 142), send("select 3"));
        assert_eq!(w.tap(522, 49), send("scan"));
    }
    #[test]
    fn recovery_status_and_access_guards() {
        let mut w = Wireless::new();
        for status in ["ap", "multiple", "busy", "ssh", "unknown", "unrecognized"] {
            w.update(&format!("list {status}\n0 open -50 Demo"));
            assert_eq!(w.tap(189, 141), Action::None);
            assert_eq!(w.tap(510, 48), send("scan"));
        }
        for status in [
            "restoring",
            "restoring_auth",
            "restoring_dhcp",
            "restoring_timeout",
            "recover",
            "dhcp",
            "changed",
            "auth",
            "unsupported",
            "multiple",
            "ap",
        ] {
            w.update(&format!("result {status}"));
            assert_ne!(message(&w.status), message("unrecognized"));
            assert_eq!(
                result_note(&w.status).contains("已恢复原自动连接配置"),
                status.starts_with("restoring")
            );
            assert_eq!(w.tap(432, 402), send("scan"));
            assert_eq!(w.event(&Event::Back), send("exit"));
        }
    }
    #[test]
    fn reconnect_refresh_keeps_page_and_returns_to_the_manual_editor() {
        let mut w = Wireless::new();
        let mut c = Canvas::new();
        let rows = "0 psk -38 A\n1 open -43 B\n2 psk -45 C\n3 open -46 D\n4 psk -54 Laptop";
        w.update(&format!("list busy\n{rows}"));
        assert_eq!(w.tap(543, 423), Action::Redraw);
        assert_eq!(w.tap(130, 150), Action::None);
        w.update(&format!(
            "list online\n{}",
            rows.replace("4 psk", "4 current-psk")
        ));
        assert_eq!(w.page, 1);
        assert!(w.aps[4].current);
        let offline = format!("list reconnect\n{rows}");
        w.update(&offline);
        w.draw(&mut c);
        assert!(!w.aps.iter().any(|ap| ap.current));
        assert_eq!(w.page, 1);
        assert_eq!(w.tap(130, 150), send("select 4"));
        w.update("edit");
        w.update("length 29");
        w.tap(575, 106);
        assert_eq!(w.tap(511, 413), send("continue"));
        w.update("confirm");
        w.draw(&mut c);
        assert_eq!(w.event(&Event::Back), send("back"));
        assert_eq!(w.update("resume 29"), Action::Redraw);
        assert!(w.stage == Edit && !w.visible);
        assert_eq!((w.count, w.start), (29, 3));
        assert_eq!(w.tap(390, 420), send("delete"));
        assert_eq!(w.tap(125, 46), send("back"));
        w.update(&offline);
        assert_eq!((w.page, w.count), (1, 0));
        assert_eq!(w.event(&Event::Back), send("exit"));
        w.update("scan");
        w.update(&offline);
        assert_eq!(w.page, 0);
    }
    #[test]
    fn qr_cannot_return_to_manual_editor() {
        let mut w = Wireless::qr_prompt();
        w.update("found psk Laptop");
        assert_eq!(w.tap(110, 400), send("exit"));
        w.update("save");
        assert_eq!(w.tap(35, 47), send("back"));
        w.update("confirm");
        assert_eq!(w.update("resume 8"), Action::None);
        assert!(w.stage == Confirm);
        assert_eq!(w.event(&Event::Back), send("exit"));
    }
    #[test]
    fn always_visible_until_explicitly_hidden() {
        let mut w = Wireless::new();
        w.update("list online\n0 current-psk -44 Demo");
        w.update("edit");
        w.update("length 1");
        assert!(w.visible);
        for t in [1100, 15_000, 90_000] {
            assert_eq!(w.event(&Event::Tick(t)), Action::None);
            assert!(w.visible);
        }
        assert_eq!(w.tap(72, 424), Action::Redraw);
        assert_eq!(w.tap(181, 424), Action::Redraw);
        assert!(w.visible && w.caps && w.symbols);
        assert_eq!(w.tap(530, 113), Action::Redraw);
        w.update("length 2");
        assert!(!w.visible);
        assert_eq!(w.tap(591, 112), Action::Redraw);
        assert!(w.visible);
        w.tap(584, 113);
        w.update("edit");
        assert!(w.visible && !w.caps && !w.symbols);
        assert_eq!(w.count, 0);
    }
    #[test]
    fn inspect_long_input_then_follow_the_end() {
        let mut w = Wireless::new();
        w.update("list ok\n0 psk -48 Demo");
        w.update("edit");
        w.update("length 63");
        assert_eq!(w.start, 37);
        assert_eq!(w.tap(43, 168), Action::None);
        assert_eq!(w.tap(285, 420), Action::None);
        assert_eq!(w.event(&Event::Swipe(250, 109, 100, 2)), Action::Redraw);
        assert_eq!(w.start, 13);
        assert_eq!(w.tap(35, 112), Action::Redraw);
        assert_eq!(w.start, 0);
        assert_eq!(w.tap(487, 112), Action::Redraw);
        assert_eq!(w.start, 24);
        assert_eq!(w.event(&Event::Swipe(180, 112, -86, -2)), Action::Redraw);
        assert_eq!(w.start, 37);
        assert_eq!(w.event(&Event::Swipe(200, 175, 120, 2)), Action::None);
        w.tap(34, 109);
        assert_eq!(w.tap(396, 410), send("delete"));
        w.update("length 62");
        assert_eq!(w.start, 36);
        w.update("length 26");
        assert_eq!(w.start, 0);
        assert_eq!(w.tap(486, 113), Action::None);
    }
    #[test]
    fn cursor_edit_hid_and_protected_projection() {
        let mut w = Wireless::new();
        w.update("list ok\n0 psk -58 Demo");
        assert_eq!(w.input(Key::Char('c')), Action::None);
        w.update("edit");
        w.update("length 8");
        assert_eq!(w.cursor, 8);
        assert_eq!(w.tap(FIELD_X + 3 * CELL, FIELD_Y), Action::Redraw);
        assert_eq!(w.input(Key::Char('W')), send("insert 8 3 87"));
        w.update("edited 9 4");
        assert_eq!((w.cursor, w.count), (4, 9));
        assert_eq!(w.input(Key::Backspace), send("erase 9 3"));
        w.update("edited 8 3");
        assert_eq!(w.tap(350, 426), Action::Redraw);
        assert_eq!(w.input(Key::Delete), send("erase 8 4"));
        w.update("edited 7 4");
        assert_eq!(w.input(Key::Submit), Action::None);
        w.input(Key::Home);
        assert_eq!(w.input(Key::Backspace), Action::None);
        assert_eq!(w.tap(45, 161), send("insert 7 0 49"));
        w.update("edited 8 1");
        w.input(Key::End);
        assert_eq!(w.input(Key::Char('中')), Action::None);
        assert_eq!(w.input(Key::Char(' ')), send("key 32"));
        w.update("length 9");
        w.event(&Event::Data("focus".into(), "0".into()));
        assert_eq!(w.input(Key::Char('a')), Action::None);
        w.event(&Event::Data("focus".into(), "1".into()));
        let mut c = Canvas::new();
        c.watch(true);
        w.draw(&mut c);
        assert!(c.snapshot().is_empty());
        assert_eq!(w.input(Key::Submit), send("continue"));
        w.update("confirm");
        assert_eq!(w.input(Key::Submit), Action::None);
    }
    #[test]
    fn touch_key_centres_route_all_ascii_and_stay_on_screen() {
        let mut w = Wireless::new();
        w.update("list ok\n0 psk -58 Demo");
        w.update("edit");
        for symbols in [false, true] {
            for caps in [false, true] {
                w.symbols = symbols;
                w.caps = caps;
                for row in 0..4 {
                    let keys = w.keys(row);
                    for (col, key) in keys.bytes().enumerate() {
                        let (x, y, width, height) = key_rect(row, col, keys.len());
                        assert!(x >= 10 && x + width <= 630 && y >= 122 && y + height <= 392);
                        assert_eq!(
                            w.tap(x + width / 2, y + height / 2),
                            send(&format!("key {}", w.key(key)))
                        );
                    }
                }
            }
        }
    }
    #[test]
    fn complete_ascii_keyboard() {
        let mut keys = vec![32u8];
        for row in LOWER.iter().chain(SYMBOLS.iter()) {
            keys.extend(row.bytes());
            keys.extend(row.to_ascii_uppercase().bytes());
        }
        keys.sort_unstable();
        keys.dedup();
        assert_eq!(keys, (32..=126u8).collect::<Vec<_>>());
    }
}
