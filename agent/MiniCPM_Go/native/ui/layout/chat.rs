//! One conversation, with explicit drill-down. Only daemon-issued actions can
//! create a side-effecting button. Assistant prose is always rendered as text.
use super::*;
use crate::service::{Item, Snapshot, UNCERTAIN};

#[derive(Debug, PartialEq, Clone, Copy)]
enum Row {
    Event(usize),
    Outcome(usize, Option<usize>),
    Pending,
}

fn queued_note(e: &Item) -> bool {
    if e.kind != "tool" {
        return false;
    }
    if !e.job_id.is_empty() {
        return true;
    }
    let Some(body) = e.text.strip_prefix('#') else {
        return false;
    };
    let rest = body.trim_start_matches(|v: char| v.is_ascii_digit());
    rest.len() < body.len()
        && (rest.starts_with(" 本机任务")
            || rest.contains("结果见任务页")
            || matches!(rest, " 已取消" | " 已恢复" | " 已暂停"))
}
fn rows(data: &Snapshot) -> Vec<Row> {
    let mut out = Vec::new();
    let mut seen = Vec::new();
    for (i, e) in data.events.iter().enumerate() {
        if e.text.is_empty()
            || queued_note(e)
            || !matches!(
                e.kind.as_str(),
                "user" | "assistant" | "result" | "error" | "note" | "tool" | "file"
            )
        {
            continue;
        }
        if !e.job_id.is_empty() {
            if let Some((j, job)) = data
                .jobs
                .iter()
                .enumerate()
                .find(|(_, r)| r.agent && r.id == e.job_id)
            {
                let special = job.waiting()
                    || job.state == "failed"
                    || job.state == "cancelled"
                    || job.photo_id().is_some()
                    || job.action == "check";
                if special
                    && !seen.contains(&j)
                    && matches!(e.kind.as_str(), "user" | "assistant" | "result" | "error")
                {
                    seen.push(j);
                    let mine = e.kind == "user";
                    out.push(Row::Outcome(j, (!mine).then_some(i)));
                    if !mine {
                        continue;
                    }
                }
            }
        }
        out.push(Row::Event(i))
    }
    out
}

fn clipped(text: &str, width: usize, limit: usize) -> Vec<String> {
    let mut rows = lines(text, width);
    if rows.len() > limit {
        rows.truncate(limit);
        if let Some(last) = rows.last_mut() {
            last.pop();
            last.push('…')
        }
    }
    rows
}

fn bubble(
    c: &mut Canvas,
    y: i32,
    text: &str,
    mine: bool,
    quiet: bool,
    limit: usize,
) -> Option<Box4> {
    let rows = clipped(text, 23, limit);
    let h = rows.len() as i32 * 29 + 26;
    if y - h < 80 {
        return None;
    }
    let width = (rows
        .iter()
        .map(|s| {
            s.chars()
                .map(|ch| if ch.is_ascii() { 15 } else { 22 })
                .sum::<i32>()
        })
        .max()
        .unwrap_or(0)
        + 38)
        .clamp(83, 534);
    let x = if mine { 621 - width } else { 68 };
    let y = y - h;
    if !mine {
        if quiet {
            c.circle(38, y + 25, 15, LINE);
            c.circle(38, y + 25, 6, MUTE)
        } else {
            mark(c, 38, y + 24)
        }
    }
    c.rect(x, y, width, h, 18, if mine { MINT } else { CARD });
    for (idx, row) in rows.iter().enumerate() {
        c.text(
            x + 17,
            y + 26 + idx as i32 * 29,
            row,
            if quiet { 18 } else { 21 },
            if mine {
                CARD
            } else if quiet {
                MUTE
            } else {
                TEXT
            },
            width - 30,
        )
    }
    Some((x, y, width, h))
}

