use super::*;
use service::{Item, SendGoal, Snapshot, Response};
mod turns;

#[test]
fn tool_stack_stays_in_one_window() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.data.sid = "4".into();
    ui.draft.text = "消息草稿".into();
    ui.press(Key::Open("tools"), false);
    ui.draw(&mut c);
    assert_eq!(ui.max, 2);
    assert_eq!(ui.hit(60, 303), Some(Key::Open("ws.files")));
    let Effect::Request(Request::Tool(req)) = ui.press(Key::Open("ws.files"), false) else {
        panic!()
    };
    assert_eq!(req.action.op, "ws.files");
    let mut page = features::menu("工作区文件", "", &[("ws.test", "修改", "")]);
    page.rows[0].input = "内容".into();
    page.rows[0].confirm = "提交？".into();
    ui.receive(Ok(Response::Tool(page)));
    ui.press(Key::Row(0), false);
    assert_eq!(ui.page, ui::Page::Input);
    ui.draft.text = "两行\n内容".into();
    ui.press(Key::Send, false);
    ui.draw(&mut c);
    assert_eq!(ui.draft.text, "消息草稿");
    assert!(ui.nav.review.is_some());
    let Effect::Request(Request::Tool(req)) = ui.press(Key::Approve, false) else {
        panic!()
    };
    assert!(req.confirmed);
    assert_eq!(req.text, "两行\n内容");
    assert!(matches!(ui.press(Key::Approve, false), Effect::Draw));
    for page in [ui::Page::Feature, ui::Page::Home] {
        ui.press(Key::Back, false);
        assert_eq!(ui.page, page)
    }
}

#[test]
fn typed_commands_and_external_drafts_are_distinct() {
    let mut ui = Ui::new();
    ui.data.sid = "1".into();
    ui.data.full = true;
    ui.press(Key::Input, false);
    ui.draft.text = "记住测试".into();
    let Effect::Request(Request::Tool(req)) = ui.press(Key::Send, false) else {
        panic!()
    };
    assert_eq!(req.action.op, "ws.command");
    assert!(!req.confirmed);
    let a = features::Action {
        arg: "记住测试".into(),
        ..features::Action::new("compose")
    };
    ui.dispatch(a, String::new(), false);
    ui.press(Key::Send, false);
    assert_eq!(ui.page, ui::Page::Confirm);
}

#[test]
fn tool_pages_secret_fields_and_rgb() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    for size in [76800, 230400, 0] {
        let mut s = features::menu("样例", "第一行\n第二行", &[("ws.item", "打开", "提示"); 9]);
        s.image = vec![111; size];
        ui.finish_view(s);
        ui.draw(&mut c);
        assert!(ui.max >= 1);
        for _ in 0..ui.max {
            ui.press(Key::Older, false);
            ui.draw(&mut c)
        }
        assert!(ui.keys.iter().any(|(_, k)| k == &Key::Row(8)));
    }
    ui.edit_action(features::Action {
        input: "密文".into(),
        secret: true,
        ..features::Action::new("term.input")
    });
    ui.draft.text = " 79 ".into();
    ui.draw(&mut c);
    assert_eq!(ui.hit(538, 164), None);
    let Effect::Write(line) = ui.press(Key::Send, false) else {
        panic!()
    };
    assert_eq!(line, " 79 ");
    assert!(ui.draft.text.is_empty());
}

#[test]
fn all_benchmark_goals_are_forwarded_verbatim_without_keyword_handoff() {
    let goals = include_str!("tests/goals.txt");
    assert_eq!(goals.lines().count(), 54);
    for goal in goals.lines() {
        let mut page = Ui::new();
        page.data = Snapshot {
            sid: "1".into(),
            full: true,
            key: true,
            ..Snapshot::default()
        };
        page.press(Key::Input, false);
        page.draft.text = goal.to_string();
        let Effect::Request(Request::Send(request)) = page.press(Key::Send, false) else {
            panic!("not sent through the agent: {goal}")
        };
        assert!(request
            .wire(true)
            .unwrap()
            .contains(&format!("agent-goal {goal}")));
        page.start(&Request::Send(request));
        assert!(matches!(
            page.receive(Ok(Response::Sent("17".into()))),
            Effect::Draw
        ));
        assert_eq!(page.page, ui::Page::Home);
        assert_eq!(page.data.events[0].text, goal);
    }
}

