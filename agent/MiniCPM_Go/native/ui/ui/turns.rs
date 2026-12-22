//! A submitted message owns its own text and request id. No daemon response can
//! clear the next draft, push a details page or decide to leave the foreground.
use super::*;
use crate::{
    features::media::Attachment,
    service::{request_id, UNCERTAIN},
};

pub(crate) struct Outbox {
    pub goal: SendGoal,
    pub error: Option<&'static str>,
}

pub(super) struct Parked {
    sid: String,
    draft: Editor,
    media: Option<Attachment>,
    pending: Option<Outbox>,
    reply: Option<(Item, Editor)>,
}

impl Ui {
    pub fn can_yield(&self) -> bool {
        self.page == Page::Home
            && (!self.busy || self.reading)
            && !self.data.sid.is_empty()
            && self.outbox.is_none()
            && self.media.lens.is_none()
    }

    pub fn remember_chat(&mut self) {
        if self.data.sid.is_empty() {
            return;
        }
        self.parked.retain(|c| c.sid != self.data.sid);
        if self.draft.text.is_empty()
            && !self.draft.pending()
            && self.media.draft.is_none()
            && self.outbox.is_none()
            && self.pending_reply.is_none()
        {
            return;
        }
        let chat = Parked {
            sid: self.data.sid.clone(),
            draft: std::mem::take(&mut self.draft),
            media: self.media.draft.take(),
            pending: self.outbox.take(),
            reply: self.pending_reply.take(),
        };
        // Bound in-memory drafts, including unsent image payloads. Never put
        // temporary forms, SSH passwords or camera pixels on disk.
        self.parked.push(chat);
        if self.parked.len() > 4 {
            self.parked.remove(0);
        }
    }

    pub fn park(&mut self) {
        self.remember_chat();
        let drafts = std::mem::take(&mut self.parked);
        let demo = self.media.demo;
        let discard = self.reading;
        *self = Ui::new();
        self.media.demo = demo;
        // A poll may have been in flight when PineaDesk borrowed the foreground.
        // Consume it before rendering, even if the active session did not change.
        self.discard_refresh = discard;
        self.busy = discard;
        self.parked = drafts;
    }

    pub(super) fn resume_chat(&mut self, snapshot: &Snapshot) {
        if self.page == Page::Home {
            if let Some(index) = self.parked.iter().position(|c| c.sid == snapshot.sid) {
                let chat = self.parked.remove(index);
                self.draft = chat.draft;
                self.media.draft = chat.media;
                self.outbox = chat.pending;
                self.pending_reply = chat.reply;
            }
        }
        if let Some(pending) = &self.outbox {
            if pending.goal.sid != snapshot.sid
                || snapshot
                    .jobs
                    .iter()
                    .chain(&snapshot.events)
                    .any(|r| !r.request_id.is_empty() && r.request_id == pending.goal.request_id)
            {
                self.outbox = None;
            }
        }
    }

    pub fn sheet(&self) -> bool {
        self.page == Page::Detail && self.detail_from == Page::Home
    }

    pub fn current_question(&self) -> Option<usize> {
        let latest = self
            .data
            .events
            .iter()
            .find(|e| matches!(e.kind.as_str(), "user" | "assistant" | "error" | "result"))?;
        self.data
            .jobs
            .iter()
            .position(|j| j.waiting() && j.id == latest.job_id)
    }

    pub(super) fn enqueued(&mut self, goal: &SendGoal) {
        let refresh = self
            .outbox
            .as_ref()
            .is_some_and(|p| p.goal.request_id == goal.request_id);
        if !refresh && goal.retry.is_empty() {
            self.draft.clear();
            self.reply = None;
        }
        self.to_chat();
        self.history = 0;
        self.outbox = Some(Outbox {
            goal: goal.clone(),
            error: None,
        });
    }

