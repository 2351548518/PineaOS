use super::*;
use crate::ime::Options;

impl Ui {
    fn input_options(&self) -> Options {
        let form = self.nav.form.as_ref();
        let op = form.map_or("", |a| a.op.as_str());
        let secret = form.is_some_and(|a| a.secret);
        let single = secret
            || self.reply.is_some()
            || matches!(
                op,
                "pet.question"
                    | "term.input"
                    | "ws.rename"
                    | "ws.new"
                    | "ws.fork"
                    | "ws.filename"
                    | "ws.rename_file"
                    | "ws.save_record"
                    | "ws.first"
                    | "ws.repeat"
                    | "ws.draw"
                    | "ws.search"
                    | "ws.find_file"
                    | "ws.files"
                    | "ws.records"
                    | "ws.reference"
                    | "ws.import_zip"
                    | "ws.template_title"
                    | "addon.ssh_add"
                    | "addon.m.alias"
            );
        let attachment = self.is_composer() && self.media.draft.is_some();
        let max_bytes = match op {
            _ if attachment || op == "lens.question" => 4096,
            "term.input" => 1023,
            "pet.question" => 384,
            "ws.rename" | "ws.new" | "ws.fork" => 90,
            "ws.filename" | "ws.rename_file" | "ws.save_record" | "ws.files" => 124,
            "ws.find_file" | "ws.records" => 128,
            "ws.reply" => 1000,
            _ if form.is_some() => 4096,
            _ if self.reply.is_some() => 1000,
            _ => 11500,
        };
        let prompt = if secret {
            "请输入私密内容"
        } else if attachment {
            "输入关于附件的问题，可留空"
        } else if op == "lens.question" {
            "想了解照片中的什么？"
        } else if op == "pet.question" {
            "仅保存问题，不读取屏幕，最多 96 字"
        } else if form.is_some() {
            "请输入内容"
        } else if self.ai {
            "想让 AI 在屏幕上做什么？"
        } else if self.reply.is_some() {
            "请输入回答"
        } else {
            "说说你希望完成的任务"
        };
        let submit = if self.sending || self.nav.loading {
            "提交中…"
        } else if attachment {
            "发送附件"
        } else if op == "pet.question" {
            "保存"
        } else if form.is_some() {
            "完成"
        } else {
            "发送"
        };
        Options {
            secret,
            allow_reveal: false,
            multiline: !single,
            max_bytes,
            bluetooth_paste: form.is_none() && !self.ai,
            prompt: prompt.into(),
            submit: submit.into(),
            ..Default::default()
        }
    }

    pub(super) fn input(&mut self, c: &mut Canvas) {
        let options = self.input_options();
        self.draft.draw(c, &options);
    }
}