#[test]
fn board_font_and_keyboard() {
    assert!(font::init().is_some());
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    c.raster = Some(font::raster);
    ui.draw(&mut c);
    assert_eq!(ui.hit(500, 430), Some(Key::Open("voice")));
    ui.press(Key::Input, false);
    ui.draw(&mut c);
    assert!(ui.draft.lang == ime::Lang::Pinyin9);
    for (x, y) in [(50, 431), (103, 226), (540, 226), (282, 431)] {
        let tap = ui.tap_target(x, y, x, y).expect("IME hit missing");
        assert!(matches!(ui.press(tap, false), Effect::Draw));
        ui.draw(&mut c);
    }
    assert!(ui.draft.lang == ime::Lang::Pinyin26);
    assert_eq!(ui.draft.text, "我");
    ui.ime_key(ime::Key::Backspace);
    ui.ime_key(ime::Key::Switch(ime::Lang::English));
    ui.ime_key(ime::Key::Char('a'));
    ui.draw(&mut c);
    assert_eq!(ui.draft.text, "a");
    assert!(matches!(
        ui.tap_target(535, 435, 534, 434),
        Some(Key::ImeTap(..))
    ));
    assert!(ui.tap_target(535, 435, 282, 431).is_none());
    assert!(c.pixels.iter().any(|&b| b < 40));
}

#[test]
fn ime_draft_survives_nested_form_with_utf8_cursor_and_uncommitted_pinyin() {
    use ime::Key as K;
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    assert!(!ui.accepts_hardware_keys());
    ui.press(Key::Input, false);
    ui.draw(&mut c);
    assert!(ui.accepts_hardware_keys());
    ui.draft.set_text("A猫\n🌱B".to_owned());
    ui.press(Key::Cursor(-2), false);
    ui.draw(&mut c); // set_text invalidates the previous keyboard hit map.
    assert_eq!(ui.draft.sides(), ("A猫\n", "🌱B"));
    for (x, y) in [(398, 361), (398, 294)] {
        let tap = ui.tap_target(x, y, x, y).unwrap();
        ui.press(tap, false);
        ui.draw(&mut c);
    }
    assert!(ui.draft.pending());
    assert!(matches!(ui.ime_key(K::Submit), Effect::Draw));
    assert_eq!(ui.page, ui::Page::Input);
    assert!(ui.notice.contains("候选"));
    ui.edit_action(features::Action {
        input: "新名称".into(),
        prefill: "原名".into(),
        ..features::Action::new("ws.rename")
    });
    ui.draw(&mut c);
    assert_eq!(ui.draft.sides(), ("原名", ""));
    assert!(!ui.draft.pending());
    ui.ime_key(K::Cancel);
    ui.draw(&mut c);
    assert!(ui.draft.pending());
    ui.ime_key(K::Enter);
    assert_eq!(ui.draft.sides(), ("A猫\n我", "🌱B"));
    ui.ime_key(K::Enter);
    ui.ime_key(K::Right);
    ui.ime_key(K::Switch(ime::Lang::English));
    ui.ime_key(K::Char('x'));
    assert_eq!(ui.draft.sides(), ("A猫\n我\n🌱x", "B"));
    ui.ime_key(K::Backspace);
    ui.ime_key(K::Delete);
    assert_eq!(ui.draft.sides(), ("A猫\n我\n🌱", ""));
    ui.busy = true;
    assert!(!ui.accepts_hardware_keys());
    ui.busy = false;
    ui.nav.loading = true;
    assert!(!ui.accepts_hardware_keys());
    ui.nav.loading = false;
    ui.sending = true;
    assert!(!ui.accepts_hardware_keys());
    ui.sending = false;
    ui.ime_key(K::Cancel);
    assert_eq!(ui.page, ui::Page::Home);
    assert!(!ui.accepts_hardware_keys());
}

