use pinea_sdk::*;
use std::cell::{RefCell, Cell};
const INK: &str = "#0B1B2B";
const PAPER: &str = "#162E42";
const SUB: &str = "#AEC3D6";

#[derive(Default)]
struct Sheet {
    started: bool,
    kind: String,
    title: String,
    subtitle: String,
    rows: Vec<(String, String)>,
    page: usize,
    stamp: u64,
    edit: RefCell<ime::Ime>,
    hint: &'static str,
    visible: Cell<bool>,
    submitted: bool,
}
fn request(op: &str, arg: String) -> Action {
    Action::Request(op.into(), arg)
}
impl Sheet {
    fn new() -> Self {
        Self {
            kind: "wait".into(),
            title: "正在读取".into(),
            ..Self::default()
        }
    }
    fn ingest(&mut self, s: &str) -> Action {
        let mut lines = s.lines();
        let mut head = lines.next().unwrap_or("").split('\t');
        self.kind = head.next().unwrap_or("page").into();
        self.title = head.next().unwrap_or("").into();
        self.subtitle = head.next().unwrap_or("").into();
        self.rows = lines
            .take(300)
            .map(|l| {
                let (a, b) = l.split_once('\t').unwrap_or((l, ""));
                (a.to_string(), b.to_string())
            })
            .collect();
        self.page = 0;
        self.edit.get_mut().clear();
        self.hint = "";
        self.visible.set(false);
        self.submitted = false;
        hid_keys::poll(false);
        Action::Redraw
    }
    fn flip(&mut self, d: isize) -> Action {
        let page = self
            .page
            .saturating_add_signed(d)
            .min(self.rows.len().saturating_sub(1) / 3);
        if self.page == page {
            return Action::None;
        }
        self.page = page;
        Action::Redraw
    }
    fn back(&mut self) -> Action {
        if self.kind == "keyboard" {
            self.submitted = true;
            hid_keys::poll(false);
        }
        if self.kind == "root" {
            Action::Home
        } else {
            request("back", String::new())
        }
    }
    fn edited(&mut self, event: ime::Event) -> Action {
        if self.submitted {
            return Action::None;
        }
        self.hint = "";
        match event {
            ime::Event::Ignored => return Action::None,
            ime::Event::Submit => {
                let text = self.edit.get_mut().text.trim();
                if !text.is_empty() {
                    // The host owns the preview and explicit hold-to-send step.
                    self.submitted = true;
                    hid_keys::poll(false);
                    return request("input", text.into());
                }
                self.hint = "请输入内容"
            }
            ime::Event::Cancel => return self.back(),
            ime::Event::Limit => self.hint = "已达输入上限",
            ime::Event::Pending => self.hint = "请先选择候选字词",
            ime::Event::Changed => (),
        }
        Action::Redraw
    }
    fn tap(&mut self, x: i32, y: i32, hold: bool) -> Action {
        if x <= 84 && y < 81 {
            return self.back();
        }
        if self.kind == "wait" {
            return Action::None;
        }
        if self.kind == "keyboard" {
            if self.submitted {
                return Action::None;
            }
            let event = self.edit.get_mut().tap(x, y);
            return self.edited(event);
        }
        if self.kind == "live" {
            if y >= 378 && y < 455 && x > 20 && x < 620 {
                let i = if x < 309 { 0 } else { 1 };
                if i < self.rows.len() {
                    return request("select", i.to_string());
                }
            }
            return Action::None;
        }
        if self.kind == "confirm" {
            if (345..452).contains(&y) {
                if (20..280).contains(&x) {
                    return self.back();
                }
                if hold && (294..620).contains(&x) {
                    return request("commit", String::new());
                }
            }
            return Action::None;
        }
        if y >= 404 && self.rows.len() > 3 {
            if x < 225 {
                return self.flip(-1);
            }
            if x > 415 {
                return self.flip(1);
            }
        }
        if y >= 162 && y < 396 && (20..620).contains(&x) {
            let i = self.page * 3 + ((y - 162) / 78) as usize;
            if i < self.rows.len() {
                return request("select", i.to_string());
            }
        }
        if y < 80 && x > 465 {
            return request("refresh", String::new());
        }
        Action::None
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(_) if !self.started => {
                self.started = true;
                request("init", String::new())
            }
            Event::Tick(_) if self.kind == "keyboard" && !self.submitted && self.visible.get() => {
                let Some(k) = hid_keys::poll(true) else {
                    return Action::None;
                };
                let event = self.edit.get_mut().key(k);
                self.edited(event)
            }
            Event::Tick(t) if self.kind == "wait" && *t >= self.stamp + 90 => {
                self.stamp = *t;
                Action::Redraw
            }
            Event::Back => self.back(),
            Event::Tap(x, y) => self.tap(*x, *y, false),
            Event::Hold(x, y) => self.tap(*x, *y, true),
            Event::Data(k, v) if k == "sheet" => self.ingest(v),
            Event::Data(k, _) if k == "frame" && self.kind == "live" => Action::Redraw,
            Event::Swipe(_, y, dx, dy) if self.kind == "keyboard" => {
                if !self.submitted && (80..140).contains(y) && dx.abs() > dy.abs() {
                    self.edit.get_mut().move_by(-dx / 18);
                    Action::Redraw
                } else {
                    Action::None
                }
            }
            Event::Swipe(_, _, dx, dy) if dx.abs() > 60 && dx.abs() > dy.abs() => {
                self.flip(if *dx < 0 { 1 } else { -1 })
            }
            _ => Action::None,
        }
    }
    fn draw(&self, c: &mut Canvas) {
        c.rect(0, 0, 640, 480, 0, INK);
        c.rect(0, 0, 640, 155, 0, PAPER);
        c.circle(47, 42, 25, "#25445B");
        for y in [-1, 1] {
            c.line(42, 42, 52, 42 + y * 10, 3, TEXT)
        }
        c.node("header", 46, 42, TITLE, false);
        if self.kind == "keyboard" {
            let label = if self.hint.is_empty() {
                &self.title
            } else {
                self.hint
            };
            c.text(94, 41, label, 22, TEXT, 520);
        } else {
            c.text(94, 44, TITLE, 25, TEXT, 360);
        }
        if matches!(self.kind.as_str(), "page" | "root") {
            c.rect(490, 18, 126, 46, 23, "#224157");
            c.center(553, 41, "刷新", 18, ACCENT, 105);
        }
        if self.kind == "keyboard" {
            let pico = ID == "picoclaw";
            self.edit.borrow_mut().draw(
                c,
                &ime::Options {
                    max_chars: if pico { 46 } else { 156 },
                    max_bytes: if pico { 4 * 46 } else { 156 },
                    prompt: if pico {
                        "输入消息，最多 46 字"
                    } else {
                        "输入文字"
                    }
                    .into(),
                    submit: "下一步".into(),
                    ..Default::default()
                },
            );
            self.visible.set(true);
            return;
        }
        if self.kind == "live" {
            c.media(0, 78, 400, 288, "@view", false);
            c.text(416, 137, &self.title, 20, ACCENT, 210);
            c.text(416, 185, &self.subtitle, 16, TEXT, 204);
            for (i, (l, _)) in self.rows.iter().take(2).enumerate() {
                c.button(20 + 300 * i as i32, 382, 292, 67, l, i == 1)
            }
            return;
        }
        c.text(26, 96, &self.title, 23, ACCENT, 590);
        c.text(26, 132, &self.subtitle, 16, SUB, 588);
        if self.kind == "wait" {
            for i in 0..8 {
                let d = (i as f32) * std::f32::consts::FRAC_PI_4;
                let tick = (((self.stamp / 90) as i32 - i).rem_euclid(8)) as i32;
                c.circle(
                    320 + (d.cos() * 42.) as i32,
                    283 + (d.sin() * 42.) as i32,
                    11 - tick,
                    if tick < 4 { ACCENT } else { CARD },
                );
            }
            c.center(320, 387, "正在处理", 18, SUB, 564);
            return;
        }
        if self.kind == "confirm" {
            c.rect(20, 175, 600, 149, 22, PAPER);
            for (i, (a, _)) in self.rows.iter().take(3).enumerate() {
                c.text(40, 204 + i as i32 * 44, a, 18, TEXT, 551)
            }
            c.button(20, 356, 252, 82, "取消", false);
            c.rect(291, 356, 327, 82, 25, AMBER);
            c.center(454, 397, "长按确认", 21, INK, 280);
            return;
        }
        for (i, (a, b)) in self.rows.iter().skip(self.page * 3).take(3).enumerate() {
            let y = 163 + i as i32 * 78;
            c.rect(20, y, 600, 72, 18, PAPER);
            c.circle(54, y + 36, 19, "#27465C");
            let idx = i + self.page * 3;
            match idx % 3 {
                0 => {
                    for j in 0..4 {
                        c.rect(44 + (j % 2) * 12, y + 26 + j / 2 * 12, 8, 8, 2, ACCENT);
                    }
                }
                1 => {
                    c.circle(54, y + 36, 10, ACCENT);
                    c.circle(54, y + 36, 6, "#27465C");
                    c.circle(54, y + 36, 2, ACCENT);
                }
                _ => {
                    for j in 0..3 {
                        c.rect(44 + j * 8, y + 34 - j * 5, 5, 10 + j * 5, 2, ACCENT);
                    }
                }
            }
            if self.kind == "root" {
                c.node("menu", 320, y + 36, a, false)
            }
            c.text(91, y + if b.is_empty() { 36 } else { 24 }, a, 20, TEXT, 483);
            if !b.is_empty() {
                let caption =
                    if ID == "picoclaw" && a == "发消息" && b == "输入英文或数字，发送前可预览"
                    {
                        "中英文输入，发送前可预览"
                    } else {
                        b
                    };
                c.text(91, y + 51, caption, 15, SUB, 481)
            }
            c.line(585, y + 29, 592, y + 36, 2, SUB);
            c.line(592, y + 36, 585, y + 43, 2, SUB);
        }
        if self.rows.len() > 3 {
            c.button(20, 403, 172, 53, "上一页", false);
            let position = format!("{} / {}", self.page + 1, self.rows.len().div_ceil(3));
            c.node("index", 320, 430, &position, false);
            c.center(320, 430, &position, 18, TEXT, 140);
            c.button(448, 403, 172, 53, "下一页", false);
        } else {
            c.center(
                320,
                430,
                if self.kind == "root" {
                    TAGLINE
                } else {
                    "向内轻扫屏幕边缘返回"
                },
                16,
                SUB,
                586,
            );
        }
    }
}
application!(Sheet, ID, Sheet::new());
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn holds_are_deliberate() {
        let mut s = Sheet::new();
        s.ingest("confirm\tcommit\tx");
        assert_eq!(s.tap(420, 387, false), Action::None);
        assert_eq!(s.tap(420, 387, true), request("commit", String::new()));
        assert_eq!(s.tap(165, 383, false), request("back", String::new()));
    }
    #[test]
    fn root_paging_and_keys() {
        let mut s = Sheet::new();
        s.ingest("root\ttitle\tx\na\nb\nc\nd");
        s.tap(560, 420, false);
        assert_eq!(s.tap(285, 191, false), request("select", "3".into()));
        s.ingest("keyboard\ttitle\tx");
        let mut c = Canvas::new();
        s.draw(&mut c);
        for (x, y) in [(398, 361), (398, 294), (282, 431), (145, 431), (35, 226)] {
            assert_eq!(s.tap(x, y, false), Action::Redraw);
            s.draw(&mut c);
        }
        assert_eq!(s.tap(520, 430, false), request("input", "我q".into()));
        assert_eq!(s.tap(520, 430, false), Action::None);
        s.ingest("keyboard\ttitle\tx");
        s.draw(&mut c);
        assert!(s.edit.get_mut().text.is_empty());
        assert_eq!(s.tap(520, 430, false), Action::Redraw);
        assert_eq!(s.event(&Event::Back), request("back", String::new()));
    }
}
