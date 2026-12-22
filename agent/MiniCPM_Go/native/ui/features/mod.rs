//! A tool returns data, never pixels or executable paths. Only the Rust client
//! owns focus, navigation, drafts, touch regions and approval surfaces.
pub mod play;
pub mod media;
#[cfg(test)]
mod media_tests;
use crate::{
    ui::{Ui, Page, Effect},
    service::Request,
    keys::{Editor, Lang},
};
use std::time::Instant;
#[derive(Default, Clone, Debug)]
pub struct Action {
    pub label: String,
    pub hint: String,
    pub op: String,
    pub arg: String,
    pub input: String,
    pub prefill: String,
    pub confirm: String,
    pub danger: bool,
    pub secret: bool,
}
impl Action {
    pub fn new(op: &str) -> Self {
        Self {
            op: op.into(),
            ..Default::default()
        }
    }
}
#[derive(Default, Debug)]
pub struct Screen {
    pub pane: media::Pane,
    pub tabs: bool,
    pub direct: bool,
    pub notice: String,
    pub title: String,
    pub body: String,
    pub rows: Vec<Action>,
    pub refresh: String,
    pub refresh_arg: String,
    pub home: bool,
    pub exit: bool,
    pub launch: String,
    pub play: String,
    pub image: Vec<u8>,
    pub photo: String,
}
impl Screen {
    fn nap_delay(&self) -> Option<u64> {
        if self.refresh != "pet.home" {
            return None;
        }
        self.rows
            .iter()
            .find(|a| a.op == "pet.catch_hint")?
            .arg
            .parse()
            .ok()
            .filter(|s| (1..=60).contains(s))
    }
}
pub struct Call {
    pub sid: String,
    pub action: Action,
    pub text: String,
    pub confirmed: bool,
    pub photo: String,
    pub request_id: String,
}
#[derive(Default)]
pub struct Nav {
    pub pet_choice: Option<usize>,
    pub pet_wake: Option<Instant>,
    pet_changed: bool,
    pub pet_hint: Option<(String, Instant)>,
    pub view: Screen,
    stack: Vec<(Page, Screen, usize)>,
    pub form: Option<Action>,
    pub review: Option<(Action, String, Instant)>,
    saved: Option<(Editor, Page, usize)>,
    pub loading: bool,
    pub pending_until: Option<Instant>,
    pub pad: Option<Action>,
    pub replace: bool,
    pub local: bool,
    pub edit_retry: Option<(Action, String)>,
    pub prev_scroll: usize,
}
pub fn menu(title: &str, body: &str, entries: &[(&str, &str, &str)]) -> Screen {
    Screen {
        title: title.into(),
        body: body.into(),
        rows: entries
            .iter()
            .map(|&(op, label, hint)| Action {
                label: label.into(),
                hint: hint.into(),
                ..Action::new(op)
            })
            .collect(),
        ..Default::default()
    }
}
pub const CATEGORIES: [&str; 3] = ["常用", "工作区", "扩展与设置"];
pub const TOOLS: [[(&str, &str); 9]; 3] = [
    [
        ("camera", "拍照分析"),
        ("video", "视频对话"),
        ("casual", "轻松闲聊"),
        ("ws.files", "文件"),
        ("sys.term", "本机终端"),
        ("ai", "AI 操作"),
        ("pet.home", "宠物"),
        ("background-live", "后台语音"),
        ("ws.metrics", "板子状态"),
    ],
    [
        ("ws.records", "工作记录"),
        ("ws.search", "全局搜索"),
        ("ws.goals", "目标与计划"),
        ("ws.automation", "定时任务"),
        ("ws.favorites", "收藏"),
        ("ws.templates", "常用模板"),
        ("ws.quick", "快捷指令"),
        ("ws.memory", "记忆"),
        ("ws.skills", "技能"),
    ],
    [
        ("ws.permissions", "执行权限"),
        ("ws.usage", "模型用量"),
        ("addon.ssh", "SSH 主机"),
        ("addon.agents", "长期智能体"),
        ("addon.team", "团队协作"),
        ("addon.mcp", "MCP 服务"),
        ("addon.plugins", "插件市场"),
        ("addon.code", "代码插件"),
        ("addon.community", "社区"),
    ],
];
impl Ui {
    pub fn can_jump_home(&self) -> bool {
        self.nav
            .stack
            .last()
            .is_some_and(|(page, _, _)| *page != Page::Home)
    }
    fn push_view(&mut self, view: Screen) {
        // Replace a refreshed list in place, including a return from a successful edit.
        if !view.refresh.is_empty() && self.nav.review.is_none() {
            let same = |s: &Screen| {
                s.refresh == view.refresh
                    && (matches!(view.refresh.as_str(), "pet.home" | "pet.settings")
                        || s.refresh_arg == view.refresh_arg)
            };
            if same(&self.nav.view) {
                self.nav.replace = true;
            } else if let Some(i) = self.nav.stack.iter().rposition(|(_, s, _)| same(s)) {
                self.scroll = self.nav.stack[i].2;
                self.nav.stack.truncate(i);
                self.nav.replace = true;
            }
        }
        if !self.nav.replace {
            if self.nav.stack.len() >= 10 {
                self.nav.stack.remove(0);
            }
            self.nav
                .stack
                .push((self.page, std::mem::take(&mut self.nav.view), self.scroll));
        }
        let scroll = if self.nav.replace { self.scroll } else { 0 };
        self.nav.view = view;
        self.nav.replace = false;
        self.go(Page::Feature);
        self.scroll = scroll
    }
    pub fn leave_tools(&mut self) {
        self.media.lens = None;
        self.media.from_input = false;
        self.restore_draft();
        self.nav = Nav::default();
    }
    pub fn pop_view(&mut self) -> Effect {
        if self.nav.pet_choice.take().is_some() {
            return Effect::Draw;
        }
        if self.nav.pad.take().is_some() {
            return Effect::Draw;
        }
        if let Some((a, text, _)) = self.nav.review.take() {
            self.scroll = self.nav.prev_scroll;
            self.reopen_form(a, text);
            return Effect::Draw;
        }
        if self.nav.form.is_some() {
            self.restore_draft();
            return Effect::Draw;
        }
        if self.nav.view.pane == media::Pane::Lens {
            self.media.lens = None;
        }
        if self.nav.view.pane == media::Pane::Picker {
            self.media.from_input = false;
        }
        if let Some((page, previous, scroll)) = self.nav.stack.pop() {
            let resync = self.nav.view.refresh == "pet.settings"
                && previous.refresh == "pet.home"
                && std::mem::take(&mut self.nav.pet_changed);
            // A nap may have ended while another page was on top.
            let resync = resync || previous.nap_delay().is_some();
            self.nav.pet_wake = None;
            self.nav.pet_hint = None;
            self.nav.view = previous;
            self.go(page);
            self.scroll = scroll;
            if resync && !self.busy && !self.data.sid.is_empty() && !self.media.demo {
                return self.reload();
            }
        } else {
            self.leave_tools();
            self.go(Page::Home)
        }
        Effect::Draw
    }
    fn restore_draft(&mut self) {
        if let Some((prev, page, pos)) = self.nav.saved.take() {
            self.draft = prev;
            self.go(page);
            self.scroll = pos;
        }
        self.nav.form = None;
    }
    fn reopen_form(&mut self, mut a: Action, text: String) {
        if a.input.is_empty() || a.secret {
            return;
        }
        a.prefill = text;
        self.edit_action(a);
    }
    pub fn recover_form(&mut self) {
        if let Some((a, text)) = self.nav.edit_retry.take() {
            self.reopen_form(a, text)
        }
    }
    pub fn edit_action(&mut self, mut a: Action) {
        self.nav.saved = Some((std::mem::take(&mut self.draft), self.page, self.scroll));
        self.draft.set_text(std::mem::take(&mut a.prefill));
        if a.secret || a.op.starts_with("term.") || a.op.starts_with("addon.ssh") {
            self.draft.lang = Lang::English;
        } else if matches!(a.op.as_str(), "ws.first" | "ws.repeat" | "ws.draw") {
            self.draft.lang = Lang::Symbols;
        }
        self.nav.form = Some(a);
        self.go(Page::Input);
    }
    pub fn submit_form(&mut self) -> Effect {
        let text = self.draft.text.clone();
        if self
            .nav
            .form
            .as_ref()
            .is_some_and(|f| f.op == "pet.question")
            && (text.trim().is_empty()
                || text.chars().count() > 96
                || text.chars().any(char::is_control))
        {
            return self.warn("请输入 1 至 96 字的单行问题");
        }
        if text.len() > 4096 {
            return self.warn("请将内容控制在 4096 字节以内");
        }
        if self.nav.form.as_ref().is_some_and(|f| f.op == "term.input")
            && (text.len() > 1023 || text.contains(['\n', '\r']))
        {
            return self.warn("终端仅接受不超过 1023 字节的单行输入");
        }
        let a = self.nav.form.take().unwrap();
        self.restore_draft();
        self.review_action(a, text)
    }
    fn review_action(&mut self, a: Action, text: String) -> Effect {
        if !a.confirm.is_empty() || a.danger {
            self.nav.prev_scroll = self.scroll;
            self.nav.review = Some((a, text, Instant::now()));
            self.scroll = 0;
            Effect::Draw
        } else {
            self.dispatch(a, text, false)
        }
    }
    pub fn approve(&mut self) -> Effect {
        if self.page != Page::Feature || self.scroll < self.max {
            return self.warn("请先核对完整内容");
        }
        if let Some((a, text, stamp)) = self.nav.review.take() {
            self.scroll = self.nav.prev_scroll;
            if stamp.elapsed().as_secs() >= 120 {
                self.reopen_form(a, text);
                return self.warn("操作已超时，请重新核对");
            }
            return self.dispatch(a, text, true);
        }
        Effect::Draw
    }
    pub fn open(&mut self, op: &str) -> Effect {
        let mut a = Action::new(op);
        if op == "ws.task" {
            a.arg = self.selected.clone()
        }
        self.dispatch(a, String::new(), false)
    }
    pub fn choose(&mut self, i: usize) -> Effect {
        if self.nav.review.is_some() || self.page != Page::Feature {
            return Effect::Draw;
        }
        let Some(mut a) = self.nav.view.rows.get(i).cloned() else {
            return Effect::Draw;
        };
        if self.nav.view.refresh == "pet.settings"
            && matches!(a.op.as_str(), "pet.theme" | "pet.size")
        {
            self.nav.pet_choice = Some(i);
            return Effect::Draw;
        }
        if a.op == "ws.screen_goal" && self.ai && a.prefill.is_empty() {
            a.prefill = self.draft.text.clone()
        }
        if a.op == "ws.draw" && a.input == "绘制手势" {
            self.nav.pad = Some(a);
            return Effect::Draw;
        }
        if !a.input.is_empty() {
            self.edit_action(a);
            return Effect::Draw;
        }
        self.review_action(a, String::new())
    }
    pub fn reload(&mut self) -> Effect {
        if self.nav.view.refresh.is_empty() {
            return Effect::Draw;
        }
        self.nav.replace = true;
        let mut a = Action::new(&self.nav.view.refresh);
        a.arg = self.nav.view.refresh_arg.clone();
        self.dispatch(a, String::new(), false)
    }
    pub fn finish_view(&mut self, mut s: Screen) -> Effect {
        let attachment = std::mem::take(&mut self.media.submitting);
        if attachment && s.home {
            self.media.draft = None;
            self.draft.clear();
            self.history = 0;
        }
        if s.title == "操作未完成" {
            let message = if s.body.is_empty() {
                "操作未完成"
            } else {
                &s.body
            };
            self.nav.replace = false;
            self.nav.local = false;
            self.recover_form();
            return self.warn(message);
        }
        self.nav.edit_retry = None;
        if self.nav.local {
            self.draft.clear();
            self.nav.local = false;
            self.go(Page::Home)
        }
        if s.home {
            self.to_chat();
            if s.notice.is_empty() && !attachment {
                self.remember_chat();
                self.pending_reply = None;
                self.selected.clear();
                self.log.clear();
                self.message = Default::default();
                self.draft = Editor::default();
                self.media.draft = None;
                self.data = Default::default();
                self.history = 0;
                self.jobs = 0;
                self.outbox = None;
            } else {
                self.warn(&s.notice);
            }
            return Effect::Draw;
        }
        if s.exit {
            return Effect::Exit;
        }
        if !s.launch.is_empty() {
            return Effect::Launch(s.launch);
        }
        if !s.play.is_empty() {
            return Effect::Voice(format!("play:{}", s.play));
        }
        if !s.notice.is_empty() {
            self.warn(&s.notice);
        }
        // A single screen for the local preview and its controls, including
        // adapters whose old captions still refer to a separate action page.
        if !s.photo.is_empty() && s.image.len() == 320 * 240 * 3 {
            let model = s
                .body
                .lines()
                .last()
                .filter(|s| s.starts_with("MiniCPM"))
                .unwrap_or("");
            s.body = format!("仅本机预览，确认后才上传。\n{model}");
            s.rows.retain(|row| row.op != "home");
            if let Some(first) = s.rows.first_mut() {
                first.hint.clear()
            }
        }
        // The adapter can skip a purely intermediate page. Never auto-run its action.
        if s.direct
            && s.rows.len() == 1
            && s.body.is_empty()
            && s.image.is_empty()
            && self.page == Page::Feature
        {
            let action = &s.rows[0];
            if !action.input.is_empty() {
                self.edit_action(s.rows.remove(0));
                return Effect::Draw;
            }
            if !action.confirm.is_empty() || action.danger {
                return self.review_action(s.rows.remove(0), String::new());
            }
        }
        if s.refresh == "pet.home" {
            // Old brokers re-used a care op for the game. Never let a tap
            // on that tile feed, wake, or put a companion to sleep.
            for a in &mut s.rows {
                if a.label.starts_with("接松果")
                    && matches!(a.op.as_str(), "pet.rest" | "pet.feed" | "pet.home")
                {
                    *a = Action {
                        label: "接松果".into(),
                        hint: match a.op.as_str() {
                            "pet.rest" => "有点累，歇会儿再玩吧",
                            "pet.feed" => "肚子饿啦，先喂我吧",
                            _ => "我在休息，醒了再玩吧",
                        }
                        .into(),
                        ..Action::new("pet.catch_hint")
                    };
                }
            }
        }
        self.apply_pet_profile(&s);
        self.nav.pet_hint = None;
        if s.refresh == "pet.settings" && self.nav.view.refresh == "pet.settings" {
            for op in ["pet.theme", "pet.quiet"] {
                let hint = |v: &Screen| v.rows.iter().find(|a| a.op == op).map(|a| a.hint.clone());
                self.nav.pet_changed |= hint(&s) != hint(&self.nav.view);
            }
        }
        self.nav.pet_choice = None;
        self.nav.pet_wake = s
            .nap_delay()
            .or_else(|| {
                (s.refresh == "pet.settings" && s.rows.iter().any(|a| a.op == "pet.visible"))
                    .then_some(60)
            })
            .map(|seconds| Instant::now() + std::time::Duration::from_secs(seconds));
        if !s.refresh.is_empty()
            && s.refresh.starts_with("pet.")
            && self.nav.view.refresh == s.refresh
        {
            self.nav.replace = true
        }
        self.push_view(s);
        Effect::Draw
    }
    pub fn dispatch(&mut self, mut a: Action, text: String, confirmed: bool) -> Effect {
        if self.media.demo && matches!(a.op.as_str(), "pet.home" | "pet.settings") {
            if let Some(skin) = self.data.skin {
                a.arg = skin.to_string()
            }
        }
        let op = a.op.as_str();
        match op {
            "home" => self.to_chat(),
            "exit" => return Effect::Exit,
            "tasks" | "background" => return self.press(crate::ui::Key::TaskList, false),
            "tools" => self.push_view(Screen {
                tabs: true,
                title: "工具".into(),
                ..Default::default()
            }),
            "ws.search"
                if self.nav.view.tabs
                    && a.input.is_empty()
                    && text.is_empty()
                    && !self.nav.replace =>
            {
                self.edit_action(Action {
                    input: "搜索会话或消息".into(),
                    ..a
                });
            }
            "ai" => {
                self.begin_input(true);
                self.ai = true;
            }
            "camera" | "attachments" | "attach.camera" | "attach.pick" | "attach.remove"
            | "attach.inspect" | "attach.close" => return self.media_action(a, text),
            _ if op.starts_with("lens.") => return self.media_action(a, text),
            "pet.show" if self.show_pet_pose(&a.arg) => {
                self.nav.pet_hint = None;
                return Effect::Draw;
            }
            "voice" | "casual" | "video" | "start-bg" | "background-live" => {
                if self.data.sid.is_empty() {
                    return self.warn("请等会话同步完成");
                }
                return Effect::Voice(
                    if op == "background-live" {
                        "background"
                    } else {
                        op
                    }
                    .into(),
                );
            }
            "sys.term" | "sys.ssh" | "sys.sftp" => return Effect::Terminal(a.op, a.arg),
            "term.input" => return Effect::Write(text),
            "pet.catch_hint" => {
                self.nav.pet_hint =
                    Some((a.hint, Instant::now() + std::time::Duration::from_secs(3)));
                return Effect::Draw;
            }
            "pet.catch" => return Effect::Play("catch".into()),
            "lab.start" => return Effect::Play(a.arg),
            "compose" => {
                self.begin_input(true);
                self.draft.set_text(a.arg);
                self.composed = !self.draft.text.is_empty();
            }
            _ => {
                if self.busy {
                    self.nav.local = false;
                    self.nav.replace = false;
                    return self.warn("正在同步，请稍候");
                }
                if self.data.sid.is_empty() {
                    return self.warn("请先连接工作区");
                }
                if op.starts_with("attach.") && op == self.nav.view.refresh {
                    self.nav.replace = true;
                    self.scroll = 0;
                }
                if !a.input.is_empty() && !a.secret {
                    self.nav.edit_retry = Some((a.clone(), text.clone()))
                }
                let photo = if op.starts_with("send.") {
                    self.nav.view.photo.clone()
                } else {
                    String::new()
                };
                let request_id = if op.starts_with("send.") || op == "attach.send" {
                    match crate::service::request_id() {
                        Ok(v) => v,
                        Err(e) => return self.warn(e),
                    }
                } else {
                    String::new()
                };
                return Effect::Request(Request::Tool(Call {
                    sid: self.data.sid.clone(),
                    action: a,
                    text,
                    confirmed,
                    photo,
                    request_id,
                }));
            }
        }
        Effect::Draw
    }
}