#[test]
fn ime_terminal_masks_secrets_and_never_bypasses_line_limits() {
    use ime::Key as K;
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    assert!(font::init().is_some());
    c.raster = Some(font::raster);
    ui.draft.set_text("未提交的聊天".into());
    ui.edit_action(features::Action {
        input: "私密输入".into(),
        secret: true,
        ..features::Action::new("term.input")
    });
    ui.draft.set_text("abc".into());
    ui.draw(&mut c);
    assert_eq!(ui.draft.lang, ime::Lang::English);
    let masked = c.pixels.clone();
    ui.ime_key(K::ToggleVisibility);
    ui.ime_key(K::Switch(ime::Lang::Pinyin9));
    assert!(!ui.draft.revealed());
    assert_eq!(ui.draft.lang, ime::Lang::English);
    ui.draft.set_text(" 猫 ".into());
    ui.draw(&mut c);
    assert!(masked == c.pixels);
    let Effect::Write(text) = ui.ime_key(K::Submit) else {
        panic!("terminal did not submit")
    };
    assert_eq!(text, " 猫 ");
    assert_eq!(ui.draft.text, "未提交的聊天");
    ui.edit_action(features::Action {
        input: "终端输入".into(),
        ..features::Action::new("term.input")
    });
    ui.draw(&mut c);
    assert_eq!(ui.draft.lang, ime::Lang::English);
    ui.draft.set_text("a".repeat(1022));
    ui.ime_key(K::Char('猫'));
    assert!(ui.notice.contains("上限"));
    assert_eq!(ui.draft.text.len(), 1022);
    ui.ime_key(K::Char('b'));
    assert_eq!(ui.draft.text.len(), 1023);
    ui.draft.set_text("a\nb".into());
    assert!(matches!(ui.ime_key(K::Submit), Effect::Draw));
    assert!(ui.nav.form.is_some());
    ui.ime_key(K::Cancel);
    assert_eq!(ui.draft.text, "未提交的聊天");
}

#[test]
fn input_identity_and_approval() {
    let mut ui = Ui::new();
    ui.data.sid = "4".into();
    ui.press(Key::Input, false);
    ui.draft.text = "写一段代码求和".into();
    ui.press(Key::Send, false);
    assert_eq!(ui.page, ui::Page::Confirm);
    ui.draft.text = "改写".into();
    assert!(matches!(ui.press(Key::Confirm, false), Effect::Draw));
    ui.press(Key::Send, false);
    let Effect::Request(Request::Send(goal)) = ui.press(Key::Confirm, false) else {
        panic!()
    };
    assert!(goal.wire(true).is_err());
    assert!(goal.wire(false).unwrap().contains("agent-goal 改写"));
    ui.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "9".into(),
            ..Snapshot::default()
        },
        false,
    )));
    assert!(ui.draft.text.is_empty());
    assert_eq!(ui.page, ui::Page::Home);
}

