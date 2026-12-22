use crate::keys::Editor;
use crate::service::{Request, Response, Res, Item, Snapshot, SendGoal};
use crate::features::{Action, Nav};
use std::time::{Instant, Duration};
mod turns;
use turns::{Parked, Outbox};

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Page {
    Home,
    Input,
    Confirm,
    Tasks,
    Detail,
    Message,
    Log,
    Feature,
}
#[derive(Clone, Debug, PartialEq)]
pub enum Key {
    ImeTap(i32, i32),
    Tab(usize),
    Jump(usize),
    Cursor(i32),
    Home,
    Exit,
    Back,
    Input,
    TaskList,
    Detail(usize),
    Message(usize),
    Older,
    Newer,
    Open(&'static str),
    Row(usize),
    PetOption(usize),
    Approve,
    Reload,
    Send,
    Confirm,
    Reply,
    Log,
    Stop(usize),
    Retry(usize),
    Check(usize),
    Photo(usize),
    Answer(usize),
    Recover,
    EditFailed,
    Dismiss,
    Example(&'static str),
}
pub enum Effect {
    Draw,
    Request(Request),
    Exit,
    Park,
    Photo([u8; 8]),
    Voice(String),
    Launch(String),
    Terminal(String, String),
    Write(String),
    Play(String),
}
pub fn command_text(text: &str) -> &str {
    let stripped = text.trim();
    let cmd = ["请帮我", "帮我", "请"]
        .iter()
        .find_map(|p| stripped.strip_prefix(p))
        .unwrap_or(stripped)
        .trim_start()
        .trim_end_matches('。');
    if cmd.starts_with("导入") || cmd.starts_with('/') {
        cmd
    } else {
        text
    }
}
pub fn local_draft(text: &str) -> bool {
    let text = text.trim();
    let raw = ["请帮我", "帮我", "请"]
        .iter()
        .find_map(|p| text.strip_prefix(p))
        .unwrap_or(text);
    let cmd = raw.trim_start().trim_end_matches('。');
    if cmd.starts_with('/')
        || [
            "继续任务 ",
            "本机任务 ",
            "联动任务 ",
            "原生助手 ",
            "查看执行日志",
            "记住",
            "记忆导入",
            "忘记",
            "允许模型记住",
            "允许模型使用",
            "取消共享",
            "查看记忆",
            "列出记忆",
            "我的记忆",
            "开启记忆",
            "关闭记忆",
            "启用记忆",
            "禁用记忆",
            "开启技能",
            "关闭技能",
            "启用技能",
            "禁用技能",
            "删除技能",
            "列出技能",
            "查看技能",
            "技能列表",
            "查看参考",
            "导入",
        ]
        .iter()
        .any(|s| cmd.starts_with(s))
    {
        return true;
    }
    let mixed = [
        "然后", "接着", "之后", "并且", "再", "同时", "随后", "判断", "读屏", "屏幕", "代码",
        "编程", "程序", "如果", "根据", "计算", "图片", "音频", "视频", "，", ",", "；", ";", "\n",
    ];
    if mixed.iter().any(|s| cmd.contains(s)) {
        return false;
    }
    if ["提醒", "定时", "计时", "每天", "周期"]
        .iter()
        .any(|s| cmd.contains(s))
    {
        return true;
    }
    let cmd = [
        "在当前工作区里",
        "在当前工作区中",
        "在当前工作区",
        "在工作区里",
        "在工作区中",
        "在工作区",
    ]
    .iter()
    .find_map(|p| cmd.strip_prefix(p))
    .unwrap_or(cmd)
    .trim_start();
    if ["读取", "创建", "追加", "新建"]
        .iter()
        .any(|s| cmd.starts_with(s))
        && cmd.contains('.')
    {
        return true;
    }
    [
        "终端",
        "执行 ",
        "执行命令",
        "运行命令",
        "在终端",
        "读取文件",
        "创建文件",
        "追加文件",
        "新建文件",
        "新建 ",
        "读取 ",
        "追加 ",
        "创建 ",
        "提醒",
        "定时",
        "计时",
    ]
    .iter()
    .any(|s| cmd.starts_with(s))
}
pub type Box4 = (i32, i32, i32, i32);
pub struct Ui {
    pub media: crate::features::media::Media,
    pub nav: Nav,
    pub data: Snapshot,
    pub page: Page,
    pub keys: Vec<(Box4, Key)>,
    pub draft: Editor,
    pub selected: String,
    pub scroll: usize,
    pub max: usize,
    pub history: usize,
    pub jobs: usize,
    pub log: String,
    pub message: Item,
    pub reply: Option<Item>,
    pub notice: String,
    pub ai: bool,
    pub composed: bool,
    pub detail_from: Page,
    side: Option<(Editor, Page, usize)>,
    pub(crate) pending_reply: Option<(Item, Editor)>,
    parked: Vec<Parked>,
    pub(crate) outbox: Option<Outbox>,
    reading: bool,
    discard_refresh: bool,
    pub busy: bool,
    pub sending: bool,
    pub stale: bool,
    pub fresh: bool,
    review: Option<(Instant, SendGoal)>,
    clear_at: Instant,
}
impl Ui {
    pub fn new() -> Self {
        Ui {
            media: Default::default(),
            nav: Nav::default(),
            data: Snapshot::default(),
            page: Page::Home,
            keys: Vec::new(),
            draft: Editor::default(),
            selected: String::new(),
            scroll: 0,
            max: 0,
            history: 0,
            jobs: 0,
            log: String::new(),
            message: Item::default(),
            reply: None,
            notice: String::new(),
            ai: false,
            composed: false,
            detail_from: Page::Home,
            side: None,
            pending_reply: None,
            parked: Vec::new(),
            busy: false,
            sending: false,
            stale: true,
            outbox: None,
            reading: false,
            discard_refresh: false,
            fresh: true,
            review: None,
            clear_at: Instant::now(),
        }
    }
    pub fn temporary_input(&self) -> bool {
        self.side.is_some()
    }
    pub fn job(&self) -> Option<&Item> {
        self.data
            .jobs
            .iter()
            .find(|j| j.id == self.selected && !j.summary)
    }
    pub fn active(&self) -> bool {
        if self.page == Page::Detail {
            return self.job().is_some_and(Item::active);
        }
        self.data.jobs.iter().any(Item::active)
    }
    pub fn refresh_request(&self) -> Request {
        if self.page == Page::Detail {
            Request::Detail(self.data.sid.clone(), self.selected.clone())
        } else {
            Request::Refresh(self.page == Page::Tasks)
        }
    }
    pub fn refresh(&self) -> bool {
        !self.busy && matches!(self.page, Page::Home | Page::Tasks | Page::Detail)
    }
    pub fn start(&mut self, req: &Request) {
        if self.media.submitting && matches!(req, Request::Tool(_)) {
            self.to_chat();
            self.history = 0;
        }
        self.busy = true;
        self.nav.loading = matches!(req, Request::Tool(_));
        // Don't flash a processing overlay on a quick loopback request.
        self.nav.pending_until = (self.nav.loading && !self.media.submitting)
            .then(|| Instant::now() + Duration::from_millis(125));
        self.sending = matches!(req, Request::Send(_));
        self.reading = matches!(req, Request::Refresh(_));
        if let Request::Send(goal) = req {
            self.enqueued(goal)
        }
    }
    pub fn spinner_due(&mut self) -> bool {
        let due = self.nav.pending_until.is_some_and(|t| Instant::now() >= t);
        if due {
            self.nav.pending_until = None
        }
        due
    }
    pub fn receive(&mut self, result: Res<Response>) -> Effect {
        self.nav.pending_until = None;
        let send = self.sending;
        self.nav.loading = false;
        self.busy = false;
        self.sending = false;
        self.reading = false;
        if std::mem::take(&mut self.discard_refresh) {
            self.stale = true;
            return Effect::Draw;
        }
        match result {
            Err(msg) => {
                self.media.submitting = false;
                self.nav.replace = false;
                self.nav.local = false;
                if send {
                    self.stale = true;
                    if let Some(item) = &mut self.outbox {
                        item.error = Some(msg);
                        return Effect::Draw;
                    }
                } else {
                    self.recover_form();
                }
                self.warn(msg)
            }
            Ok(Response::Tool(s)) => return self.finish_view(s),
            Ok(Response::Refresh(mut snapshot, all)) => {
                if self.media.demo && self.data.skin.is_some() {
                    snapshot.skin = self.data.skin
                }
                if !self.data.sid.is_empty() && self.data.sid != snapshot.sid {
                    self.to_chat();
                    self.remember_chat();
                    self.pending_reply = None;
                    self.outbox = None;
                    self.selected.clear();
                    self.draft = Editor::default();
                    self.media.draft = None;
                    self.log.clear();
                    self.message = Item::default();
                    self.history = 0;
                    self.jobs = 0;
                }
                self.resume_chat(&snapshot);
                self.fresh = self.data != snapshot;
                self.data = snapshot;
                self.stale = self.page == Page::Detail || all != (self.page == Page::Tasks);
                Effect::Draw
            }
            Ok(Response::Detail(sid, item)) => {
                // Never replace the visible task after a back gesture or a session change.
                if self.page != Page::Detail || sid != self.data.sid || self.selected != item.id {
                    self.fresh = false;
                } else if let Some(old) = self.data.jobs.iter_mut().find(|j| j.id == item.id) {
                    self.fresh = *old != item;
                    if self.fresh {
                        *old = item
                    }
                } else {
                    self.data.jobs.push(item);
                    self.fresh = true;
                }
                Effect::Draw
            }
            Ok(Response::Sent(id)) => self.ack(id),
            Ok(Response::Changed(sid, id, msg)) => {
                self.stale = true;
                if sid == self.data.sid
                    && (self.page == Page::Home || self.page == Page::Detail && self.selected == id)
                {
                    return self.warn(&msg);
                }
                Effect::Draw
            }
            Ok(Response::Question(sid, item)) => {
                if self.page == Page::Home
                    && self.data.sid == sid
                    && item.waiting()
                    && self
                        .data
                        .jobs
                        .iter()
                        .any(|j| j.id == item.id && j.waiting())
                {
                    self.start_reply(item);
                }
                Effect::Draw
            }
            Ok(Response::Log(id, text)) => {
                if self.page == Page::Detail && id == self.selected {
                    self.log = self.job().map(|j| j.trace.clone()).unwrap_or_default();
                    if !self.log.is_empty() && !text.is_empty() {
                        self.log.push('\n')
                    }
                    self.log.push_str(&text);
                    self.go(Page::Log);
                }
                Effect::Draw
            }
        }
    }
    pub fn begin_input(&mut self, temporary: bool) {
        if temporary && self.side.is_none() {
            self.side = Some((std::mem::take(&mut self.draft), self.page, self.scroll));
        }
        self.go(Page::Input);
    }
    fn end_input(&mut self) {
        self.ai = false;
        self.composed = false;
        if let Some((prev, page, pos)) = self.side.take() {
            let temp = std::mem::replace(&mut self.draft, prev);
            if let Some(item) = self.reply.take() {
                self.pending_reply = Some((item, temp))
            }
            self.go(page);
            self.scroll = pos;
        }
    }
    pub fn to_chat(&mut self) {
        self.leave_tools();
        self.end_input();
        self.reply = None;
        self.go(Page::Home)
    }
    pub fn go(&mut self, page: Page) {
        self.page = page;
        self.scroll = 0;
        self.max = 0;
        self.stale = true;
        if page != Page::Confirm {
            self.review = None
        }
    }
    pub fn warn(&mut self, text: &str) -> Effect {
        self.notice = text.chars().take(54).collect();
        self.clear_at = Instant::now() + Duration::from_millis(2600);
        Effect::Draw
    }
    pub fn clear_notice(&mut self) -> bool {
        let now = Instant::now();
        let hint = self
            .nav
            .pet_hint
            .as_ref()
            .is_some_and(|(_, until)| now >= *until);
        if hint {
            self.nav.pet_hint = None
        }
        if !self.notice.is_empty() && now >= self.clear_at {
            self.notice.clear();
            true
        } else {
            hint
        }
    }
    pub fn hit(&self, x: i32, y: i32) -> Option<Key> {
        self.keys
            .iter()
            .rev()
            .find(|((l, t, w, h), _)| x >= *l && x < l + w && y >= *t && y < t + h)
            .map(|(_, k)| k.clone())
    }
    fn send(&mut self) -> Effect {
        if self.busy {
            return self.warn("正在同步，请稍后发送");
        }
        if self.draft.pending() {
            return self.warn("请先选择候选字词");
        }
        if self.nav.form.is_some() {
            return self.submit_form();
        }
        if self.outbox.is_some() {
            return self.warn("请先核对上一条消息");
        }
        if self.media.draft.is_some() && self.is_composer() {
            return self.send_attachment();
        }
        let text = self.draft.text.trim();
        if self.reply.is_none() && !self.composed && !self.ai && local_draft(text) {
            if text.len() > 4096 {
                return self.warn("本机指令不能超过 4096 字节");
            }
            if self.data.sid.is_empty() {
                return self.warn("请先连接工作区");
            }
            self.nav.local = true;
            return self.dispatch(
                Action::new("ws.command"),
                command_text(text).to_owned(),
                false,
            );
        }
        let request_id = match crate::service::request_id() {
            Ok(id) => id,
            Err(e) => return self.warn(e),
        };
        let mut goal = SendGoal {
            sid: self.data.sid.clone(),
            text: text.to_owned(),
            reply: self.reply.clone(),
            full: self.data.full,
            confirmed: true,
            request_id,
            ..Default::default()
        };
        if let Err(e) = goal.wire(goal.full) {
            return self.warn(e);
        }
        if !goal.full || self.composed {
            self.review = Some((Instant::now(), goal));
            self.go(Page::Confirm);
            Effect::Draw
        } else {
            goal.confirmed = false;
            Effect::Request(Request::Send(goal))
        }
    }
    pub fn press(&mut self, key: Key, held: bool) -> Effect {
        if self.nav.loading && !matches!(key, Key::Exit) {
            return self.warn("操作处理中，请稍候");
        }
        if self.sending
            && !matches!(
                key,
                Key::Input | Key::Back | Key::Cursor(_) | Key::ImeTap(..) | Key::Older | Key::Newer
            )
        {
            return self.warn("正在提交，请稍候");
        }
        self.notice.clear();
        match key {
            Key::Exit => {
                return if held && self.page == Page::Home {
                    if self.busy {
                        return self.warn("正在同步，请稍后挂起");
                    }
                    Effect::Park
                } else {
                    Effect::Exit
                }
            }
            Key::Open(name) => return self.open(name),
            Key::Row(i) => return self.choose(i),
            Key::PetOption(n) => return self.pick_pet_option(n),
            Key::Approve => return self.approve(),
            Key::Reload => return self.reload(),
            Key::Tab(i) => {
                if self.page == Page::Feature && self.nav.view.tabs && self.nav.review.is_none() {
                    self.scroll = i.min(crate::features::CATEGORIES.len() - 1)
                }
            }
            Key::Cursor(n) => {
                if self.page == Page::Input {
                    self.draft.move_by(n)
                }
            }
            Key::ImeTap(x, y) => return self.ime_tap(x, y),
            Key::Jump(page) => {
                if self.page == Page::Feature && self.nav.review.is_none() && !self.nav.view.tabs {
                    self.scroll = page.min(self.max)
                }
            }
            Key::Home => self.to_chat(),
            Key::Back => {
                if self.page == Page::Feature || self.nav.form.is_some() {
                    return self.pop_view();
                }
                let page = match self.page {
                    Page::Home => return Effect::Exit,
                    Page::Input if self.side.is_some() => {
                        self.end_input();
                        return Effect::Draw;
                    }
                    Page::Detail => self.detail_from,
                    Page::Log => Page::Detail,
                    Page::Confirm => Page::Input,
                    _ => Page::Home,
                };
                self.go(page)
            }
            Key::Input => {
                if self.page == Page::Home
                    && self.draft.text.is_empty()
                    && self.media.draft.is_none()
                    && self.outbox.is_none()
                {
                    if let Some(i) = self.current_question() {
                        return self.turn_key(Key::Answer(i));
                    }
                }
                self.begin_input(false)
            }
            Key::TaskList => {
                self.to_chat();
                self.jobs = 0;
                self.go(Page::Tasks)
            }
            Key::Detail(i) => {
                if let Some(item) = self.data.jobs.get(i) {
                    self.selected = item.id.clone();
                    self.detail_from = self.page;
                    if item.state == "review" || !item.agent {
                        return self.open("ws.task");
                    }
                    self.go(Page::Detail);
                }
            }
            Key::Message(i) => {
                if let Some(item) = self.data.events.get(i) {
                    self.message = item.clone();
                    self.go(Page::Message);
                }
            }
            Key::Older | Key::Newer => {
                let up = key == Key::Older;
                let shift = |v: usize, step: usize, limit: usize| {
                    if up {
                        (v + step).min(limit)
                    } else {
                        v.saturating_sub(step)
                    }
                };
                match self.page {
                    Page::Home => self.history = shift(self.history, 1, self.max),
                    Page::Tasks => self.jobs = shift(self.jobs, 4, self.max),
                    Page::Input => {
                        if self.draft.pending() {
                            return self.ime_key(if up {
                                crate::ime::Key::PageDown
                            } else {
                                crate::ime::Key::PageUp
                            });
                        }
                    }
                    Page::Feature => self.scroll = shift(self.scroll, 1, self.max),
                    Page::Detail if self.sheet() => self.scroll = shift(self.scroll, 1, self.max),
                    _ => self.scroll = shift(self.scroll, 8, self.max),
                }
            }
            Key::Log => {
                if !self.busy && self.job().is_some_and(|j| j.agent) {
                    return Effect::Request(Request::Log(
                        self.data.sid.clone(),
                        self.selected.clone(),
                    ));
                }
            }
            Key::Reply => {
                if let Some(item) = self.job().filter(|i| i.waiting()).cloned() {
                    self.start_reply(item)
                }
            }
            Key::Confirm => {
                if self.page != Page::Confirm || self.busy || self.scroll < self.max {
                    return self.warn("请先核对完整内容");
                }
                if let Some((stamp, goal)) = self.review.take() {
                    if stamp.elapsed().as_secs() < 120
                        && goal.sid == self.data.sid
                        && goal.text == self.draft.text.trim()
                    {
                        return Effect::Request(Request::Send(goal));
                    }
                }
                self.go(Page::Input);
                return self.warn("请重新核对目标");
            }
            Key::Send => return self.send(),
            _ => return self.turn_key(key),
        }
        Effect::Draw
    }
}
