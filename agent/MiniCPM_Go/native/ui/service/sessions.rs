//! Direct session navigation. One daemon request both checks the current
//! session and returns the post-operation list, including the selected ID.
use super::{http, quote, valid, Action, Api, Call, Raw, Res, Screen, UNAVAILABLE};
use std::ffi::{c_char, c_int, c_long};
use std::time::{SystemTime, UNIX_EPOCH};

const CHANGED: &str = "会话已改变，请回到对话重新打开";
const UNCERTAIN_SESSION: &str = "未能核对操作结果，请刷新会话列表";
const INVALID_NAME: &str = "会话名称不能为空，最长 90 字节";

// Linux/aarch64 (and the Linux x86_64 test host) uses the LP64 libc ABI.
// Use the device's timezone, just like datetime.now() in the data adapter.
#[repr(C)]
struct LocalTime {
    second: c_int,
    minute: c_int,
    hour: c_int,
    day: c_int,
    month: c_int,
    _year: c_int,
    _weekday: c_int,
    _yearday: c_int,
    _dst: c_int,
    _offset: c_long,
    _zone: *const c_char,
}

extern "C" {
    fn localtime_r(time: *const c_long, result: *mut LocalTime) -> *mut LocalTime;
}

fn auto_name(fork: bool) -> Res<String> {
    let seconds = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|_| UNAVAILABLE)?;
    let now = c_long::try_from(seconds.as_secs()).map_err(|_| UNAVAILABLE)?;
    let mut output = std::mem::MaybeUninit::<LocalTime>::uninit();
    // SAFETY: localtime_r writes one caller-owned struct tm on success.
    // No pointer from it is dereferenced or retained.
    let local = unsafe {
        if localtime_r(&now, output.as_mut_ptr()).is_null() {
            return Err(UNAVAILABLE);
        }
        output.assume_init()
    };
    let prefix = if fork { "分支" } else { "会话" };
    Ok(format!(
        "{prefix} {:02}{:02}-{:02}{:02}{:02}",
        local.month + 1,
        local.day,
        local.hour,
        local.minute,
        local.second
    ))
}

fn id(value: &str) -> bool {
    // Match workspace54._id and the service's numeric id upper bound.
    value.len() <= 9 && valid(value)
}

fn space(ch: char) -> bool {
    ch.is_whitespace() || matches!(ch, '\x1c'..='\x1f')
}

