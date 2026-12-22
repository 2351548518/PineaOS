use super::*;
use crate::{
    Canvas,
    ui::Key,
    service::{Response, Snapshot},
};
fn fixture() -> Ui {
    let mut ui = Ui::new();
    ui.data.sid = "7".into();
    ui.media.demo = true;
    ui
}
fn tap(ui: &mut Ui, x: i32, y: i32) -> Effect {
    let mut c = Canvas::new();
    ui.draw(&mut c);
    let key = ui.tap_target(x, y, x, y).expect("missing touch target");
    ui.press(key, false)
}
fn pick(ui: &mut Ui, kind: &str) {
    let mut page = menu("选择文件", "", &[("attach.pick", "sample", "")]);
    page.refresh = format!("attach.{kind}");
    page.rows[0].arg = format!("{kind}:test");
    ui.finish_view(page);
    assert!(matches!(tap(ui, 127, 125), Effect::Draw));
}
fn req(e: Effect) -> Call {
    if let Effect::Request(Request::Tool(call)) = e {
        return call;
    }
    panic!("expected one tool call")
}
fn snap(ui: &mut Ui) {
    assert!(matches!(tap(ui, 158, 427), Effect::Draw));
    let lens = ui.media.lens.as_mut().unwrap();
    assert!(lens.tick());
    assert!(lens.live.is_none() && !lens.jpeg.is_empty());
}
#[test]
fn file_draft_is_bound_to_chat_and_never_runs_as_a_command() {
    let mut u = fixture();
    u.draft.set_text("打开相机".into());
    for (kind, x, y) in [("image", 115, 144), ("file", 115, 305), ("video", 460, 144)] {
        tap(&mut u, 44, 430);
        let q = req(tap(&mut u, x, y));
        assert_eq!(q.action.op, format!("attach.{kind}"));
        assert!(!q.confirmed && q.photo.is_empty());
        pick(&mut u, kind);
        assert_eq!(u.page, Page::Home);
        let q = req(tap(&mut u, 110, 350));
        assert_eq!(q.action.op, "attach.preview");
        assert!(!q.confirmed);
        assert_eq!(u.draft.text, "打开相机");
    }
    let q = req(tap(&mut u, 531, 425));
    assert_eq!(q.action.op, "attach.send");
    assert_eq!(q.action.arg, "video:test");
    assert_eq!(q.text, "打开相机");
    assert!(q.confirmed);
    let id = q.request_id.clone();
    assert_eq!(id.len(), 32);
    u.start(&Request::Tool(q));
    u.receive(Err("offline"));
    assert!(u.media.draft.is_some());
    assert_eq!(u.draft.text, "打开相机");
    assert_eq!(req(u.press(Key::Send, false)).request_id, id);
    u.draft.set_text("哪个季节".into());
    assert_ne!(req(u.press(Key::Send, false)).request_id, id);
    u.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "99".into(),
            ..Default::default()
        },
        false,
    )));
    assert!(u.media.draft.is_none() && u.draft.text.is_empty());
}
#[test]
fn manual_shutter_only_and_independent_question() {
    let mut u = fixture();
    u.draft.set_text("未发送的聊天草稿".into());
    tap(&mut u, 515, 33);
    tap(&mut u, 111, 197);
    let mut c = Canvas::new();
    for _ in 0..128 {
        assert!(!u.media.lens.as_mut().unwrap().tick());
        u.draw(&mut c);
        assert_eq!(u.nav.view.rows.len(), 4);
    }
    assert!(matches!(u.open("lens.send"), Effect::Draw));
    tap(&mut u, 463, 180);
    snap(&mut u);
    tap(&mut u, 246, 426);
    u.draft.set_text("这是什么".into());
    assert!(matches!(u.press(Key::Send, false), Effect::Draw));
    assert_eq!(u.page, Page::Feature);
    assert_eq!(u.draft.text, "未发送的聊天草稿");
    tap(&mut u, 91, 426);
    assert!(u.media.lens.as_ref().unwrap().jpeg.is_empty());
    snap(&mut u);
    let q = req(tap(&mut u, 515, 427));
    assert_eq!(q.action.op, "send.deep");
    assert!(q.confirmed);
    assert_eq!(q.text, "这是什么");
    assert_eq!(q.photo, "demo-only");
    assert_eq!(q.request_id.len(), 32);
    assert_eq!(req(u.open("lens.send")).request_id, q.request_id);
    u.receive(Ok(Response::Tool(Screen {
        home: true,
        notice: "已提交".into(),
        ..Default::default()
    })));
    assert_eq!(u.page, Page::Home);
    assert!(u.media.lens.is_none());
    assert_eq!(u.draft.text, "未发送的聊天草稿");
}
#[test]
fn photo_attachment_from_keyboard_returns_to_same_draft() {
    let mut u = fixture();
    u.draft.set_text("问这张图".into());
    tap(&mut u, 190, 430);
    tap(&mut u, 549, 34);
    tap(&mut u, 502, 318);
    snap(&mut u);
    assert!(matches!(tap(&mut u, 500, 423), Effect::Draw));
    assert_eq!(u.page, Page::Input);
    assert_eq!(u.draft.text, "问这张图");
    u.press(Key::Back, false);
    tap(&mut u, 240, 350);
    assert_eq!(u.nav.view.image.len(), 320 * 240 * 3);
    tap(&mut u, 421, 121);
    assert_eq!(u.page, Page::Home);
    let q = req(tap(&mut u, 500, 425));
    assert!(q.confirmed);
    assert_eq!(q.action.op, "send.fast");
    assert_eq!(q.text, "问这张图");
    u.start(&Request::Tool(q));
    u.receive(Ok(Response::Tool(Screen {
        home: true,
        notice: "已提交".into(),
        ..Default::default()
    })));
    assert!(u.media.draft.is_none() && u.draft.text.is_empty());
}
#[test]
fn cancel_remove_and_other_forms_cannot_emit_attachments() {
    let mut u = fixture();
    u.draft.set_text("保持文字".into());
    tap(&mut u, 44, 432);
    pick(&mut u, "image");
    tap(&mut u, 44, 432);
    tap(&mut u, 33, 36);
    assert_eq!(u.media.draft.as_ref().unwrap().kind, "image");
    u.begin_input(true);
    u.ai = true;
    assert!(!u.is_composer());
    u.press(Key::Back, false);
    tap(&mut u, 589, 350);
    assert!(u.media.draft.is_none());
    assert_eq!(u.draft.text, "保持文字");
    tap(&mut u, 44, 432);
    tap(&mut u, 510, 309);
    u.press(Key::Back, false);
    assert!(u.media.lens.is_none() && u.media.draft.is_none());
    u.press(Key::Back, false);
    assert_eq!(u.page, Page::Home)
}