#[test]
fn task_question_cannot_create_a_new_goal() {
    let item = Item {
        id: "5".into(),
        state: "paused".into(),
        agent: true,
        output: "继续任务 5 你的回答".into(),
        ..Item::default()
    };
    let mut g = SendGoal {
        sid: "4".into(),
        text: "7\"abc\n".into(),
        reply: Some(item),
        full: true,
        request_id: service::request_id().unwrap(),
        ..Default::default()
    };
    let body = g.wire(true).unwrap();
    assert!(body.contains(r#""op":"reply""#) && body.contains("7\\\"abc"));
    assert!(!body.contains("agent-goal"));
    g.reply.as_mut().unwrap().id = "5\"".into();
    assert!(g.wire(true).is_err());
    g.reply = None;
    g.sid = "9/abc".into();
    assert!(g.wire(true).is_err());
}

#[test]
fn touch_navigation() {
    for (x, y, a, b, expect) in [
        (4, 200, 98, 200, "back"),
        (636, 300, 548, 297, "back"),
        (300, 475, 302, 362, "home"),
        (310, 4, 310, 91, "settings"),
    ] {
        let mut c = Contact::new(x, y);
        c.motion(a, b);
        assert_eq!(c.edge(), Some(expect));
    }
}

#[test]
fn dialog_never_switches_after_ack() {
    let mut ui = Ui::new();
    ui.data = Snapshot {
        sid: "4".into(),
        full: true,
        ..Snapshot::default()
    };
    ui.press(Key::Input, false);
    ui.draft.text = "打开相机".into();
    let Effect::Request(req) = ui.press(Key::Send, false) else {
        panic!()
    };
    ui.start(&req);
    assert_eq!(ui.page, ui::Page::Home);
    assert!(ui.draft.text.is_empty());
    ui.press(Key::Input, false);
    ui.draft.set_text("新草稿".into());
    assert!(matches!(
        ui.receive(Ok(Response::Sent("4".into()))),
        Effect::Draw
    ));
    assert!(matches!(
        ui.receive(Ok(Response::Sent("4".into()))),
        Effect::Draw
    ));
    assert_eq!(ui.data.events.len(), 1);
    assert_eq!(ui.draft.text, "新草稿");
    assert_eq!(ui.page, ui::Page::Input);
}

#[test]
fn local_commands_never_become_goals() {
    for cmd in [
        "请记住我的门牌号",
        "忘记第1条记忆",
        "帮我关闭记忆。",
        "查看技能",
        "/board-status",
        "取消共享第1条记忆",
        "请帮我允许模型使用第1条记忆",
        "请导入 AGENTS.md。",
        "导入规则 MEMORY.md",
        "查看参考 board-status",
        "禁用技能",
        "开启记忆",
        "终端执行 ls",
        "读取test.txt",
    ] {
        assert!(ui::local_draft(cmd), "{cmd}");
    }
    for cmd in [
        "能不能打开相机",
        "拍张照片",
        "请计算 5 的平方",
        "创建 test.py 然后用终端判断",
        "查看屏幕",
        "帮我实际暂停一下再恢复预览，回桌面就行",
    ] {
        assert!(!ui::local_draft(cmd), "{cmd}");
    }
    assert_eq!(ui::command_text("请帮我导入 AGENTS.md。"), "导入 AGENTS.md");
}

#[test]
fn no_double_submit_or_stale_reply() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.data.sid = "1".into();
    ui.press(Key::Input, false);
    ui.draft.text = "测试".into();
    ui.press(Key::Send, false);
    ui.draw(&mut c);
    assert_eq!(ui.page, ui::Page::Confirm);
    assert_eq!(ui.hit(547, 427), Some(Key::Back));
    assert_eq!(ui.hit(145, 427), Some(Key::Confirm));
    ui.press(Key::Back, false);
    ui.reply = Some(Item {
        agent: true,
        id: "17".into(),
        state: "paused".into(),
        output: "继续任务 17 你的回答".into(),
        ..Item::default()
    });
    ui.draw(&mut c);
    assert_eq!(ui.page, ui::Page::Input);
    assert_ne!(ui.hit(491, 167), Some(Key::Open("compose")));
    assert!(matches!(ui.ime_key(ime::Key::Char('a')), Effect::Draw));
    assert_eq!(ui.reply.as_ref().unwrap().id, "17");
}

#[test]
fn park_only_from_idle_home() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.start(&Request::Refresh(false));
    ui.draw(&mut c);
    assert_eq!(ui.page, ui::Page::Home);
    assert_eq!(ui.hit(44, 430), Some(Key::Open("attachments")));
    assert_eq!(ui.hit(520, 34), Some(Key::Open("tools")));
    let key = ui.hit(602, 34).unwrap();
    assert_eq!(key, Key::Exit);
    assert!(matches!(ui.press(key.clone(), true), Effect::Draw));
    assert!(ui.busy && ui.notice.contains("同步"));
    ui.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "1".into(),
            ..Snapshot::default()
        },
        false,
    )));
    assert!(!ui.busy);
    assert!(matches!(ui.press(key.clone(), true), Effect::Park));
    assert!(matches!(ui.press(key, false), Effect::Exit));
    ui.press(Key::Open("tools"), false);
    ui.draw(&mut c);
    assert_ne!(ui.hit(431, 430), Some(Key::Exit));
    assert!(matches!(ui.press(Key::Exit, true), Effect::Exit));
}

#[test]
fn shortcuts_tabs_and_back_are_predictable() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.data.sid = "4".into();
    ui.draw(&mut c);
    assert_eq!(ui.hit(40, 33), Some(Key::Open("ws.sessions")));
    assert_eq!(ui.hit(149, 40), ui.hit(40, 33));
    ui.press(Key::Open("tools"), false);
    let mut found = std::collections::HashSet::new();
    for (i, group) in features::TOOLS.iter().enumerate() {
        ui.press(Key::Tab(i), false);
        ui.draw(&mut c);
        for (idx, &(op, _)) in group.iter().enumerate() {
            let k = ui.hit(116 + (idx % 3) as i32 * 204, 192 + (idx / 3) as i32 * 108);
            assert_eq!(k, Some(Key::Open(op)));
            assert!(found.insert(op))
        }
    }
    assert_eq!(found.len(), 27);
    ui.finish_view(features::menu("工作区测试", "", &[("home", "返回", "")]));
    ui.draw(&mut c);
    assert_eq!(ui.max, 0);
    assert_eq!(ui.hit(510, 442), None);
    ui.press(Key::Back, false);
    assert!(ui.nav.view.tabs);
    assert_eq!(ui.scroll, 2);
    ui.press(Key::Back, false);
    assert_eq!(ui.page, ui::Page::Home);
}