impl Ui {
    fn progress(&mut self, c: &mut Canvas, base: i32) -> i32 {
        if let Some(p) = &self.outbox {
            let Some(msg) = p.error else {
                c.circle(40, base - 25, 6, MINT);
                c.text(59, base - 25, "正在发送…", 19, TEAL, 400);
                return base - 57;
            };
            let uncertain = msg == UNCERTAIN;
            let can_edit = p.goal.retry.is_empty();
            c.text(72, base - 81, msg, 18, GOLD, 525);
            if uncertain {
                self.button(
                    c,
                    (72, base - 58, 179, 49),
                    Key::Recover,
                    "核对并重试",
                    TEAL,
                    CARD,
                    18,
                );
            } else if can_edit {
                self.button(
                    c,
                    (72, base - 58, 179, 49),
                    Key::EditFailed,
                    "编辑消息",
                    TEAL,
                    CARD,
                    18,
                );
            }
            self.button(
                c,
                (263, base - 58, 140, 49),
                Key::TaskList,
                "查看任务",
                CARD,
                TEAL,
                18,
            );
            self.button(
                c,
                (415, base - 58, 122, 49),
                Key::Dismiss,
                "关闭",
                CARD,
                MUTE,
                18,
            );
            return base - 108;
        }
        let Some((idx, item)) = self.data.jobs.iter().enumerate().find(|(_, j)| {
            j.active()
                || j.state == "review"
                || j.waiting()
                    && !self
                        .data
                        .events
                        .iter()
                        .any(|e| !queued_note(e) && e.job_id == j.id)
        }) else {
            return base;
        };
        let active = item.active() && item.agent;
        let label = if !item.progress.is_empty() {
            mono(&item.progress, 20)
        } else if item.state == "queued" {
            "正在等待执行…".into()
        } else if item.state == "running" {
            "正在处理消息…".into()
        } else {
            format!("{}  ·  {}", item.label(), mono(&item.text, 14))
        };
        let y = base - 60;
        c.rect(18, y, 604, 58, 18, DEEP);
        spinner(c, 36, y + 29, "#84EED4");
        c.text(84, y + 29, &label, 18, CARD, 361);
        c.center(477, y + 29, "展开", 17, "#B8F9E2", 65);
        self.keys.push((
            (18, y, if active { 500 } else { 604 }, 58),
            Key::Detail(idx),
        ));
        if active {
            self.button(
                c,
                (524, y + 5, 92, 48),
                Key::Stop(idx),
                "停止",
                TINT,
                TEAL,
                18,
            )
        }
        y - 12
    }

    fn outcome(
        &mut self,
        c: &mut Canvas,
        base: i32,
        index: usize,
        event: Option<usize>,
    ) -> Option<i32> {
        let job = &self.data.jobs[index];
        let photo = job.photo_id().is_some();
        let check = job.action == "check";
        let waiting = job.waiting();
        let retry = job.retryable() && self.data.full;
        let text = event
            .map(|i| self.data.events[i].text.as_str())
            .filter(|s| !s.is_empty())
            .unwrap_or(&job.output);
        let text = if waiting && !job.question.is_empty() {
            &job.question
        } else if waiting {
            text.lines().next().unwrap_or("")
        } else if photo && job.state != "done" {
            "本次照片已在相册核实，原任务未全部完成。"
        } else {
            text
        };
        let title = if photo {
            "已核对保存结果"
        } else if waiting {
            "请补充信息"
        } else if check {
            "还不能确认照片已保存"
        } else if job.state == "cancelled" {
            "已停止执行"
        } else if text.contains("MAP")
            && ["超时", "网络", "连接", "解析"]
                .iter()
                .any(|w| text.contains(w))
        {
            "暂时连不上模型"
        } else if text.contains("快门") || text.contains("拍照") {
            "没有拍到照片"
        } else {
            "未完成"
        };
        let lines = clipped(text, 26, if photo { 2 } else { 3 });
        let height = if photo { 135 } else { 100 } + lines.len() as i32 * 26;
        let y = base - height;
        if y < 80 {
            return None;
        }
        mark(c, 38, y + 24);
        let title_ink = if photo || waiting { TEAL } else { GOLD };
        c.text(74, y + 21, title, 20, title_ink, 452);
        if photo {
            c.text(493, y + 21, "查看过程", 17, TEAL, 93);
            next(c, 596, y + 21)
        }
        for (i, row) in lines.iter().enumerate() {
            c.text(74, y + 53 + i as i32 * 26, row, 19, TEXT, 529)
        }
        self.keys.push(((67, y, 547, height), Key::Detail(index)));
        if photo {
            c.rect(72, base - 86, 527, 85, 17, LINE);
            c.rect(73, base - 85, 525, 83, 16, CARD);
            icons::tool(c, 113, base - 44, "attach.image");
            c.text(157, base - 57, "在相册中查看", 20, TEXT, 385);
            c.text(157, base - 28, "本次拍摄  ·  JPG", 17, MUTE, 385);
            next(c, 567, base - 44);
            self.keys
                .push(((72, base - 86, 527, 85), Key::Photo(index)));
        } else {
            let mut x = 72;
            if let Some((key, label)) = if waiting {
                Some((Key::Answer(index), "回答并继续"))
            } else if check {
                Some((Key::Check(index), "核对结果"))
            } else if retry {
                Some((Key::Retry(index), "重试"))
            } else {
                None
            } {
                self.button(c, (x, base - 52, 149, 49), key, label, TEAL, CARD, 18);
                x += 161
            }
            self.button(
                c,
                (x, base - 52, 145, 49),
                Key::Detail(index),
                "查看过程",
                CARD,
                TEAL,
                18,
            );
        }
        Some(y)
    }