fn wire(c: &Call) -> Res<String> {
    let arg = &c.action.arg;
    if !id(&c.sid) {
        return Err(CHANGED);
    }
    if c.text.len() > 4096 || arg.len() > 4096 || c.text.contains('\0') || arg.contains('\0') {
        return Err("输入过长或包含无效字符");
    }
    let (op, fields) = match c.action.op.as_str() {
        "ws.sessions" => ("list", String::new()),
        "ws.switch" if id(arg) => ("switch", format!(r#","id":"{arg}""#)),
        "ws.switch" => return Err("无效的会话编号"),
        value @ ("ws.rename" | "ws.new" | "ws.fork") => {
            let name = if c.text.is_empty() && value != "ws.rename" {
                auto_name(value == "ws.fork")?
            } else {
                let trimmed = c.text.trim_matches(space);
                if trimmed.is_empty() || c.text.len() > 90 {
                    return Err(INVALID_NAME);
                }
                trimmed.to_owned()
            };
            (&value[3..], format!(r#","name":{}"#, quote(&name)))
        }
        _ => return Err("未知会话操作"),
    };
    // The daemon checks _sid before doing any mutation. Never preflight a
    // separate timeline and never replay a write when the reply is uncertain.
    Ok(format!(r#"{{"_sid":"{}","op":"{op}"{fields}}}"#, c.sid))
}

fn label(name: &str) -> String {
    if let Some(stamp) = name
        .strip_prefix("会话 ")
        .or_else(|| name.strip_prefix("分支 "))
    {
        if stamp.len() == 11
            && stamp.bytes().enumerate().all(|(i, b)| {
                if i == 4 {
                    b == b'-'
                } else {
                    b.is_ascii_digit()
                }
            })
        {
            return stamp.into();
        }
    }
    let mut text = name
        .split(space)
        .filter(|s| !s.is_empty())
        .collect::<Vec<_>>()
        .join(" ");
    if text.chars().nth(12).is_some() {
        text.truncate(text.char_indices().nth(11).unwrap().0);
        text.push('…');
    }
    text
}

fn action(op: &str, title: &str) -> Action {
    Action {
        label: title.into(),
        ..Action::new(op)
    }
}

fn parse(raw: &Raw, c: &Call) -> Res<Screen> {
    let list = raw
        .node("sessions")
        .filter(|v| v.kind == 32)
        .ok_or(UNAVAILABLE)?;
    let mut active = None;
    let mut recent = Vec::new();
    let mut ids = std::collections::BTreeSet::new();
    let mut p = list.child;
    // SAFETY: Api::json owns the cJSON root throughout this call. All
    // strings stored in the returned Screen are owned Rust copies.
    while let Some(row) = unsafe { p.as_ref() } {
        if row.kind != 64 || ids.len() >= 100 {
            return Err(UNAVAILABLE);
        }
        let sid = row.get("id");
        let name = row.get("name");
        if !id(&sid)
            || !ids.insert(sid.clone())
            || name.len() > 90
            || name.trim_matches(space).is_empty()
        {
            return Err(UNAVAILABLE);
        }
        match row.get("active").as_str() {
            "1" if active.is_none() => active = Some((sid, name)),
            "0" => recent.push((sid, name)),
            _ => return Err(UNAVAILABLE),
        }
        p = row.next;
    }
    let (sid, name) = active.ok_or(UNAVAILABLE)?;
    match c.action.op.as_str() {
        "ws.sessions" if sid == c.sid => (),
        "ws.rename" if sid == c.sid && name == c.text.trim_matches(space) => (),
        "ws.switch" if sid == c.action.arg => {
            return Ok(Screen {
                home: true,
                ..Screen::default()
            })
        }
        "ws.new" | "ws.fork" if sid != c.sid => {
            return Ok(Screen {
                home: true,
                ..Screen::default()
            })
        }
        _ => return Err(CHANGED),
    }

    // Native rows bypass the broker's 100-row wire cap. The Rust pager
    // can display all 100 sessions plus three actions without another RPC.
    let mut rows = Vec::with_capacity(recent.len() + 4);
    rows.push(action("ws.new", "新对话"));
    rows.push(Action {
        hint: "当前 · 点按改名".into(),
        input: "修改会话名称".into(),
        prefill: name.clone(),
        ..action("ws.rename", &label(&name))
    });
    let mut switches = recent.into_iter().map(|(other, title)| {
        let kind = if title.starts_with("分支 ") {
            "分支"
        } else {
            "会话"
        };
        Action {
            hint: format!("{kind} #{other}"),
            arg: other,
            ..action("ws.switch", &label(&title))
        }
    });
    rows.extend(switches.by_ref().take(2));
    rows.push(Action {
        input: "搜索会话或消息".into(),
        ..action("ws.search", "搜索对话")
    });
    rows.push(Action {
        hint: "复制最近 80 条记录".into(),
        ..action("ws.fork", "建立分支")
    });
    rows.extend(switches);
    Ok(Screen {
        title: "会话".into(),
        refresh: "ws.sessions".into(),
        rows,
        notice: if c.action.op == "ws.rename" {
            "已重命名".into()
        } else {
            String::new()
        },
        ..Screen::default()
    })
}

pub(super) fn process(api: &Api, c: &Call) -> Res<Screen> {
    let body = wire(c)?;
    let result = http("sessions", &body).and_then(|bytes| api.json(&bytes, |root| parse(root, c)));
    if c.action.op == "ws.sessions" {
        result
    } else {
        result.map_err(|_| UNCERTAIN_SESSION)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn call(op: &str, arg: &str, text: &str) -> Call {
        Call {
            sid: "7".into(),
            action: Action {
                arg: arg.into(),
                ..Action::new(op)
            },
            text: text.into(),
            confirmed: false,
            photo: String::new(),
            request_id: String::new(),
        }
    }

    #[test]
    fn synthetic_list_keeps_every_session_and_full_rename_value() {
        let api = Api::open().unwrap();
        let c = call("ws.sessions", "", "");
        let mut entries = vec![r#"{"id":"7","name":"会话 1221-101919","active":"1"}"#.to_string()];
        for n in 8..107 {
            entries.push(format!(
                r#"{{"id":"{n}","name":"这是个非常长的中文名字用来检查截断","active":"0"}}"#
            ));
        }
        let doc = format!(r#"{{"sessions":[{}]}}"#, entries.join(","));
        let page = api.json(doc.as_bytes(), |r| parse(r, &c)).unwrap();
        assert_eq!(page.rows.len(), 103);
        assert_eq!(page.rows[0].op, "ws.new");
        assert_eq!(page.rows[1].label, "1221-101919");
        assert_eq!(page.rows[1].prefill, "会话 1221-101919");
        assert_eq!(page.rows[2].arg, "8");
        assert_eq!(page.rows[4].op, "ws.search");
        assert_eq!(page.rows[5].op, "ws.fork");
        assert_eq!(page.rows.last().unwrap().arg, "106");
        assert!(page
            .rows
            .iter()
            .all(|r| r.label.chars().count() <= 12 && r.hint.chars().count() <= 16));
        assert_eq!(label("  a\t\tb\nc  "), "a b c");
    }

    #[test]
    fn requests_bind_session_and_enforce_byte_limits() {
        let api = Api::open().unwrap();
        for op in ["ws.new", "ws.fork", "ws.rename"] {
            let c = call(op, "", "  文\"字\\x\n行  ");
            let body = wire(&c).unwrap();
            api.json(body.as_bytes(), |r| {
                assert_eq!(r.get("_sid"), "7");
                assert_eq!(r.get("name"), "文\"字\\x\n行");
                assert_eq!(r.get("op"), op[3..].to_string());
                Ok(())
            })
            .unwrap();
        }
        for op in ["ws.new", "ws.fork"] {
            let request = wire(&call(op, "", "")).unwrap();
            api.json(request.as_bytes(), |r| {
                let name = r.get("name");
                assert!(name.starts_with(if op == "ws.new" { "会话 " } else { "分支 " }));
                assert_eq!(label(&name).len(), 11);
                Ok(())
            })
            .unwrap();
        }
        assert!(wire(&call("ws.rename", "", &"喵".repeat(30))).is_ok());
        for bad in ["", "  ", "bad\0name", &"喵".repeat(31)] {
            assert!(wire(&call("ws.rename", "", bad)).is_err());
        }
        for bad in ["", "0", "01", "1000000000", r#"8","op":"new"#] {
            assert!(wire(&call("ws.switch", bad, "")).is_err());
        }
        assert!(wire(&call("ws.disallowed", "", "")).is_err());
    }

    #[test]
    fn reject_stale_or_ambiguous_replies() {
        let api = Api::open().unwrap();
        let parse_doc = |doc: &str, c: Call| api.json(doc.as_bytes(), |r| parse(r, &c));
        let switched = r#"{"sessions":[{"id":"8","name":"new","active":"1"}]}"#;
        assert!(
            parse_doc(switched, call("ws.switch", "8", ""))
                .unwrap()
                .home
        );
        assert!(parse_doc(switched, call("ws.new", "", "")).unwrap().home);
        assert!(parse_doc(switched, call("ws.sessions", "", "")).is_err());
        assert!(parse_doc(switched, call("ws.switch", "9", "")).is_err());
        let renamed = r#"{"sessions":[{"id":"7","name":"new","active":"1"}]}"#;
        assert_eq!(
            parse_doc(renamed, call("ws.rename", "", "new"))
                .unwrap()
                .notice,
            "已重命名"
        );
        assert!(parse_doc(renamed, call("ws.rename", "", "other")).is_err());
        for bad in [
            r#"{"sessions":[]}"#,
            r#"{"sessions":[{"id":"7","active":"0","name":"x"}]}"#,
            r#"{"sessions":[{"id":"7","active":"1","name":"x"},{"id":"8","active":"1","name":"y"}]}"#,
            r#"{"sessions":[{"id":"7","active":"1","name":"x"},{"id":"7","active":"0","name":"y"}]}"#,
        ] {
            assert!(parse_doc(bad, call("ws.sessions", "", "")).is_err());
        }
    }
}