#[test]
fn right_job_and_draft_when_replying() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.data.sid = "2".into();
    ui.draft.text = "聊天内容".into();
    ui.data.jobs = vec![
        Item {
            agent: true,
            id: "13".into(),
            state: "done".into(),
            ..Default::default()
        },
        Item {
            agent: true,
            id: "12".into(),
            state: "paused".into(),
            output: "继续任务 12".into(),
            ..Default::default()
        },
    ];
    ui.draw(&mut c);
    assert_eq!(ui.hit(98, 340), Some(Key::Detail(1)));
    ui.press(Key::Detail(1), false);
    ui.press(Key::Reply, false);
    ui.draft.text = "补充要求".into();
    ui.press(Key::Back, false);
    assert_eq!(ui.draft.text, "聊天内容");
    assert_eq!(ui.page, ui::Page::Detail);
    ui.press(Key::Reply, false);
    assert_eq!(ui.draft.text, "补充要求");
    ui.press(Key::Back, false);
    ui.press(Key::Back, false);
    assert_eq!(ui.page, ui::Page::Home);
    ui.press(Key::TaskList, false);
    ui.press(Key::Detail(1), false);
    ui.press(Key::Back, false);
    assert_eq!(ui.page, ui::Page::Tasks);
}

#[test]
fn detail_poll_is_scoped_and_answers_require_full_receipts() {
    let mut ui = Ui::new();
    ui.data.sid = "2".into();
    ui.data.jobs = (1..=80)
        .map(|n| Item {
            agent: true,
            id: n.to_string(),
            state: "done".into(),
            summary: true,
            ..Default::default()
        })
        .collect();
    ui.data.jobs[0].state = "running".into();
    ui.data.jobs[79].state = "paused".into();
    ui.data.jobs[79].output = "继续任务 80".into();
    assert!(matches!(ui.refresh_request(), Request::Refresh(false)));
    ui.press(Key::TaskList, false);
    assert!(matches!(ui.refresh_request(), Request::Refresh(true)));
    ui.press(Key::Detail(79), false);
    assert!(matches!(ui.refresh_request(),Request::Detail(sid,id) if sid=="2" && id=="80"));
    let mut full = ui.data.jobs[79].clone();
    let draft = SendGoal {
        sid: "2".into(),
        text: "回答".into(),
        reply: Some(full.clone()),
        full: true,
        request_id: service::request_id().unwrap(),
        ..Default::default()
    };
    assert!(draft.wire(true).is_err());
    ui.press(Key::Reply, false);
    assert!(ui.job().is_none() && ui.reply.is_none());
    full.summary = false;
    full.output = "问题".repeat(200) + "\n继续任务 80";
    ui.receive(Ok(Response::Detail("3".into(), full.clone())));
    assert!(ui.job().is_none());
    ui.receive(Ok(Response::Detail("2".into(), full.clone())));
    assert_eq!(ui.job(), Some(&full));
    assert!(!ui.active() && ui.fresh);
    ui.receive(Ok(Response::Detail("2".into(), full.clone())));
    assert!(!ui.fresh);
    ui.press(Key::Reply, false);
    assert_eq!(ui.reply.as_ref(), Some(&full));
    ui.press(Key::Back, false);
    ui.press(Key::Back, false);
    full.output = "过时的回执".into();
    ui.receive(Ok(Response::Detail("2".into(), full.clone())));
    assert_ne!(ui.data.jobs[79], full);
    assert!(ui.active() && ui.page == ui::Page::Tasks);
}

#[test]
fn new_task_detail_does_not_depend_on_top_eighty_or_old_refresh() {
    let mut ui = Ui::new();
    ui.data.sid = "1".into();
    ui.data.jobs.push(Item {
        id: "81".into(),
        agent: true,
        state: "running".into(),
        ..Default::default()
    });
    ui.press(Key::Detail(0), false);
    ui.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "1".into(),
            ..Default::default()
        },
        true,
    )));
    assert!(ui.stale);
    assert!(matches!(ui.refresh_request(),Request::Detail(sid,id) if sid=="1" && id=="81"));
    let row = Item {
        id: "81".into(),
        state: "running".into(),
        agent: true,
        ..Default::default()
    };
    ui.receive(Ok(Response::Detail("1".into(), row.clone())));
    assert!(ui.active() && ui.job() == Some(&row));
    ui.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "2".into(),
            ..Default::default()
        },
        false,
    )));
    assert!(ui.page == ui::Page::Home && ui.selected.is_empty() && ui.job().is_none());
}

