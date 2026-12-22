//! 640×480 logical pixels, matching the desktop's protected edge contacts.
use crate::{
    Canvas, BG, CARD, TEXT, MINT,
    ui::{Ui, Page, Key, Box4},
};
const MUTE: &str = "#526B78";
const TEAL: &str = "#096E65";
const TINT: &str = "#D4F3EA";
const LINE: &str = "#DBE7E9";
const DEEP: &str = "#113C44";
const WARM: &str = "#FEECDB";
const GOLD: &str = "#9B4B15";

fn button(
    c: &mut Canvas,
    keys: &mut Vec<(Box4, Key)>,
    b: Box4,
    key: Key,
    label: &str,
    fill: &str,
    fg: &str,
    size: i32,
) {
    let (x, y, w, h) = b;
    c.rect(x, y, w, h, (h / 2).min(16), fill);
    c.center(x + w / 2, y + h / 2, label, size, fg, w - 8);
    keys.push((b, key));
}
mod features;
mod icons;
mod editor;
mod media;
mod pets;
mod chat;
pub(crate) use pets::{demo_pet, demo_pet_settings};
fn lines(s: &str, width: usize) -> Vec<String> {
    let mut out = Vec::new();
    let mut row = String::new();
    let mut count = 0;
    let word = |ch: char| ch.is_ascii_alphanumeric() || matches!(ch, '.' | '_' | '-' | '/');
    let units = |ch| {
        if " il.,:;!|".contains(ch) {
            2
        } else if char::is_ascii(&ch) && !"WMwm@#%".contains(ch) {
            3
        } else {
            4
        }
    };
    let mut in_word = false;
    for (start, ch) in s.char_indices() {
        // Half-width alphanumerics are charged conservatively. A line
        // fragment is always bounded even for arbitrary model output.
        let n = units(ch);
        let keep = if !in_word && word(ch) {
            let len = s[start..]
                .chars()
                .take_while(|&v| word(v))
                .map(units)
                .sum::<usize>();
            if len <= width * 4 {
                len
            } else {
                n
            }
        } else {
            n
        };
        in_word = word(ch);
        if count + keep > width * 4 || ch == '\n' {
            out.push(std::mem::take(&mut row));
            count = 0;
            if ch == '\n' {
                continue;
            }
        }
        row.push(ch);
        count += n;
    }
    out.push(row);
    out
}
fn mono(s: &str, n: usize) -> String {
    let mut it = s.chars().map(|c| if c.is_control() { ' ' } else { c });
    let mut text = it.by_ref().take(n).collect::<String>();
    if it.next().is_some() {
        text.pop();
        text.push('…')
    }
    text
}
#[test]
fn filenames_stay_intact() {
    let result = lines("总和是 210。计算过程和运行结果都已保存在 sum.txt。", 23);
    assert!(result.iter().any(|line| line.contains("sum.txt")));
    assert_eq!(
        result.concat(),
        "总和是 210。计算过程和运行结果都已保存在 sum.txt。"
    );
}
fn mark(c: &mut Canvas, x: i32, y: i32) {
    c.circle(x, y, 20, TEAL);
    c.rect(x - 13, y - 8, 26, 18, 7, CARD);
    for a in [-5, 5] {
        c.rect(x + a - 2, y - 3, 4, 7, 2, DEEP)
    }
    c.line(x, y - 8, x, y - 12, 2, CARD);
    c.circle(x, y - 13, 2, CARD);
}
fn arrow(c: &mut Canvas, x: i32, y: i32) {
    c.line(x + 5, y - 9, x - 4, y, 3, TEXT);
    c.line(x - 4, y, x + 5, y + 9, 3, TEXT);
}
fn next(c: &mut Canvas, x: i32, y: i32) {
    c.line(x - 3, y - 6, x + 3, y, 2, MUTE);
    c.line(x + 3, y, x - 3, y + 6, 2, MUTE);
}
fn spinner(c: &mut Canvas, x: i32, y: i32, color: &str) {
    for (i, d) in [3, 6, 10, 5, 8, 3].iter().enumerate() {
        c.rect(x + i as i32 * 6, y - d, 3, 2 * d + 1, 2, color);
    }
}
impl Ui {
    fn button(&mut self, c: &mut Canvas, b: Box4, k: Key, t: &str, bg: &str, fg: &str, s: i32) {
        button(c, &mut self.keys, b, k, t, bg, fg, s)
    }
    fn header(&mut self, c: &mut Canvas) {
        c.rect(0, 0, 640, 72, 0, CARD);
        c.rect(0, 71, 640, 1, 0, LINE);
        if self.page == Page::Home || self.sheet() {
            for (j, w) in [24, 19, 24].into_iter().enumerate() {
                c.rect(25, 26 + j as i32 * 8, w, 3, 2, TEXT)
            }
            self.keys.push(((8, 6, 238, 60), Key::Open("ws.sessions")));
            c.text(62, 24, "MiniCPM Go", 23, TEXT, 180);
            let name = if self.data.name.is_empty() {
                "正在连接工作区"
            } else {
                self.data.name.as_str()
            };
            c.text(62, 51, &mono(name, 16), 16, MUTE, 179);
            self.pet_badge(c);
            let count = self
                .data
                .jobs
                .iter()
                .filter(|j| j.active() || j.waiting() || j.state == "review")
                .count();
            let tasks = if count > 0 {
                format!("任务 {count}")
            } else {
                "任务".to_owned()
            };
            self.button(
                c,
                (400, 12, 83, 48),
                Key::TaskList,
                &tasks,
                BG,
                TEXT,
                if count > 9 { 17 } else { 19 },
            );
            self.button(
                c,
                (491, 12, 83, 48),
                Key::Open("tools"),
                "工具",
                TINT,
                TEAL,
                19,
            );
            // Keep a small home key for devices on which long-press parks the app.
            c.line(588, 36, 601, 24, 3, MUTE);
            c.line(601, 24, 614, 36, 3, MUTE);
            c.line(592, 34, 592, 47, 3, MUTE);
            c.line(610, 34, 610, 47, 3, MUTE);
            c.line(592, 47, 610, 47, 3, MUTE);
            c.line(601, 41, 601, 47, 3, MUTE);
            self.keys.push(((575, 6, 55, 60), Key::Exit));
        } else {
            arrow(c, 37, 35);
            self.keys.push(((6, 5, 64, 60), Key::Back));
            let title = match self.page {
                Page::Feature if self.nav.review.is_some() => "确认操作",
                Page::Feature => &self.nav.view.title,
                Page::Input if self.nav.form.is_some() => &self.nav.form.as_ref().unwrap().input,
                Page::Input if self.ai => "AI 操作",
                Page::Tasks => "本会话任务",
                Page::Input if self.reply.is_some() => "回答追问",
                Page::Input => "文字输入",
                Page::Confirm => "确认发送并执行",
                Page::Message => "消息详情",
                Page::Detail => "任务详情",
                Page::Log => "执行日志",
                _ => "对话",
            };
            let ai = self.page == Page::Input && self.ai && self.nav.form.is_none();
            let feature = self.page == Page::Feature && self.nav.review.is_none();
            let jump = feature && self.can_jump_home()
                || self.page == Page::Log
                || self.page == Page::Detail && self.detail_from != Page::Home;
            let refresh = feature && !self.nav.view.refresh.is_empty();
            let width = if ai || self.page == Page::Tasks {
                270
            } else if jump && refresh {
                312
            } else if jump || refresh || self.page == Page::Input {
                403
            } else {
                531
            };
            if self.page == Page::Input && self.is_composer() {
                if let Some(item) = &self.media.draft {
                    icons::tool(c, 104, 36, item.icon());
                    c.text(137, 23, &mono(&item.label, 17), 19, TEXT, 350);
                    c.text(137, 49, item.caption(), 16, TEAL, 352);
                    self.button(
                        c,
                        (499, 12, 122, 48),
                        Key::Open("attach.remove"),
                        "移除附件",
                        BG,
                        TEXT,
                        18,
                    );
                } else {
                    c.text(76, 34, title, 23, TEXT, 235);
                    c.center(
                        392,
                        36,
                        if self.data.full {
                            "直接执行"
                        } else {
                            "发送前确认"
                        },
                        17,
                        TEAL,
                        171,
                    );
                    self.button(
                        c,
                        (490, 12, 134, 48),
                        Key::Open("attachments"),
                        "＋ 附件",
                        TINT,
                        TEAL,
                        18,
                    );
                }
                return;
            }
            c.text(76, 34, title, 23, TEXT, width);
            if ai {
                self.button(
                    c,
                    (373, 12, 137, 48),
                    Key::Open("ws.screen"),
                    "指定应用",
                    BG,
                    TEXT,
                    18,
                );
                self.button(
                    c,
                    (522, 12, 102, 48),
                    Key::Open("voice"),
                    "语音",
                    TINT,
                    TEAL,
                    18,
                );
            } else if self.page == Page::Input && self.nav.form.is_none() {
                let label = if self.composed || !self.data.full {
                    "发送前确认"
                } else {
                    "直接执行"
                };
                c.center(543, 36, label, 17, TEAL, 156);
            } else if self.page == Page::Tasks {
                self.button(
                    c,
                    (354, 12, 129, 48),
                    Key::Open("ws.background"),
                    "全部会话",
                    BG,
                    TEXT,
                    18,
                );
                self.button(
                    c,
                    (495, 12, 129, 48),
                    Key::Open("background-live"),
                    "后台语音",
                    TINT,
                    TEAL,
                    18,
                );
            } else {
                if refresh {
                    self.button(
                        c,
                        (if jump { 399 } else { 522 }, 12, 102, 48),
                        Key::Reload,
                        "刷新",
                        BG,
                        TEAL,
                        18,
                    )
                }
                if jump {
                    self.button(c, (512, 12, 112, 48), Key::Home, "回到对话", TINT, TEAL, 18)
                }
            }
        }
    }
    fn tools(&mut self, c: &mut Canvas) {
        use crate::features::{CATEGORIES, TOOLS};
        self.max = CATEGORIES.len() - 1;
        self.scroll = self.scroll.min(self.max);
        c.rect(18, 82, 604, 53, 20, "#DFEBEC");
        for (i, title) in CATEGORIES.iter().enumerate() {
            let x = 22 + i as i32 * 200;
            let active = self.scroll == i;
            if active {
                c.rect(x, 86, 196, 45, 16, TEAL)
            }
            c.center(
                x + 98,
                108,
                title,
                19,
                if active { CARD } else { MUTE },
                186,
            );
            self.keys.push(((x - 2, 82, 200, 53), Key::Tab(i)));
        }
        for (i, &(op, title)) in TOOLS[self.scroll].iter().enumerate() {
            let x = 18 + (i % 3) as i32 * 204;
            let y = 147 + (i / 3) as i32 * 108;
            c.rect(x, y, 196, 100, 18, CARD);
            icons::tool(c, x + 98, y + 31, op);
            c.center(x + 98, y + 76, title, 20, TEXT, 184);
            self.keys.push(((x, y, 196, 100), Key::Open(op)));
        }
    }
    fn tasks(&mut self, c: &mut Canvas) {
        self.max = (self.data.jobs.len().saturating_sub(1) / 4) * 4;
        self.jobs = self.jobs.min(self.max);
        if self.data.jobs.is_empty() {
            c.center(
                320,
                224,
                if self.busy {
                    "正在读取进度"
                } else {
                    "这里还没有任务"
                },
                23,
                MUTE,
                480,
            )
        }
        for (i, row) in self.data.jobs.iter().enumerate().skip(self.jobs).take(4) {
            let y = 83 + (i - self.jobs) as i32 * 79;
            c.rect(17, y, 606, 72, 16, CARD);
            let warn = matches!(row.state.as_str(), "failed" | "paused" | "review");
            c.rect(31, y + 15, 99, 42, 15, if warn { WARM } else { TINT });
            c.center(
                81,
                y + 36,
                row.label(),
                17,
                if warn { GOLD } else { TEAL },
                95,
            );
            c.text(147, y + 23, &mono(&row.text, 21), 19, TEXT, 418);
            let hint = if row.output.is_empty() {
                "点开查看详情".into()
            } else {
                mono(&row.output, 18)
            };
            c.text(
                147,
                y + 51,
                &format!("#{}  ·  {}", row.id, hint),
                16,
                MUTE,
                417,
            );
            next(c, 593, y + 36);
            self.keys.push(((17, y, 606, 72), Key::Detail(i)));
        }
        self.pager(c, self.jobs / 4, self.max / 4);
    }
    fn pager(&mut self, c: &mut Canvas, offset: usize, last: usize) {
        if last == 0 {
            return;
        }
        if offset > 0 {
            self.button(c, (18, 405, 181, 56), Key::Newer, "上一页", CARD, TEAL, 19)
        }
        c.center(
            320,
            433,
            &format!("{} / {}", offset + 1, last + 1),
            18,
            MUTE,
            174,
        );
        if offset < last {
            self.button(c, (441, 405, 181, 56), Key::Older, "下一页", CARD, TEAL, 19)
        }
    }
    fn detail(&mut self, c: &mut Canvas) {
        let mut job = None;
        let (label, text) = match self.page {
            Page::Log => (format!("任务 #{}", self.selected), self.log.clone()),
            Page::Confirm => (
                "请核对完整内容，发送后可能消耗积分".to_owned(),
                self.draft.text.clone(),
            ),
            Page::Message => ("当前会话".to_owned(), self.message.text.clone()),
            _ => {
                if let Some(item) = self.job().cloned() {
                    let content = if item.waiting() {
                        format!("{}\n\n{}", item.output, item.text)
                    } else {
                        format!(
                            "{}\n\n{}",
                            item.text,
                            if item.output.is_empty() {
                                "等待任务回执…"
                            } else {
                                &item.output
                            }
                        )
                    };
                    let data = (format!("任务 #{}   ·   {}", item.id, item.label()), content);
                    job = Some(item);
                    data
                } else {
                    (
                        format!("任务 #{}", self.selected),
                        "正在同步任务状态…".into(),
                    )
                }
            }
        };
        let rows = if self.page == Page::Confirm {
            // An approval may never hide a tail behind the edge of the card.
            text.split('\n')
                .flat_map(|line| {
                    let chars: Vec<_> = line.chars().collect();
                    if chars.is_empty() {
                        vec![String::new()]
                    } else {
                        chars
                            .chunks(24)
                            .map(|chunk| chunk.iter().collect::<String>())
                            .collect()
                    }
                })
                .collect::<Vec<_>>()
        } else {
            lines(&text, 27)
        };
        self.max = ((rows.len().saturating_sub(1)) / 8) * 8;
        self.scroll = self.scroll.min(self.max);
        c.rect(17, 85, 606, 305, 18, CARD);
        c.text(37, 115, &label, 19, TEAL, 516);
        if self.max > 0 {
            c.center(
                571,
                115,
                &format!("{}/{}", self.scroll / 8 + 1, self.max / 8 + 1),
                15,
                MUTE,
                79,
            )
        }
        c.rect(36, 141, 564, 1, 0, LINE);
        for (i, row) in rows.iter().skip(self.scroll).take(8).enumerate() {
            c.text(36, 164 + i as i32 * 29, row, 20, TEXT, 566)
        }
        if self.page == Page::Confirm {
            self.button(
                c,
                (418, 405, 204, 56),
                Key::Back,
                "返回修改",
                CARD,
                TEXT,
                19,
            );
            if self.scroll < self.max {
                self.button(
                    c,
                    (18, 405, 386, 56),
                    Key::Older,
                    "继续阅读",
                    MINT,
                    CARD,
                    20,
                )
            } else {
                self.button(
                    c,
                    (18, 405, 386, 56),
                    Key::Confirm,
                    "确认发送",
                    MINT,
                    CARD,
                    20,
                )
            }
        } else if job.as_ref().is_some_and(|j| j.state == "review") {
            self.button(
                c,
                (18, 405, 604, 56),
                Key::Open("ws.task"),
                "核对任务",
                MINT,
                CARD,
                20,
            );
        } else if job.as_ref().is_some_and(|j| !j.agent) {
            self.button(
                c,
                (18, 405, 604, 56),
                Key::Open("ws.task"),
                "管理任务",
                MINT,
                CARD,
                20,
            );
        } else if let Some(row) = job.filter(|j| j.agent) {
            self.button(c, (18, 405, 181, 56), Key::Log, "执行日志", CARD, TEAL, 18);
            if row.waiting() {
                self.button(
                    c,
                    (211, 405, 411, 56),
                    Key::Reply,
                    "回答并继续",
                    MINT,
                    CARD,
                    20,
                )
            } else {
                self.button(
                    c,
                    (211, 405, 411, 56),
                    Key::Open("ws.task"),
                    "管理任务",
                    MINT,
                    CARD,
                    20,
                )
            }
        } else {
            self.pager(c, self.scroll / 8, self.max / 8)
        }
    }
    pub fn draw(&mut self, c: &mut Canvas) {
        self.keys.clear();
        c.rect(0, 0, 640, 480, 0, BG);
        let pet = self.page == Page::Feature
            && self.nav.pad.is_none()
            && (self.pet_panel(c) || (self.nav.review.is_none() && self.draw_pet(c)));
        if !pet {
            self.header(c)
        }
        match self.page {
            Page::Feature if pet => {}
            Page::Home => self.home(c),
            Page::Feature if self.nav.view.tabs && self.nav.review.is_none() => self.tools(c),
            Page::Feature => self.feature(c),
            Page::Input => self.input(c),
            Page::Tasks => self.tasks(c),
            Page::Detail if self.sheet() => self.steps(c),
            _ => self.detail(c),
        }
        if self.nav.loading && self.media.submitting {
            self.keys.clear()
        } else if self.nav.loading && self.nav.pending_until.is_none() {
            c.rect(187, 395, 266, 64, 19, DEEP);
            c.center(320, 427, "正在处理…", 20, CARD, 230);
            self.keys.clear()
        } else if !self.notice.is_empty() {
            // Keep the editor and keys usable while a message is visible.
            let lines = lines(&self.notice, 27);
            let height = if lines.len() > 1 { 68 } else { 54 };
            let top = if self.page == Page::Input {
                (72 - height) / 2
            } else {
                384 - height
            };
            let left = if self.page == Page::Input { 68 } else { 20 };
            c.rect(left, top, 620 - left, height, 16, DEEP);
            for (i, row) in lines.iter().take(2).enumerate() {
                let y = top
                    + if lines.len() > 1 {
                        20 + i as i32 * 27
                    } else {
                        height / 2
                    };
                c.center((left + 620) / 2, y, row, 18, CARD, 600 - left)
            }
            self.keys
                .retain(|((x, y, w, h), _)| *x + w <= left || *y >= top + height || y + h <= top)
        }
    }
}