    pub(super) fn home(&mut self, c: &mut Canvas) {
        let bottom = if self.media.submitting {
            if let Some(file) = &self.media.draft {
                let text = format!("{}  {}", mono(&file.label, 19), mono(&self.draft.text, 34));
                bubble(c, 323, &text, true, false, 3);
                spinner(c, 34, 354, MINT);
                c.text(83, 354, "正在发送附件…", 19, TEAL, 480)
            }
            self.composer(c);
            return;
        } else if self.media.draft.is_some() {
            self.attachment_strip(c);
            305
        } else {
            379
        };
        let floor = self.progress(c, bottom);
        let mut events = rows(&self.data);
        if self.outbox.is_some() {
            events.insert(0, Row::Pending)
        }
        self.max = events.len().saturating_sub(1);
        self.history = self.history.min(self.max);
        if events.is_empty() && floor == 379 {
            c.circle(320, 151, 36, TINT);
            spinner(c, 304, 151, TEAL);
            c.center(320, 219, "今天想一起做什么？", 27, TEXT, 550);
            let hint = if self.data.sid.is_empty() {
                "正在连接板上服务…"
            } else if self.data.key {
                "打字或说出你的目标"
            } else {
                "可处理本机任务，云端对话需配置 Key"
            };
            c.center(320, 262, hint, 19, MUTE, 570);
            if self.data.key && self.draft.text.is_empty() && !self.draft.pending() {
                self.button(
                    c,
                    (147, 300, 166, 51),
                    Key::Example("拍一张照片"),
                    "拍一张照片",
                    CARD,
                    TEAL,
                    18,
                );
                self.button(
                    c,
                    (324, 300, 171, 51),
                    Key::Example("拍照后打开相册查看"),
                    "拍照后查看",
                    CARD,
                    TEAL,
                    18,
                );
            }
        } else {
            let mut y = floor;
            for row in events.iter().skip(self.history) {
                let next = match *row {
                    Row::Event(i) => {
                        let item = &self.data.events[i];
                        let quiet = matches!(item.kind.as_str(), "tool" | "note" | "file");
                        let limit = if quiet {
                            1
                        } else if y == floor {
                            4
                        } else {
                            2
                        };
                        let steps = (item.kind == "assistant" && !item.job_id.is_empty())
                            .then(|| {
                                self.data
                                    .jobs
                                    .iter()
                                    .position(|j| j.has_steps && j.id == item.job_id)
                            })
                            .flatten();
                        bubble(
                            c,
                            y - if steps.is_some() { 44 } else { 0 },
                            &item.text,
                            item.kind == "user",
                            quiet,
                            limit,
                        )
                        .map(|b| {
                            self.keys.push((b, Key::Message(i)));
                            if let Some(idx) = steps {
                                c.text(82, y - 21, "查看执行过程", 17, TEAL, 137);
                                next(c, 217, y - 21);
                                self.keys.push(((68, y - 43, 187, 43), Key::Detail(idx)));
                            }
                            b.1
                        })
                    }
                    Row::Outcome(idx, event) => self.outcome(c, y, idx, event),
                    Row::Pending => self
                        .outbox
                        .as_ref()
                        .and_then(|p| bubble(c, y, &p.goal.text, true, false, 3))
                        .map(|b| b.1),
                };
                let Some(top) = next else { break };
                y = top - 12;
            }
            if self.max > 0 {
                c.rect(630, 87, 4, floor - 93, 2, LINE);
                let dy = (floor - 119) * (self.max - self.history) as i32 / self.max as i32;
                c.rect(630, 87 + dy, 4, 26, 2, "#739D9B");
            }
        }
        self.composer(c)
    }

