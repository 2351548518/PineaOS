//! One screen to choose a source, one live viewfinder and a local review.
//! The original shutter and send button never occupy the same hit region.
use super::*;
use crate::features::{
    media::{Pane, MODES},
    Action,
};
impl Ui {
    pub(super) fn draw_media(&mut self, c: &mut Canvas) -> bool {
        match self.nav.view.pane {
            Pane::Picker => self.picker(c),
            Pane::Lens => self.lens(c),
            _ => return false,
        }
        self.max = 0;
        self.scroll = 0;
        true
    }
    fn picker(&mut self, c: &mut Canvas) {
        let choices = [
            ("attach.image", "图片", "从相册选择图片", "attach.image"),
            ("attach.video", "视频", "取样画面，不含声音", "video"),
            ("attach.file", "文件", "本会话的文本文件", "ws.files"),
            ("attach.camera", "拍照", "实时取景，手动拍摄", "camera"),
        ];
        for (idx, (op, label, detail, icon)) in choices.into_iter().enumerate() {
            let x = 18 + (idx as i32 % 2) * 307;
            let y = 91 + (idx as i32 / 2) * 154;
            c.rect(x, y, 297, 144, 21, CARD);
            icons::tool(c, x + 41, y + 48, icon);
            c.text(x + 81, y + 48, label, 24, TEXT, 178);
            next(c, x + 268, y + 48);
            c.text(x + 23, y + 103, detail, 18, MUTE, 257);
            self.keys.push(((x, y, 297, 144), Key::Open(op)));
        }
        let note = if self.media.draft.is_some() {
            "选择新附件将替换原附件，返回可保留原件"
        } else {
            "一次选择一个附件，点发送才会上传"
        };
        c.center(320, 432, note, 18, TEAL, 593);
    }
    fn lens(&mut self, c: &mut Canvas) {
        let Some(lens) = &self.media.lens else { return };
        self.nav.view.rows.clear();
        let taken = !lens.jpeg.is_empty();
        let pixels = lens.preview();
        let ready = pixels.len() == 320 * 240 * 3;
        let pending = lens.live.as_ref().is_some_and(|v| v.captured());
        c.rect(16, 87, 336, 256, 15, DEEP);
        if ready {
            for (j, line) in pixels.chunks_exact(960).enumerate() {
                let k = ((95 + j) * 640 + 24) * 3;
                c.pixels[k..k + 960].copy_from_slice(line);
            }
        } else {
            c.center(
                184,
                216,
                lens.error.unwrap_or("正在打开镜头…"),
                18,
                CARD,
                309,
            );
        }
        let (status, color) = if taken {
            ("已拍照 · 尚未上传", TEAL)
        } else if pending {
            ("正在定格…", TEAL)
        } else if lens.error.is_some() {
            ("镜头已关闭", GOLD)
        } else {
            ("仅本机取景", TEAL)
        };
        c.circle(37, 368, 5, color);
        c.text(53, 368, status, 17, color, 283);
        if !taken {
            for (i, (_, name, model)) in MODES.iter().enumerate() {
                let top = 86 + i as i32 * 73;
                let active = i == lens.mode;
                c.rect(368, top, 255, 66, 16, if active { TINT } else { CARD });
                c.circle(393, top + 33, 10, if active { TEAL } else { LINE });
                c.circle(393, top + 33, 7, CARD);
                if active {
                    c.circle(393, top + 33, 5, TEAL)
                }
                c.text(
                    418,
                    top + 21,
                    name,
                    20,
                    if active { TEAL } else { TEXT },
                    190,
                );
                c.text(418, top + 47, model, 16, MUTE, 191);
                if !pending {
                    let index = self.nav.view.rows.len();
                    self.nav.view.rows.push(Action {
                        arg: i.to_string(),
                        ..Action::new("lens.mode")
                    });
                    self.keys.push(((368, top, 255, 66), Key::Row(index)));
                }
            }
            if lens.error.is_some() {
                self.button(
                    c,
                    (18, 391, 332, 66),
                    Key::Open("lens.retake"),
                    "重新打开镜头",
                    MINT,
                    CARD,
                    21,
                );
            } else {
                let enabled = ready && !pending;
                c.rect(18, 391, 332, 66, 24, if enabled { MINT } else { LINE });
                c.circle(137, 424, 16, CARD);
                c.circle(137, 424, 13, if enabled { TEAL } else { MUTE });
                c.circle(137, 424, 10, CARD);
                c.text(169, 424, "拍照", 23, if enabled { CARD } else { MUTE }, 132);
                if enabled {
                    self.keys
                        .push(((18, 391, 332, 66), Key::Open("lens.shutter")))
                }
            }
            c.center(495, 424, "拍摄后可核对和重拍", 17, MUTE, 251);
            return;
        }
        let (_, name, model) = MODES[lens.mode];
        c.rect(367, 87, 257, 256, 17, CARD);
        c.text(385, 118, name, 22, TEXT, 217);
        c.text(385, 152, model, 17, TEAL, 217);
        c.rect(384, 181, 222, 1, 0, LINE);
        let note = if lens.to_draft {
            "添加后回到消息，输入问题再发送。"
        } else if !lens.question.is_empty() {
            &lens.question
        } else {
            [
                "请描述这张照片的主要内容。",
                "请分析画面中的细节和关键信息。",
                "将文档解析为 Markdown。",
                "识别文字并核验结果。",
            ][lens.mode]
        };
        let rows = lines(note, 10);
        for (i, line) in rows.iter().take(4).enumerate() {
            let shown = if i == 3 && rows.len() > 4 {
                format!("{}…", line.chars().take(9).collect::<String>())
            } else {
                line.clone()
            };
            c.text(385, 209 + i as i32 * 31, &shown, 18, MUTE, 221)
        }
        let attach = lens.to_draft;
        let custom = !lens.question.is_empty();
        c.center(
            495,
            368,
            if attach {
                "暂存至当前草稿"
            } else {
                "发送至 MiniCPM"
            },
            16,
            MUTE,
            244,
        );
        self.button(
            c,
            (18, 391, 152, 66),
            Key::Open("lens.retake"),
            "重拍",
            CARD,
            TEXT,
            20,
        );
        if attach {
            self.button(
                c,
                (367, 391, 257, 66),
                Key::Open("lens.add"),
                "添加到消息",
                MINT,
                CARD,
                21,
            );
        } else {
            self.button(
                c,
                (181, 391, 171, 66),
                Key::Open("lens.edit"),
                if custom {
                    "修改提问"
                } else {
                    "自定义提问"
                },
                TINT,
                TEAL,
                19,
            );
            self.button(
                c,
                (367, 391, 257, 66),
                Key::Open("lens.send"),
                "发送分析",
                MINT,
                CARD,
                21,
            );
        }
    }
    pub(super) fn attachment_strip(&mut self, c: &mut Canvas) {
        let Some(item) = &self.media.draft else {
            return;
        };
        c.rect(18, 317, 604, 62, 18, CARD);
        icons::tool(c, 51, 348, item.icon());
        c.text(85, 336, &mono(&item.label, 23), 19, TEXT, 454);
        c.text(85, 361, item.caption(), 16, TEAL, 470);
        c.circle(588, 348, 20, BG);
        c.line(581, 341, 595, 355, 2, TEXT);
        c.line(595, 341, 581, 355, 2, TEXT);
        self.keys
            .push(((18, 317, 537, 62), Key::Open("attach.inspect")));
        self.keys
            .push(((555, 317, 67, 62), Key::Open("attach.remove")));
    }
}