#[test]
fn edit_retry_and_session_safety() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.data.sid = "4".into();
    ui.draft.text = "保留草稿".into();
    ui.press(Key::Open("tools"), false);
    ui.press(Key::Tab(1), false);
    let mut page = features::menu("编辑", "", &[("ws.test", "修改", "")]);
    page.direct = true;
    page.rows[0].input = "文件名".into();
    page.rows[0].confirm = "是否提交".into();
    ui.finish_view(page);
    assert_eq!(ui.page, ui::Page::Input);
    ui.draft.text = "未提交".into();
    ui.press(Key::Send, false);
    ui.draw(&mut c);
    assert!(ui.nav.review.is_some());
    ui.press(Key::Back, false);
    assert_eq!(ui.draft.text, "未提交");
    ui.press(Key::Send, false);
    ui.draw(&mut c);
    assert!(matches!(ui.press(Key::Approve, false), Effect::Request(_)));
    ui.finish_view(features::menu("操作未完成", "文件名无效", &[]));
    ui.draw(&mut c);
    assert_eq!(ui.draft.text, "未提交");
    assert!(ui.tap_target(548, 354, 548, 354).is_some());
    ui.press(Key::Back, false);
    assert_eq!(ui.draft.text, "保留草稿");
    assert_eq!(ui.scroll, 1);
    ui.press(Key::Back, false);
    ui.park();
    assert!(ui.draft.text.is_empty());
    ui.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "4".into(),
            ..Default::default()
        },
        false,
    )));
    assert_eq!(ui.draft.text, "保留草稿");
    ui.park();
    ui.receive(Ok(Response::Refresh(
        Snapshot {
            sid: "3".into(),
            ..Default::default()
        },
        false,
    )));
    assert!(ui.draft.text.is_empty());
}

#[test]
fn preview_is_local_and_stays_on_one_page() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    ui.data.sid = "8".into();
    let mut view = features::menu(
        "本机预览",
        "下一页\nMiniCPM-V",
        &[
            ("send.fast", "发送", ""),
            ("send.fast", "自定义提问", ""),
            ("photo.fast", "重拍", ""),
            ("home", "放弃并返回", ""),
        ],
    );
    view.photo = "demo".into();
    view.rows[0].confirm = "上传照片".into();
    view.image = vec![44; 230400];
    ui.finish_view(view);
    ui.draw(&mut c);
    assert_eq!(ui.max, 0);
    assert_eq!(ui.hit(463, 123), Some(Key::Row(0)));
    assert!(matches!(ui.press(Key::Row(0), false), Effect::Draw));
    assert!(ui.nav.review.is_some());
    ui.press(Key::Back, false);
    assert_eq!(ui.nav.view.photo, "demo");
    ui.press(Key::Back, false);
    assert!(ui.nav.view.photo.is_empty());
}

#[test]
fn long_document_jump_never_skips_authorization() {
    let mut ui = Ui::new();
    let mut c = Canvas::new();
    let mut page = features::menu("文本", &"文档示例".repeat(500), &[("ws.test", "核对", "")]);
    page.rows[0].confirm = "请核对".repeat(170);
    ui.finish_view(page);
    ui.draw(&mut c);
    let jump = ui.hit(310, 421).unwrap();
    assert!(matches!(jump, Key::Jump(_)));
    ui.press(jump.clone(), false);
    ui.draw(&mut c);
    assert_eq!(ui.hit(75, 120), Some(Key::Row(0)));
    ui.press(Key::Row(0), false);
    ui.draw(&mut c);
    assert!(ui.max > 0);
    ui.press(jump, false);
    assert_eq!(ui.scroll, 0);
    assert!(matches!(ui.press(Key::Approve, false), Effect::Draw));
    assert!(ui.nav.review.is_some());
    ui.press(Key::Back, false);
    ui.draw(&mut c);
    assert_eq!(ui.hit(75, 120), Some(Key::Row(0)));
}

#[test]
fn short_call_does_not_flash_overlay() {
    let mut ui = Ui::new();
    ui.data.sid = "4".into();
    let Effect::Request(req) = ui.press(Key::Open("ws.sessions"), false) else {
        panic!()
    };
    ui.start(&req);
    assert!(ui.nav.loading);
    assert!(!ui.spinner_due());
    ui.nav.pending_until = Some(Instant::now());
    assert!(ui.spinner_due());
    assert!(!ui.spinner_due());
    ui.receive(Ok(Response::Tool(features::menu("会话", "", &[]))));
    assert!(!ui.nav.loading);
}