    pub(super) fn ack(&mut self, id: String) -> Effect {
        self.stale = true;
        let Some(pending) = self.outbox.take() else {
            return Effect::Draw;
        };
        if pending.goal.sid != self.data.sid {
            return Effect::Draw;
        }
        let text = pending.goal.text;
        // Replaced atomically by the next timeline. Never concatenate snapshots.
        self.data.events.insert(
            0,
            Item {
                kind: "user".into(),
                text: text.clone(),
                job_id: id.clone(),
                request_id: pending.goal.request_id.clone(),
                ..Default::default()
            },
        );
        self.data.jobs.retain(|j| j.id != id);
        self.data.jobs.insert(
            0,
            Item {
                id,
                text,
                kind: "chat".into(),
                agent: true,
                summary: true,
                state: "queued".into(),
                request_id: pending.goal.request_id,
                ..Default::default()
            },
        );
        Effect::Draw
    }

    pub(super) fn start_reply(&mut self, item: Item) {
        self.begin_input(true);
        if self
            .pending_reply
            .as_ref()
            .is_some_and(|(saved, _)| saved == &item)
        {
            if let Some((_, prev)) = self.pending_reply.take() {
                self.draft = prev
            }
        }
        self.reply = Some(item)
    }

    pub(super) fn turn_key(&mut self, key: Key) -> Effect {
        if self.busy && !matches!(key, Key::Example(_)) {
            return self.warn("正在同步，请稍候");
        }
        let sid = self.data.sid.clone();
        match key {
            Key::Recover => {
                let Some(p) = &self.outbox else {
                    return Effect::Draw;
                };
                if p.error != Some(UNCERTAIN) || p.goal.sid != sid || p.goal.full != self.data.full
                {
                    return self.warn("请在任务列表核对原消息");
                }
                return Effect::Request(Request::Send(SendGoal {
                    reconcile: true,
                    ..p.goal.clone()
                }));
            }
            Key::EditFailed => {
                if !self.draft.text.is_empty() || self.draft.pending() || self.media.draft.is_some()
                {
                    return self.warn("已有新草稿，请先处理草稿");
                }
                if let Some(p) = &self.outbox {
                    if p.goal.sid != sid || p.error.is_none() || p.error == Some(UNCERTAIN) {
                        return Effect::Draw;
                    }
                    let goal = self.outbox.take().unwrap().goal;
                    if let Some(row) = goal.reply {
                        self.start_reply(row)
                    } else {
                        self.begin_input(false)
                    }
                    self.draft.set_text(goal.text);
                }
            }
            Key::Dismiss => {
                self.outbox = None;
                self.stale = true;
            }
            Key::Example(text)
                if self.page == Page::Home
                    && self.draft.text.is_empty()
                    && !self.draft.pending() =>
            {
                self.draft.set_text(text.into());
            }
            Key::Stop(i) | Key::Retry(i) | Key::Check(i) | Key::Photo(i) | Key::Answer(i) => {
                let Some(row) = self.data.jobs.get(i) else {
                    return Effect::Draw;
                };
                if sid.is_empty() || !row.agent {
                    return Effect::Draw;
                }
                let id = row.id.clone();
                match key {
                    Key::Stop(_) if row.active() => {
                        return Effect::Request(Request::Cancel(sid, id))
                    }
                    Key::Answer(_) if row.waiting() => {
                        return Effect::Request(Request::Question(sid, id))
                    }
                    Key::Check(_) if row.action == "check" => {
                        return Effect::Request(Request::Check(sid, id))
                    }
                    Key::Photo(_) => {
                        if let Some(photo) = row.photo_id() {
                            if self.page != Page::Home {
                                self.to_chat()
                            }
                            return Effect::Photo(photo);
                        }
                    }
                    Key::Retry(_) if row.retryable() && self.outbox.is_none() => {
                        if !self.data.full {
                            return self.warn("请在任务详情核对后重试");
                        }
                        let nonce = match request_id() {
                            Ok(v) => v,
                            Err(e) => return self.warn(e),
                        };
                        return Effect::Request(Request::Send(SendGoal {
                            retry: id,
                            request_id: nonce,
                            sid,
                            text: row.text.clone(),
                            full: true,
                            ..Default::default()
                        }));
                    }
                    _ => return self.warn("状态已变化，请刷新后再试"),
                }
            }
            _ => (),
        }
        Effect::Draw
    }
}
