//! Chat attachments stay local until the explicit send tap. A camera tool
//! has its own question so it can never consume the user's unrelated draft.
use super::{Action, Call, Effect, Page, Request, Screen, Ui};
use crate::camera::LiveCamera;

#[derive(Debug, Default, PartialEq, Eq)]
pub enum Pane {
    #[default]
    Other,
    Picker,
    Lens,
}

pub const MODES: [(&str, &str, &str); 4] = [
    ("fast", "快速问答", "MiniCPM-V · 1B"),
    ("deep", "深度分析", "MiniCPM-V · 35B"),
    ("ocr", "文档解析", "OCR · Markdown"),
    ("verify", "文字核验", "OCR + Jev"),
];

// The stamp belongs to the selected file or frozen exposure. Retaking or
// replacing it creates a new identity even when the question is unchanged.
#[derive(Default)]
struct Stamp {
    text: String,
    id: String,
}
impl Stamp {
    fn id(&mut self, text: &str) -> crate::service::Res<String> {
        if self.id.is_empty() || self.text != text {
            self.id = crate::service::request_id()?;
            self.text = text.into();
        }
        Ok(self.id.clone())
    }
}
pub struct Attachment {
    stamp: Stamp,
    pub sid: String,
    pub label: String,
    pub kind: String,
    pub token: String,
    pub jpeg: String,
    pub thumbnail: Vec<u8>,
}
impl Attachment {
    pub fn caption(&self) -> &'static str {
        match self.kind.as_str() {
            "video" => "发送视频采样画面，不含声音",
            "file" => "发送文本，原文保留在会话中",
            "image" => "随消息发送这张图片",
            _ => "随消息发送这张照片",
        }
    }
    pub fn icon(&self) -> &'static str {
        match self.kind.as_str() {
            "video" => "video",
            "file" => "ws.files",
            "image" => "attach.image",
            _ => "camera",
        }
    }
}
#[derive(Default)]
pub struct Media {
    pub draft: Option<Attachment>,
    pub from_input: bool,
    pub lens: Option<Lens>,
    pub demo: bool,
    pub submitting: bool,
}
#[derive(Default)]
pub struct Lens {
    stamp: Stamp,
    pub live: Option<LiveCamera>,
    pub error: Option<&'static str>,
    pub mode: usize,
    pub frozen: Vec<u8>,
    pub jpeg: String,
    pub question: String,
    pub to_draft: bool,
}
impl Lens {
    pub fn preview(&self) -> &[u8] {
        if let Some(cam) = &self.live {
            cam.pixels()
        } else {
            &self.frozen
        }
    }
    fn start(&mut self, demo: bool) {
        self.live = None;
        self.stamp = Stamp::default();
        self.jpeg.clear();
        self.frozen.clear();
        self.error = None;
        match LiveCamera::start(demo) {
            Ok(cam) => self.live = Some(cam),
            Err(e) => self.error = Some(e),
        }
    }
    pub fn tick(&mut self) -> bool {
        let Some(cam) = self.live.as_mut() else {
            return false;
        };
        match cam.tick() {
            Err(e) => {
                self.live = None;
                self.error = Some(e);
                true
            }
            Ok(changed) => {
                if let Some(jpeg) = cam.take_photo() {
                    if cam.pixels().len() == 320 * 240 * 3
                        && (1..=1024 * 1024).contains(&jpeg.len())
                    {
                        self.frozen = cam.pixels().to_vec();
                        self.jpeg = jpeg;
                    } else {
                        self.error = Some("拍摄失败，请重新取景")
                    }
                    self.live = None;
                    return true;
                }
                changed
            }
        }
    }
}
impl Ui {
    pub fn is_composer(&self) -> bool {
        self.page == Page::Home
            || (self.page == Page::Input
                && self.nav.form.is_none()
                && !self.ai
                && !self.composed
                && self.reply.is_none()
                && !self.temporary_input())
    }
    fn add_media(&mut self, item: Attachment) -> Effect {
        let editing = self.media.from_input;
        self.to_chat();
        self.media.draft = Some(item);
        self.history = 0;
        if editing {
            self.begin_input(false);
        }
        Effect::Draw
    }
    pub fn send_attachment(&mut self) -> Effect {
        if self.busy || self.draft.pending() {
            return self.warn("请先完成输入或等待同步");
        }
        let Some(item) = self.media.draft.as_mut() else {
            return Effect::Draw;
        };
        if item.sid != self.data.sid || item.sid.is_empty() {
            self.media.draft = None;
            return self.warn("会话已切换，请重新选择附件");
        }
        let text = self.draft.text.trim();
        if text.len() > 4096 {
            return self.warn("问题太长，请精简后再发送");
        }
        let mut action = Action::new("attach.send");
        if !item.jpeg.is_empty() {
            action.op = format!("send.{}", item.kind)
        } else {
            action.arg = item.token.clone();
        }
        let request_id = match item.stamp.id(text) {
            Ok(v) => v,
            Err(e) => return self.warn(e),
        };
        self.media.submitting = true;
        Effect::Request(Request::Tool(Call {
            sid: item.sid.clone(),
            action,
            text: text.into(),
            confirmed: true,
            photo: item.jpeg.clone(),
            request_id,
        }))
    }
    pub fn media_action(&mut self, a: Action, text: String) -> Effect {
        let op = a.op.as_str();
        match op {
            "attachments" if self.is_composer() => {
                self.media.from_input = self.page == Page::Input;
                self.push_view(Screen {
                    pane: Pane::Picker,
                    title: if self.media.draft.is_some() {
                        "更换附件"
                    } else {
                        "添加附件"
                    }
                    .into(),
                    ..Screen::default()
                });
            }
            "attach.remove" if self.is_composer() => {
                self.media.draft = None;
            }
            "attach.inspect" if self.is_composer() => {
                if let Some(a) = &self.media.draft {
                    if !a.token.is_empty() && a.sid == self.data.sid {
                        return self.dispatch(
                            Action {
                                arg: a.token.clone(),
                                ..Action::new("attach.preview")
                            },
                            String::new(),
                            false,
                        );
                    }
                    if !a.jpeg.is_empty() && a.thumbnail.len() == 320 * 240 * 3 {
                        self.push_view(Screen {
                            title: "照片预览".into(),
                            body: "仅本机草稿，尚未上传".into(),
                            image: a.thumbnail.clone(),
                            rows: vec![Action {
                                label: "返回当前消息".into(),
                                ..Action::new("attach.close")
                            }],
                            ..Screen::default()
                        });
                    }
                }
            }
            "attach.close" if self.page == Page::Feature => return self.pop_view(),
            "attach.pick"
                if self.page == Page::Feature && self.nav.view.refresh == "attach.preview" =>
            {
                return self.pop_view()
            }
            "attach.pick" if self.page == Page::Feature => {
                let kind = a.arg.split(':').next().unwrap_or("");
                if !matches!(kind, "file" | "image" | "video")
                    || self.data.sid.is_empty()
                    || self.nav.view.refresh != format!("attach.{kind}")
                {
                    return self.warn("附件列表已变化，请重新选择");
                }
                return self.add_media(Attachment {
                    sid: self.data.sid.clone(),
                    label: a.label,
                    kind: kind.into(),
                    token: a.arg,
                    jpeg: String::new(),
                    thumbnail: Vec::new(),
                    stamp: Stamp::default(),
                });
            }
            "camera" | "attach.camera" => {
                if self.data.sid.is_empty() {
                    return self.warn("正在连接会话，请稍候");
                }
                let mut lens = Lens {
                    to_draft: op == "attach.camera",
                    ..Lens::default()
                };
                lens.start(self.media.demo);
                self.media.lens = Some(lens);
                self.push_view(Screen {
                    pane: Pane::Lens,
                    title: if op == "camera" {
                        "拍照分析"
                    } else {
                        "拍照"
                    }
                    .into(),
                    ..Screen::default()
                });
            }
            _ if self.nav.view.pane == Pane::Lens && self.page == Page::Feature => {
                let Some(lens) = self.media.lens.as_mut() else {
                    return Effect::Draw;
                };
                let taken = !lens.jpeg.is_empty();
                match op {
                    "lens.mode" => {
                        if let Ok(n) = a.arg.parse::<usize>() {
                            if n < MODES.len() && !taken {
                                lens.mode = n
                            }
                        }
                    }
                    "lens.shutter" if !taken => {
                        if let Some(cam) = lens.live.as_mut() {
                            if cam.pixels().is_empty() || cam.captured() {
                                return Effect::Draw;
                            }
                            if let Err(e) = cam.shutter() {
                                lens.error = Some(e);
                                lens.live = None;
                            }
                        }
                    }
                    "lens.retake" if taken || lens.error.is_some() => lens.start(self.media.demo),
                    "lens.edit" if taken => {
                        let prefill = lens.question.clone();
                        self.edit_action(Action {
                            input: "关于照片的问题".into(),
                            prefill,
                            ..Action::new("lens.question")
                        });
                    }
                    "lens.question" if taken => lens.question = text.trim().into(),
                    "lens.add" if taken && lens.to_draft => {
                        let (mode, label, _) = MODES[lens.mode];
                        let item = Attachment {
                            sid: self.data.sid.clone(),
                            label: format!("刚拍的照片 · {label}"),
                            kind: mode.into(),
                            token: String::new(),
                            jpeg: std::mem::take(&mut lens.jpeg),
                            thumbnail: std::mem::take(&mut lens.frozen),
                            stamp: Stamp::default(),
                        };
                        return self.add_media(item);
                    }
                    "lens.send" if taken && !lens.to_draft && !self.busy => {
                        let request_id = match lens.stamp.id(&lens.question) {
                            Ok(v) => v,
                            Err(e) => return self.warn(e),
                        };
                        return Effect::Request(Request::Tool(Call {
                            sid: self.data.sid.clone(),
                            action: Action::new(&format!("send.{}", MODES[lens.mode].0)),
                            text: lens.question.clone(),
                            confirmed: true,
                            photo: lens.jpeg.clone(),
                            request_id,
                        }));
                    }
                    _ => (),
                }
            }
            _ => (),
        }
        Effect::Draw
    }
}
