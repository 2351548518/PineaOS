use super::*;
use std::process::{Command, Stdio};
use crate::{APP, PY};
const ERROR: &str = "工具未返回有效数据，请检查记录后再试";
fn flag(raw: &Raw, key: &str) -> bool {
    raw.node(key).is_some_and(|v| v.kind == 2)
}
fn page(raw: &Raw) -> Res<Screen> {
    let mut s = Screen {
        direct: flag(raw, "direct"),
        notice: raw.get("notice"),
        title: raw.get("title"),
        body: raw.get("body"),
        refresh: raw.get("refresh"),
        refresh_arg: raw.get("refresh_arg"),
        home: flag(raw, "home"),
        exit: flag(raw, "exit"),
        launch: raw.get("launch"),
        play: raw.get("play"),
        photo: raw.get("photo"),
        ..Screen::default()
    };
    if let Some(arr) = raw.node("rows").filter(|a| a.kind == 32) {
        let mut p = arr.child;
        while let Some(row) = unsafe { p.as_ref() } {
            if s.rows.len() >= 128 || row.kind != 64 {
                return Err(ERROR);
            }
            let action = Action {
                op: row.get("op"),
                label: row.get("label"),
                hint: row.get("hint"),
                arg: row.get("arg"),
                confirm: row.get("confirm"),
                input: row.get("input"),
                secret: flag(row, "secret"),
                danger: flag(row, "danger"),
                prefill: row.get("prefill"),
            };
            if action.arg.len() > 4096 || action.prefill.len() > 4096 || action.op.is_empty() {
                return Err(ERROR);
            }
            s.rows.push(action);
            p = row.next;
        }
    }
    Ok(s)
}
pub(super) fn process(api: &Api, c: Call) -> Res<Screen> {
    if !valid(&c.sid) || c.text.len() > 11500 || c.photo.len() > 1024 * 1024 {
        return Err("请核对会话和输入长度");
    }
    let call_op_is_photo_send = c.action.op.starts_with("send.");
    let request = if call_op_is_photo_send || c.action.op == "attach.send" {
        if !valid_hex(&c.request_id, 32) {
            return Err("附件标识无效，未提交");
        }
        format!(r#","request_id":"{}""#, c.request_id)
    } else {
        String::new()
    };
    let payload = format!(
        r#"{{"sid":"{}","op":{},"arg":{},"text":{},"confirmed":{},"photo":{}{request}}}"#,
        c.sid,
        quote(&c.action.op),
        quote(&c.action.arg),
        quote(&c.text),
        c.confirmed,
        quote(&c.photo)
    );
    // Isolation is intentional: these helpers own neither the display nor the touch socket.
    let mut child = Command::new(PY)
        .current_dir(APP)
        .args(["-IBu", "/maixapp/apps/minicpm_go/bridge54.py"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| ERROR)?;
    let result = (|| {
        child
            .stdin
            .take()
            .ok_or(ERROR)?
            .write_all(payload.as_bytes())
            .map_err(|_| ERROR)?;
        let mut buf = Vec::new();
        child
            .stdout
            .take()
            .ok_or(ERROR)?
            .take(2 * 1024 * 1024 + 1)
            .read_to_end(&mut buf)
            .map_err(|_| ERROR)?;
        if buf.len() > 2 * 1024 * 1024 {
            return Err(ERROR);
        }
        let (json, pixels) = buf.split_at(buf.iter().position(|&b| b == b'\n').ok_or(ERROR)?);
        let mut result = api.json(json, page)?;
        if call_op_is_photo_send && result.home && result.notice.is_empty() {
            result.notice = "已提交图片分析".into()
        }
        if matches!(pixels.len(), 230401 | 76801) {
            result.image = pixels[1..].to_vec()
        } else if pixels.len() != 1 || !result.photo.is_empty() {
            return Err(ERROR);
        }
        Ok(result)
    })();
    if result.is_err() {
        let _ = child.kill();
    }
    if !child.wait().is_ok_and(|s| s.success()) {
        return Err(ERROR);
    }
    result
}
pub(super) fn demo(c: Call) -> Screen {
    if c.action.op == "pet.settings" {
        let skin = c
            .action
            .arg
            .parse::<usize>()
            .ok()
            .filter(|&n| n < 6)
            .unwrap_or(4);
        return crate::layout::demo_pet_settings(skin);
    }
    if let Some(s) = crate::layout::demo_pet(&c.action) {
        return s;
    }
    let op = c.action.op.as_str();
    if matches!(op, "attach.image" | "attach.video" | "attach.file") {
        let (title, label, hint) = match op {
            "attach.image" => ("选择图片", "山谷日出.jpg", "图片 · 256 KB"),
            "attach.video" => ("选择视频", "樱花散步.mp4", "视频 · 6 帧采样"),
            _ => ("选择文件", "实验笔记.md", "文本 · 1 KB"),
        };
        let pick = Action {
            op: "attach.pick".into(),
            arg: format!("{}:demo", &op[7..]),
            label: label.into(),
            hint: hint.into(),
            ..Default::default()
        };
        return Screen {
            title: title.into(),
            refresh: op.into(),
            rows: vec![pick],
            ..Default::default()
        };
    }
    if op == "attach.send" || op.starts_with("send.") {
        return Screen {
            home: true,
            notice: "演示已完成".into(),
            ..Default::default()
        };
    }
    if c.action.op == "ws.sessions" {
        return crate::features::menu(
            "会话",
            "",
            &[
                ("home", "新的对话", ""),
                ("home", "松果实验室", "当前会话"),
                ("home", "整理值班记录", ""),
                ("home", "文档识别", ""),
            ],
        );
    }
    let mut s = crate::features::menu(
        "松果实验室",
        "演示数据 · 仅用于离屏验证",
        &[
            ("compose", "编辑目标", "在对话中打开草稿"),
            ("home", "返回对话", ""),
        ],
    );
    if c.action.op == "ws.files" {
        s.title = "工作区文件".into();
        s.rows[0] = Action {
            op: "ws.edit".into(),
            label: "编辑文件".into(),
            hint: "sum.txt".into(),
            input: "文件内容".into(),
            prefill: "210".into(),
            confirm: "确认更新示例文件？".into(),
            ..Action::default()
        };
    }
    s
}
#[test]
fn deserialize_actions() {
    let api = Api::open().unwrap();
    let view = api
        .json(
            br#"{"title":"ok","rows":[{"op":"ws.test","secret":true,"danger":false,"arg":"9"}]}"#,
            page,
        )
        .unwrap();
    assert!(view.rows[0].secret && !view.rows[0].danger && view.rows[0].arg == "9");
    assert!(api.json(br#"{"rows":[{}]}"#, page).is_err());
}
