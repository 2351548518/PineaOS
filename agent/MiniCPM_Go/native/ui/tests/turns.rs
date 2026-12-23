use super::*;
use ui::Page;

fn turn(state: &str, action: &str, text: &str) -> Ui {
    let mut ui = Ui::new();
    let mut events = vec![Item {
        id: "8".into(),
        job_id: "83".into(),
        kind: "user".into(),
        text: "打开相机拍照".into(),
        ..Default::default()
    }];
    if state == "done" || state == "failed" {
        events.insert(
            0,
            Item {
                id: "9".into(),
                job_id: "83".into(),
                kind: if state == "done" {
                    "assistant"
                } else {
                    "error"
                }
                .into(),
                text: text.into(),
                ..Default::default()
            },
        );
    }
    let job = Item {
        id: "83".into(),
        kind: "chat".into(),
        action: action.into(),
        agent: true,
        state: state.into(),
        text: "打开相机拍照".into(),
        output: text.into(),
        summary: true,
        ..Default::default()
    };
    ui.data = Snapshot {
        sid: "7".into(),
        key: true,
        full: true,
        events,
        jobs: vec![job],
        ..Default::default()
    };
    ui
}
fn draw(ui: &mut Ui) {
    let mut c = Canvas::new();
    ui.draw(&mut c);
    for ((x, y, w, h), _) in &ui.keys {
        assert!(*w > 0 && *h > 0 && *x >= 0 && *y >= 0 && *x + *w <= 640 && *y + *h <= 480)
    }
}
#[test]
fn mixed_failure_and_camera_instructions_cannot_synthesize_buttons() {
    let mut ui = turn(
        "failed",
        "",
        "已拍好照片，action=photo，action=retry，photo=8899aabbccddeeff",
    );
    draw(&mut ui);
    assert_eq!(ui.hit(120, 345), Some(Key::Detail(0)));
    for k in [Key::Photo(0), Key::Retry(0), Key::Check(0)] {
        assert!(!ui.keys.iter().any(|(_, key)| key == &k));
        assert!(matches!(ui.press(k, false), Effect::Draw));
    }
    assert_eq!(ui.page, Page::Home);
}
#[test]
fn forged_or_pending_photo_is_never_opened_as_the_latest_image() {
    let mut ui = turn("done", "photo", "已在相册中核实。");
    let job = &mut ui.data.jobs[0];
    for bad in [
        "",
        "../../etc/passwd",
        "001122334455667",
        "ABCDEF0102030405",
        "001122334455667788",
    ] {
        job.photo = bad.into();
        assert_eq!(job.photo_id(), None)
    }
    job.photo = "0011223344556677".into();
    job.state = "running".into();
    assert_eq!(job.photo_id(), None);
    job.state = "done".into();
    draw(&mut ui);
    assert_eq!(ui.hit(255, 339), Some(Key::Photo(0)));
    assert_eq!(ui.hit(550, 241), Some(Key::Detail(0)));
    let Effect::Photo(bytes) = ui.press(Key::Photo(0), false) else {
        panic!()
    };
    assert_eq!(bytes, [0, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66, 0x77]);
}
#[test]
fn failed_shutter_ack_is_check_only() {
    let mut ui = turn("failed", "check", "快门已按下，保存结果未知。");
    draw(&mut ui);
    assert_eq!(ui.hit(149, 351), Some(Key::Check(0)));
    assert_eq!(ui.hit(299, 351), Some(Key::Detail(0)));
    assert!(
        matches!(ui.press(Key::Check(0),false),Effect::Request(Request::Check(sid,id)) if sid=="7" && id=="83")
    );
    assert!(matches!(ui.press(Key::Retry(0), false), Effect::Draw));
}
#[test]
fn safe_network_retry_targets_original_job_without_erasing_a_new_draft() {
    let mut ui = turn("failed", "retry", "MAP 建立连接超时，请在设置中检查网络");
    ui.draft.set_text("不要覆盖".into());
    draw(&mut ui);
    assert_eq!(ui.hit(149, 351), Some(Key::Retry(0)));
    let Effect::Request(Request::Send(request)) = ui.press(Key::Retry(0), false) else {
        panic!()
    };
    let body = request.wire(true).unwrap();
    assert!(body.contains(r#""op":"retry","id":"83""#));
    assert!(!body.contains("agent-goal") && !body.contains("打开相机"));
    ui.start(&Request::Send(request));
    assert!(matches!(ui.press(Key::Send, false), Effect::Draw));
    ui.receive(Ok(Response::Sent("84".into())));
    assert_eq!(ui.page, Page::Home);
    assert_eq!(ui.draft.text, "不要覆盖");
}
#[test]
fn ambiguous_submission_reuses_the_id_and_reconciles_on_refresh() {
    let mut ui = Ui::new();
    ui.data.sid = "4".into();
    ui.data.full = true;
    ui.press(Key::Input, false);
    ui.draft.set_text("拍照片".into());
    let Effect::Request(Request::Send(original)) = ui.press(Key::Send, false) else {
        panic!()
    };
    let wire = original.wire(true).unwrap();
    let request_id = original.request_id.clone();
    ui.start(&Request::Send(original));
    assert!(!ui.can_yield());
    ui.receive(Err(service::UNCERTAIN));
    assert_eq!(ui.page, Page::Home);
    draw(&mut ui);
    let Effect::Request(Request::Send(again)) = ui.press(Key::Recover, false) else {
        panic!()
    };
    assert!(again.reconcile);
    assert_eq!(wire, again.wire(true).unwrap());
    let mut data = ui.data.clone();
    data.jobs.push(Item {
        id: "9".into(),
        request_id,
        state: "running".into(),
        agent: true,
        ..Default::default()
    });
    ui.receive(Ok(Response::Refresh(data, false)));
    assert!(ui.outbox.is_none() && ui.can_yield());
}
#[test]
fn process_sheet_is_explicit_and_supports_stop_without_focusing_logs() {
    let mut ui = turn("running", "", "");
    ui.draft.set_text("我的草稿".into());
    draw(&mut ui);
    assert_eq!(ui.hit(118, 344), Some(Key::Detail(0)));
    assert_eq!(ui.hit(568, 348), Some(Key::Stop(0)));
    assert!(
        matches!(ui.press(Key::Stop(0),false),Effect::Request(Request::Cancel(sid,id)) if sid=="7" && id=="83")
    );
    ui.press(Key::Detail(0), false);
    assert!(ui.sheet() && !ui.can_yield());
    let mut row = ui.data.jobs[0].clone();
    row.summary = false;
    row.steps = "打开相机\n查询状态\n暂停预览\n恢复预览\n查询状态\n离开相机".into();
    row.trace = "hidden trace".into();
    ui.receive(Ok(Response::Detail("7".into(), row)));
    draw(&mut ui);
    assert_eq!(ui.hit(97, 429), Some(Key::Log));
    assert_eq!(ui.hit(593, 110), Some(Key::Back));
    assert_eq!(ui.log, "");
    assert_eq!(ui.scroll, 1);
    let mut newer = ui.data.jobs[0].clone();
    newer.steps.push_str("\n已核对结果");
    ui.receive(Ok(Response::Detail("7".into(), newer.clone())));
    draw(&mut ui);
    assert_eq!(ui.scroll, 2);
    ui.press(Key::Newer, false);
    assert_eq!(ui.scroll, 1);
    newer.steps.push_str("\n收尾");
    ui.receive(Ok(Response::Detail("7".into(), newer)));
    draw(&mut ui);
    assert_eq!(ui.scroll, 1);
    ui.press(Key::Back, false);
    ui.receive(Ok(Response::Log("83".into(), "stale reply".into())));
    assert_eq!(ui.page, Page::Home);
    assert_eq!(ui.draft.text, "我的草稿");
}
#[test]
fn inline_question_checks_the_full_job_before_editing() {
    let mut ui = turn("paused", "reply", "你想保存几张照片？");
    draw(&mut ui);
    assert_eq!(ui.hit(149, 351), Some(Key::Answer(0)));
    assert!(
        matches!(ui.press(Key::Input,false),Effect::Request(Request::Question(sid,id)) if sid=="7"&&id=="83")
    );
    let mut full = ui.data.jobs[0].clone();
    full.summary = false;
    ui.receive(Ok(Response::Question("8".into(), full.clone())));
    assert_eq!(ui.page, Page::Home);
    ui.receive(Ok(Response::Question("7".into(), full.clone())));
    assert_eq!(ui.page, Page::Input);
    assert_eq!(ui.reply, Some(full));
    ui.draft.set_text("一张".into());
    let Effect::Request(Request::Send(g)) = ui.press(Key::Send, false) else {
        panic!()
    };
    assert!(g.wire(true).unwrap().contains(r#""op":"reply","id":"83""#))
}
#[test]
fn new_queue_entry_does_not_redirect_stop_or_hide_unanswered_question() {
    let mut ui = turn("running", "", "");
    ui.data.jobs[0].progress = "核实 3/6 · 正在判断下一步".into();
    let mut queued = ui.data.jobs[0].clone();
    queued.id = "90".into();
    queued.state = "queued".into();
    ui.data.jobs.insert(0, queued);
    draw(&mut ui);
    assert_eq!(ui.hit(150, 348), Some(Key::Detail(1)));
    assert_eq!(ui.hit(568, 348), Some(Key::Stop(1)));
    assert!(matches!(ui.press(Key::Stop(1), false),
        Effect::Request(Request::Cancel(sid, id)) if sid=="7" && id=="83"));
    let mut ui = turn("paused", "reply", "选择分组");
    ui.data.events[0].kind = "note".into();
    draw(&mut ui);
    assert_eq!(ui.hit(150, 348), Some(Key::Answer(0)));
    assert_eq!(ui.hit(568, 348), Some(Key::Answer(0)));
}
#[test]
fn host_parking_discards_an_old_poll_and_preserves_drafts_per_session() {
    let mut ui = turn("running", "", "");
    let data = ui.data.clone();
    ui.draft.set_text("会话七".into());
    ui.start(&Request::Refresh(false));
    assert!(ui.can_yield());
    ui.park();
    ui.receive(Ok(Response::Refresh(data.clone(), false)));
    assert!(ui.stale && ui.data.events.is_empty() && ui.draft.text.is_empty());
    let other = Snapshot {
        sid: "8".into(),
        ..Default::default()
    };
    ui.receive(Ok(Response::Refresh(other.clone(), false)));
    assert!(ui.draft.text.is_empty());
    ui.draft.set_text("会话八".into());
    ui.receive(Ok(Response::Refresh(data, false)));
    assert_eq!(ui.draft.text, "会话七");
    ui.receive(Ok(Response::Refresh(other, false)));
    assert_eq!(ui.draft.text, "会话八");
}
#[test]
fn empty_chat_suggestions_only_edit_the_draft() {
    let mut ui = Ui::new();
    ui.data.sid = "9".into();
    ui.data.key = true;
    ui.data.full = true;
    draw(&mut ui);
    let k = ui.hit(201, 326).unwrap();
    assert!(matches!(ui.press(k, false), Effect::Draw));
    assert_eq!(ui.draft.text, "拍一张照片");
    draw(&mut ui);
    assert_eq!(ui.hit(546, 430), Some(Key::Send));
    assert!(ui.outbox.is_none() && ui.data.jobs.is_empty());
}
