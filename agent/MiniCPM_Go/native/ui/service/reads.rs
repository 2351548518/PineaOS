//! High-traffic lists. Only fixed read-only operations are sent from here.
//! All editable values are data. The adapter still owns mutations, revision
//! checks and the final authorization at execution time.
use super::*;

fn number(record: &Raw, key: &str) -> Res<u64> {
    record.get(key).parse().map_err(|_| UNAVAILABLE)
}

fn list<'a>(root: &'a Raw, key: &str, limit: usize) -> Res<Vec<&'a Raw>> {
    let array = root.node(key).filter(|v| v.kind == 32).ok_or(UNAVAILABLE)?;
    let mut out = Vec::new();
    let mut next = array.child;
    while let Some(item) = unsafe { next.as_ref() } {
        if out.len() >= limit || item.kind != 64 {
            return Err(UNAVAILABLE);
        }
        out.push(item);
        next = item.next;
    }
    Ok(out)
}

fn short(value: &str, limit: usize) -> String {
    let clean = value.split_whitespace().collect::<Vec<_>>().join(" ");
    let mut result: String = clean.chars().take(limit).collect();
    if result.len() < clean.len() {
        result.pop();
        result.push('…');
    }
    result
}

fn files(root: &Raw, query: &str) -> Res<Screen> {
    let mut rows = vec![
        Action {
            label: "新建文件".into(),
            input: "输入文件名和后缀".into(),
            ..Action::new("ws.filename")
        },
        Action {
            label: "搜索文件内容".into(),
            input: "查找正文".into(),
            ..Action::new("ws.find_file")
        },
        Action {
            label: "按文件名筛选".into(),
            input: "部分文件名".into(),
            prefill: query.into(),
            ..Action::new("ws.files")
        },
    ];
    for item in list(root, "files", 120)? {
        let name = item.get("name");
        if name.is_empty() || name.len() > 124 {
            return Err(UNAVAILABLE);
        }
        rows.push(Action {
            label: name.clone(),
            arg: name,
            hint: format!("{} 字节", number(item, "size")?),
            ..Action::new("ws.file")
        });
    }
    Ok(Screen {
        title: "工作区文件".into(),
        rows,
        refresh: "ws.files".into(),
        refresh_arg: query.into(),
        body: if query.is_empty() {
            String::new()
        } else {
            format!("文件名含 {query}")
        },
        ..Default::default()
    })
}

fn background(root: &Raw, sid: &str, recent: bool) -> Res<Screen> {
    let current = list(root, "jobs", 80)?;
    let finished = list(root, "recent", 30)?;
    let mut rows = vec![
        Action {
            label: if recent { "进行中" } else { "最近结束" }.into(),
            arg: if recent { "" } else { "recent" }.into(),
            hint: format!(
                "{} 项",
                if recent {
                    current.len()
                } else {
                    finished.len()
                }
            ),
            ..Action::new("ws.background")
        },
        Action {
            label: "新建提醒".into(),
            arg: "reminder".into(),
            ..Action::new("ws.schedule")
        },
    ];
    for item in if recent { &finished } else { &current } {
        let id = item.get("id");
        let owner = item.get("sid");
        if !valid(&id) || !valid(&owner) {
            return Err(UNAVAILABLE);
        }
        let own = owner == sid;
        let label = Item {
            state: item.get("state"),
            ..Default::default()
        }
        .label();
        let hint = if own {
            short(&item.get("text"), 16)
        } else {
            format!("切换 · {}", short(&item.get("name"), 11))
        };
        rows.push(Action {
            label: short(&format!("#{id} · {label}"), 12),
            hint,
            arg: if own { id } else { owner },
            ..Action::new(if own { "ws.task" } else { "ws.switch" })
        });
    }
    Ok(Screen {
        title: if recent {
            "最近结束"
        } else {
            "全部会话"
        }
        .into(),
        rows,
        refresh: "ws.background".into(),
        refresh_arg: if recent { "recent" } else { "" }.into(),
        body: format!(
            "{} 项待处理 · 服务 {:.1} MiB",
            current.len(),
            number(root, "memory_kb")? as f64 / 1024.0
        ),
        ..Default::default()
    })
}

fn permissions(full: bool) -> Screen {
    let (mode, label, arg, prompt) = if full {
        (
            "完全执行",
            "改为逐次确认",
            r#"["full","ask"]"#,
            "本会话以后执行指令前先确认？",
        )
    } else {
        (
            "逐次确认",
            "开启完全执行",
            r#"["ask","full"]"#,
            "允许直接执行本会话中的任务？可能修改文件、切换应用或消耗积分。",
        )
    };
    let action = Action {
        label: label.into(),
        arg: arg.into(),
        confirm: prompt.into(),
        danger: !full,
        ..Action::new("ws.set_permission")
    };
    Screen {
        title: "执行权限".into(),
        refresh: "ws.permissions".into(),
        rows: vec![action],
        body: format!(
            "当前会话 · {mode}\n修改仅影响当前会话。文件覆盖、共享记忆等敏感操作仍需单独确认。"
        ),
        ..Default::default()
    }
}