    fn composer(&mut self, c: &mut Canvas) {
        c.rect(0, 390, 640, 90, 0, CARD);
        c.rect(0, 390, 640, 1, 0, LINE);
        c.circle(42, 432, 25, BG);
        c.line(32, 432, 52, 432, 3, TEAL);
        c.line(42, 422, 42, 442, 3, TEAL);
        self.keys
            .push(((12, 400, 60, 62), Key::Open("attachments")));
        let attached = self.media.draft.is_some();
        let typing = !self.draft.text.trim().is_empty();
        let waiting = !attached && self.current_question().is_some() && self.outbox.is_none();
        let label = if typing {
            mono(&self.draft.text, 17)
        } else if attached {
            "输入问题（可选）".into()
        } else if waiting {
            "输入回答…".into()
        } else {
            "输入消息…".into()
        };
        let right = if typing && !attached { 496 } else { 451 };
        c.rect(76, 403, right - 76, 58, 27, BG);
        c.text(
            97,
            432,
            &label,
            20,
            if typing { TEXT } else { MUTE },
            right - 111,
        );
        self.keys.push(((76, 403, right - 76, 58), Key::Input));
        c.rect(right + 10, 403, 612 - right, 58, 27, TEAL);
        if typing || attached {
            c.center(
                (632 + right) / 2,
                432,
                if attached { "发送附件" } else { "发送" },
                21,
                CARD,
                151,
            );
            self.keys
                .push(((right + 10, 403, 612 - right, 58), Key::Send));
        } else {
            spinner(c, 478, 432, CARD);
            c.text(522, 432, "开始语音", 20, CARD, 95);
            self.keys.push(((461, 403, 161, 58), Key::Open("voice")));
        }
        c.rect(266, 470, 108, 4, 2, LINE);
    }

    pub(super) fn steps(&mut self, c: &mut Canvas) {
        self.keys.clear();
        c.rect(0, 60, 640, 429, 25, CARD);
        c.rect(291, 71, 58, 5, 3, LINE);
        c.text(24, 109, "执行过程", 23, TEXT, 126);
        c.text(145, 108, &format!("任务 #{}", self.selected), 17, MUTE, 206);
        c.line(583, 100, 601, 118, 2, TEXT);
        c.line(583, 118, 601, 100, 2, TEXT);
        self.keys.push(((555, 80, 69, 57), Key::Back));
        c.rect(25, 139, 590, 1, 0, LINE);
        let Some(job) = self.job().cloned() else {
            c.center(320, 254, "正在读取进度…", 20, MUTE, 557);
            return;
        };
        let Some(idx) = self.data.jobs.iter().position(|r| r.id == job.id) else {
            return;
        };
        let mut steps = job
            .steps
            .lines()
            .filter(|v| !v.trim().is_empty())
            .map(str::to_owned)
            .collect::<Vec<_>>();
        let summary = if job.active() && !job.progress.is_empty() {
            &job.progress
        } else {
            &job.output
        };
        if !summary.is_empty() && steps.last() != Some(summary) {
            steps.extend(lines(summary, 27))
        }
        if steps.is_empty() {
            steps.push(job.label().into())
        }
        self.max = steps.len().saturating_sub(5);
        self.scroll = self.scroll.min(self.max);
        if self.max > 0 {
            c.text(
                351,
                109,
                &format!("{}–{} / {}", self.scroll + 1, self.scroll + 5, steps.len()),
                16,
                MUTE,
                184,
            )
        }
        for (n, line) in steps.iter().skip(self.scroll).take(5).enumerate() {
            let y = 164 + 50 * n as i32;
            c.circle(
                38,
                y,
                5,
                if job.state == "failed" && n + self.scroll + 1 == steps.len() {
                    GOLD
                } else {
                    MINT
                },
            );
            c.text(61, y, &mono(line, 28), 19, TEXT, 545);
            c.rect(25, y + 24, 590, 1, 0, LINE);
        }
        self.button(c, (18, 404, 173, 53), Key::Log, "技术日志", BG, TEAL, 18);
        self.button(
            c,
            (200, 404, 180, 53),
            Key::Open("ws.task"),
            "管理任务",
            BG,
            TEXT,
            18,
        );
        let (action, label) = if job.waiting() {
            (Key::Reply, "回答并继续")
        } else if job.active() {
            (Key::Stop(idx), "停止执行")
        } else if job.photo_id().is_some() {
            (Key::Photo(idx), "在相册中查看")
        } else if job.action == "check" {
            (Key::Check(idx), "核对结果")
        } else if job.retryable() && self.data.full {
            (Key::Retry(idx), "重试")
        } else {
            (Key::Back, "回到对话")
        };
        self.button(c, (389, 404, 233, 53), action, label, MINT, CARD, 19)
    }
}