fn metrics(root: &Raw) -> Res<Screen> {
    let mins = number(root, "uptime_s")? / 60;
    let body = format!(
        "可用内存 {} / {} MiB\n剩余存储 {} MiB\n已开机 {} 小时 {} 分钟",
        number(root, "available_mib")?,
        number(root, "total_mib")?,
        number(root, "disk_free_mib")?,
        mins / 60,
        mins % 60
    );
    Ok(Screen {
        title: "板子状态".into(),
        refresh: "ws.metrics".into(),
        body,
        rows: vec![Action {
            label: "后台任务".into(),
            ..Action::new("ws.background")
        }],
        ..Default::default()
    })
}

pub(super) fn process(api: &Api, call: Call) -> Res<Screen> {
    if !valid(&call.sid) {
        return Err(UNAVAILABLE);
    }
    let sid = &call.sid;
    let a = &call.action;
    let request = format!(r#"{{"_sid":"{sid}","op":"list"}}"#);
    match a.op.as_str() {
        "ws.sessions" | "ws.new" | "ws.rename" | "ws.fork" | "ws.switch" => {
            super::sessions::process(api, &call)
        }
        "ws.permissions" => api.json(&http("info", &request)?, |_| Ok(permissions(api.full(sid)))),
        "ws.metrics" => api.json(&http("info", &request)?, metrics),
        "ws.background" => api.json(&http("background", &request)?, |r| {
            background(r, sid, a.arg == "recent")
        }),
        "ws.files" => {
            let query = if call.text.is_empty() {
                &a.arg
            } else {
                &call.text
            }
            .trim();
            if query.len() > 124 || query.contains('\0') {
                return Err("请缩短文件名筛选条件");
            }
            let body = format!(r#"{{"_sid":"{sid}","op":"list","name":{}}}"#, quote(query));
            api.json(&http("files", &body)?, |r| files(r, query))
        }
        "ws.log" => {
            let body = format!(r#"{{"_sid":"{sid}","op":"log"}}"#);
            api.json(&http("agent", &body)?, |r| {
                let text = r.get("text");
                Ok(Screen {
                    title: "执行日志".into(),
                    refresh: "ws.log".into(),
                    body: if text.is_empty() {
                        "暂无执行日志".into()
                    } else {
                        text
                    },
                    ..Default::default()
                })
            })
        }
        _ => bridge::process(api, call),
    }
}

#[test]
fn scoped_task_rows() {
    let api = Api::open().unwrap();
    let doc=br#"{"memory_kb":"1234","jobs":[{"sid":"6","id":"1","state":"running","text":"hidden","name":"lab"},
        {"sid":"4","id":"3","state":"review","text":"own"}],"recent":[]}"#;
    let view = api.json(doc, |r| background(r, "4", false)).unwrap();
    assert_eq!(view.rows[2].op, "ws.switch");
    assert_eq!(view.rows[2].arg, "6");
    assert!(!format!("{view:?}").contains("hidden"));
    assert_eq!(view.rows[3].op, "ws.task");
    assert_eq!(view.rows[3].arg, "3");
    assert_eq!(view.rows[3].hint, "own");
}

#[test]
fn native_read_data_does_not_become_commands() {
    let api = Api::open().unwrap();
    let view = api
        .json(br#"{"files":[{"name":"home","size":"9"}]}"#, |r| {
            files(r, "")
        })
        .unwrap();
    assert_eq!(view.rows[3].op, "ws.file");
    assert_eq!(view.rows[3].arg, "home");
    let view = api
        .json(
            br#"{"uptime_s":"3721","available_mib":"27","total_mib":"404","disk_free_mib":"128"}"#,
            metrics,
        )
        .unwrap();
    assert!(view.body.contains("1 小时 2 分钟"));
    for full in [false, true] {
        let v = permissions(full);
        assert!(!v.rows[0].confirm.is_empty());
        assert_eq!(v.rows[0].danger, !full);
    }
}

#[test]
#[ignore = "board-only: local daemon and current session, read only"]
fn installed_native_reads() {
    let api = Api::open().unwrap();
    let sid = api
        .json(&http("timeline", "{}").unwrap(), |r| {
            Ok(r.node("session").ok_or(UNAVAILABLE)?.get("id"))
        })
        .unwrap();
    assert!(valid(&sid));
    for op in [
        "ws.sessions",
        "ws.permissions",
        "ws.metrics",
        "ws.background",
        "ws.files",
        "ws.log",
    ] {
        if op == "ws.files" && !std::path::Path::new(&format!("{STORE}/files/{sid}")).is_dir() {
            continue;
        }
        let c = Call {
            sid: sid.clone(),
            text: String::new(),
            action: Action::new(op),
            photo: String::new(),
            confirmed: false,
            request_id: String::new(),
        };
        let start = std::time::Instant::now();
        let view = process(&api, c).unwrap();
        assert!(view.refresh == op && !view.title.is_empty() && !view.home && !view.exit);
        println!("{} {}us", op, start.elapsed().as_micros());
    }
}

#[test]
fn full_file_list_is_still_reachable() {
    let api = Api::open().unwrap();
    let rows = (0..120)
        .map(|i| format!(r#"{{"name":"{i}.txt","size":"2"}}"#))
        .collect::<Vec<_>>()
        .join(",");
    let doc = format!(r#"{{"files":[{rows}]}}"#);
    let view = api.json(doc.as_bytes(), |r| files(r, "")).unwrap();
    assert_eq!(view.rows.len(), 123);
    assert_eq!(view.rows[122].arg, "119.txt")
}
