//! The UI only talks to the installed loopback daemon. No model or shell
//! command ever becomes a path, HTTP route, privilege or UI transition.
use std::{
    ffi::{c_char, CStr, CString},
    fs::OpenOptions,
    io::{Read, Write},
    net::{TcpStream, SocketAddr},
    os::unix::fs::{MetadataExt, OpenOptionsExt},
    sync::mpsc::{self, Sender, Receiver},
    time::Duration,
};
use crate::{
    Dyn,
    features::{Call, Screen, Action},
};
mod bridge;
mod sessions;
mod reads;

pub type Res<T> = Result<T, &'static str>;
const UNAVAILABLE: &str = "任务服务暂时不可用";
const REFUSED: &str = "服务拒绝操作，请核对会话和任务";
pub const UNCERTAIN: &str = "没收到提交回执，可核对原消息";
const STORE: &str = "/var/lib/minicpm-go";
const LIMIT: u64 = 4 * 1024 * 1024;

#[derive(Clone, Debug, Default, PartialEq)]
pub struct Item {
    pub id: String,
    pub kind: String,
    pub state: String,
    pub text: String,
    pub output: String,
    pub agent: bool,
    pub summary: bool,
    pub job_id: String,
    pub request_id: String,
    pub action: String,
    pub progress: String,
    pub photo: String,
    pub steps: String,
    pub trace: String,
    pub question: String,
    pub has_steps: bool,
}
impl Item {
    pub fn active(&self) -> bool {
        matches!(self.state.as_str(), "queued" | "running" | "pc_wait")
    }
    pub fn waiting(&self) -> bool {
        self.agent
            && self.state == "paused"
            && (self.action == "reply" || self.output.contains("继续任务"))
    }
    pub fn retryable(&self) -> bool {
        self.agent && self.state == "failed" && self.action == "retry"
    }
    pub fn photo_id(&self) -> Option<[u8; 8]> {
        if !self.agent
            || !matches!(self.state.as_str(), "done" | "failed" | "cancelled")
            || self.action != "photo"
            || !valid_hex(&self.photo, 16)
        {
            return None;
        }
        Some(u64::from_str_radix(&self.photo, 16).ok()?.to_be_bytes())
    }
    pub fn label(&self) -> &'static str {
        if self.waiting() {
            return "待回答";
        }
        match self.state.as_str() {
            "queued" => "排队中",
            "running" => "执行中",
            "pc_wait" => "等电脑",
            "paused" => "已暂停",
            "review" => "待确认",
            "done" => "已完成",
            "failed" => "未完成",
            "cancelled" => "已取消",
            _ => "任务",
        }
    }
}
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Snapshot {
    pub skin: Option<usize>,
    pub sid: String,
    pub name: String,
    pub full: bool,
    pub key: bool,
    pub events: Vec<Item>,
    pub jobs: Vec<Item>,
}
fn valid_hex(text: &str, len: usize) -> bool {
    text.len() == len && text.bytes().all(|c| matches!(c,b'a'..=b'f'|b'0'..=b'9'))
}
pub fn request_id() -> Res<String> {
    let mut random = [0u8; 16];
    std::fs::File::open("/dev/urandom")
        .and_then(|mut file| file.read_exact(&mut random))
        .map_err(|_| "无法创建消息标识，请重试")?;
    Ok(format!("{:032x}", u128::from_be_bytes(random)))
}
#[derive(Clone, Debug, Default)]
pub struct SendGoal {
    pub sid: String,
    pub text: String,
    pub reply: Option<Item>,
    pub full: bool,
    pub confirmed: bool,
    pub request_id: String,
    pub retry: String,
    pub reconcile: bool,
}
impl SendGoal {
    pub fn wire(&self, full: bool) -> Res<String> {
        if full != self.full || !valid(&self.sid) {
            return Err("权限或会话已更改，请返回重试");
        }
        if !full && !self.confirmed {
            return Err("请先确认目标");
        }
        if !valid_hex(&self.request_id, 32) {
            return Err("消息标识无效，请重试");
        }
        if !self.retry.is_empty() {
            if !valid(&self.retry) || self.reply.is_some() {
                return Err("任务标识无效");
            }
            return Ok(format!(
                r#"{{"_sid":"{}","op":"retry","id":"{}","request_id":"{}"}}"#,
                self.sid, self.retry, self.request_id
            ));
        }
        let text = self.text.trim();
        if text.is_empty() || text.contains('\0') {
            return Err("请先输入内容");
        }
        let (op, id, value) = if let Some(row) = &self.reply {
            if row.summary || !row.waiting() || !valid(&row.id) || text.len() > 1000 {
                return Err("请核对问题和回答长度");
            }
            ("reply", row.id.as_str(), text.to_owned())
        } else {
            if text.starts_with("agent-goal ") {
                return Err("请直接输入任务目标");
            }
            ("local", "0", format!("agent-goal {text}"))
        };
        if value.len() > 12000 {
            return Err("内容太长，请分次发送");
        }
        Ok(format!(
            r#"{{"_sid":"{}","op":"{op}","id":"{id}","request_id":"{}","text":{}}}"#,
            self.sid,
            self.request_id,
            quote(&value)
        ))
    }
}
pub enum Request {
    Tool(Call),
    Refresh(bool),
    Detail(String, String),
    Send(SendGoal),
    Log(String, String),
    Cancel(String, String),
    Check(String, String),
    Question(String, String),
}
pub enum Response {
    Tool(Screen),
    Refresh(Snapshot, bool),
    Detail(String, Item),
    Sent(String),
    Log(String, String),
    Changed(String, String, String),
    Question(String, Item),
}
pub struct Worker {
    pub tx: Sender<Request>,
    pub rx: Receiver<Res<Response>>,
}

fn valid(id: &str) -> bool {
    (1..=18).contains(&id.len()) && !id.starts_with('0') && id.bytes().all(|c| c.is_ascii_digit())
}
fn quote(s: &str) -> String {
    use std::fmt::Write;
    let mut out = String::with_capacity(s.len() + 2);
    out.push('"');
    for ch in s.chars() {
        match ch {
            '\\' => out.push_str("\\\\"),
            '"' => out.push_str("\\\""),
            '\u{0}'..='\u{1f}' => {
                let _ = write!(out, "\\u{:04x}", ch as u32);
            }
            _ => out.push(ch),
        }
    }
    out.push('"');
    out
}
// Public cJSON ABI supplied by the board. Copy fields while the parsed root
// is still owned and release the tree before returning to the display loop.
#[repr(C)]
struct Raw {
    next: *const Raw,
    prev: *const Raw,
    child: *const Raw,
    kind: i32,
    value: *const c_char,
    integer: i32,
    number: f64,
    key: *const c_char,
}
impl Raw {
    fn node(&self, k: &str) -> Option<&Self> {
        let mut p = self.child;
        while let Some(r) = unsafe { p.as_ref() } {
            if !r.key.is_null() && unsafe { CStr::from_ptr(r.key) }.to_bytes() == k.as_bytes() {
                return Some(r);
            }
            p = r.next;
        }
        None
    }
    fn get(&self, k: &str) -> String {
        let Some(r) = self.node(k) else {
            return String::new();
        };
        if r.value.is_null() {
            return String::new();
        }
        unsafe { CStr::from_ptr(r.value) }
            .to_string_lossy()
            .into_owned()
    }
    fn item(&self) -> Item {
        let mut text = self.get("text");
        let verify = self.get("verify");
        let kind = self.get("kind");
        let agent = matches!(verify.as_str(), "4" | "5");
        if agent && text.starts_with("agent-goal ") {
            text.drain(..11);
        }
        if let Some(i) = text.find("\n#skill:") {
            text.truncate(i)
        }
        if verify == "3" {
            text = "智能体任务".into()
        }
        if verify == "2" {
            text = "扩展任务".into()
        }
        if kind == "file" && text.starts_with('{') {
            text = "工作区文件操作".into()
        }
        Item {
            id: self.get("id"),
            kind,
            state: self.get("state"),
            text,
            output: self.get("output"),
            agent,
            summary: false,
            job_id: self.get("job_id"),
            request_id: self.get("request_id"),
            action: self.get("action"),
            progress: self.get("progress"),
            photo: self.get("photo"),
            steps: self.get("steps"),
            trace: self.get("trace"),
            question: self.get("question"),
            has_steps: self.get("has_steps") == "1",
        }
    }
    fn items(&self, name: &str, max: usize) -> Res<Vec<Item>> {
        let a = self
            .node(name)
            .filter(|r| r.kind == 32)
            .ok_or(UNAVAILABLE)?;
        let mut p = a.child;
        let mut out = Vec::new();
        while let Some(r) = unsafe { p.as_ref() } {
            if out.len() >= max {
                break;
            }
            let mut row = r.item();
            row.summary = name == "jobs";
            if valid(&row.id) {
                out.push(row)
            }
            p = r.next;
        }
        Ok(out)
    }
}
struct Api {
    parse: unsafe extern "C" fn(*const c_char, *mut *const c_char, i32) -> *mut Raw,
    free: unsafe extern "C" fn(*mut Raw),
}
impl Api {
    fn open() -> Option<Self> {
        unsafe {
            let lib = Dyn::open(c"libcjson.so.1")?;
            Some(Self {
                parse: lib.get(c"cJSON_ParseWithOpts")?,
                free: lib.get(c"cJSON_Delete")?,
            })
        }
    }
    fn json<T>(&self, raw: &[u8], f: impl FnOnce(&Raw) -> Res<T>) -> Res<T> {
        let c = CString::new(raw).map_err(|_| UNAVAILABLE)?;
        let p = unsafe { (self.parse)(c.as_ptr(), std::ptr::null_mut(), 1) };
        let item = unsafe { p.as_ref() }.ok_or(UNAVAILABLE)?;
        let result = if item.kind != 64 {
            Err(UNAVAILABLE)
        } else if item.node("error").is_some() {
            // A generic backend exception does not prove a failed write.
            match item.get("error").as_str() {
                "" | "操作未完成，请检查文件及服务状态" => Err(UNAVAILABLE),
                _ => Err(REFUSED),
            }
        } else {
            f(item)
        };
        unsafe { (self.free)(p) }
        result
    }
    fn policy(&self, bytes: &[u8]) -> bool {
        if bytes.windows(6).any(|v| v == b"\\u0000") {
            return false;
        }
        self.json(bytes, |r| {
            let mut keys = std::collections::BTreeSet::new();
            let mut p = r.child;
            while let Some(item) = unsafe { p.as_ref() } {
                if item.key.is_null()
                    || !keys.insert(unsafe { CStr::from_ptr(item.key) }.to_bytes())
                {
                    return Ok(false);
                }
                p = item.next;
            }
            Ok(r.get("mode") == "full" && r.node("grants").is_none_or(|g| g.kind == 32))
        })
        .unwrap_or(false)
    }
    fn full(&self, sid: &str) -> bool {
        if !valid(sid) {
            return false;
        }
        let path = format!("{STORE}/execution-{sid}.json");
        let file = match OpenOptions::new()
            .read(true)
            .custom_flags(0x20000 | 0x800)
            .open(&path)
        {
            Ok(f) => f,
            Err(e) => return e.kind() == std::io::ErrorKind::NotFound,
        };
        let Ok(st) = file.metadata() else {
            return false;
        };
        if st.uid() != 0 || !st.is_file() || st.len() > 16384 || st.mode() & 0o022 != 0 {
            return false;
        }
        let mut bytes = Vec::new();
        if file.take(16385).read_to_end(&mut bytes).is_err() || bytes.len() > 16384 {
            return false;
        }
        self.policy(&bytes)
    }
    // Read the desktop's tiny shared selection on the existing worker refresh.
    // No bridge process or additional timer is needed for the header.
    fn skin_at(&self, root: &std::path::Path) -> Option<usize> {
        let read = |name: &str, limit: u64| -> Option<usize> {
            let f = OpenOptions::new()
                .read(true)
                .custom_flags(0x20000 | 0x800)
                .open(root.join(name))
                .ok()?;
            let stat = f.metadata().ok()?;
            if !stat.is_file() || stat.len() > limit || stat.mode() & 0o022 != 0 {
                return None;
            }
            let mut data = Vec::new();
            f.take(limit + 1).read_to_end(&mut data).ok()?;
            if data.len() as u64 > limit {
                return None;
            }
            self.json(&data, |r| {
                let v = r.node("skin").ok_or(UNAVAILABLE)?;
                if v.kind != 8 || !(0..6).contains(&v.integer) || v.number != f64::from(v.integer) {
                    return Err(UNAVAILABLE);
                }
                Ok(v.integer as usize)
            })
            .ok()
        };
        read("pet-skin.json", 128).or_else(|| read("pet.json", 4096))
    }
    fn task(&self, sid: &str, id: &str) -> Res<Item> {
        if !valid(sid) || !valid(id) {
            return Err(UNAVAILABLE);
        }
        let body = format!(r#"{{"_sid":"{sid}","op":"get","id":"{id}"}}"#);
        self.json(&http("tasks", &body)?, |r| {
            let row = r.item();
            if row.id != id || r.get("sid") != sid {
                return Err(UNAVAILABLE);
            }
            Ok(row)
        })
    }
    fn process(&self, req: Request) -> Res<Response> {
        match req {
            Request::Tool(call) => reads::process(self, call).map(Response::Tool),
            Request::Refresh(all) => {
                let mut data = self.json(
                    &http("timeline", r#"{"summary":"yes","turns":"yes"}"#)?,
                    |r| {
                        let session = r.node("session").ok_or(UNAVAILABLE)?;
                        let sid = session.get("id");
                        if !valid(&sid) {
                            return Err(UNAVAILABLE);
                        }
                        Ok(Snapshot {
                            skin: self
                                .skin_at(std::path::Path::new("/var/lib/minicpm-go-ui"))
                                .or(Some(0)),
                            full: self.full(&sid),
                            sid,
                            name: session.get("name"),
                            key: r.get("key") == "yes",
                            events: r.items("events", 24)?,
                            jobs: r.items("jobs", 12)?,
                        })
                    },
                )?;
                if all {
                    let body = format!(r#"{{"_sid":"{}","op":"list","summary":"yes"}}"#, data.sid);
                    data.jobs = self.json(&http("tasks", &body)?, |r| r.items("jobs", 80))?;
                }
                Ok(Response::Refresh(data, all))
            }
            Request::Detail(sid, id) => match self.task(&sid, &id) {
                Ok(row) => Ok(Response::Detail(sid, row)),
                // The active session may have changed on another client.
                Err(REFUSED) => match self.process(Request::Refresh(false))? {
                    Response::Refresh(data, _) if data.sid != sid => {
                        Ok(Response::Refresh(data, false))
                    }
                    _ => Err("任务已改变，请返回列表"),
                },
                Err(err) => Err(err),
            },
            Request::Send(goal) => {
                let wire = goal.wire(self.full(&goal.sid))?;
                let read_ack = |raw: &[u8]| -> Res<String> {
                    self.json(raw, |r| {
                        let id = r.get("id");
                        if r.get("request_id") != goal.request_id
                            || !valid(&id)
                            || goal.reply.as_ref().is_some_and(|r| r.id != id)
                        {
                            return Err(UNCERTAIN);
                        }
                        Ok(id)
                    })
                    .map_err(|err| if err == REFUSED { REFUSED } else { UNCERTAIN })
                };
                if goal.reconcile {
                    let query = format!(
                        r#"{{"_sid":"{}","op":"lookup","request_id":"{}"}}"#,
                        goal.sid, goal.request_id
                    );
                    match read_ack(&http("agent", &query).map_err(|_| UNCERTAIN)?) {
                        Ok(id) => return Ok(Response::Sent(id)),
                        Err(REFUSED) => (), // The daemon will also check the id inside its write transaction.
                        Err(e) => return Err(e),
                    }
                }
                if let Some(row) = &goal.reply {
                    let latest = self.task(&goal.sid, &row.id)?;
                    if *row != latest {
                        return Err("任务已改变，请重新打开任务");
                    }
                    if self.full(&goal.sid) != goal.full {
                        return Err("权限已更改，请重新核对");
                    }
                }
                let raw = http("agent", &wire).map_err(|_| UNCERTAIN)?;
                read_ack(&raw).map(Response::Sent)
            }
            Request::Question(sid, id) => {
                let item = self.task(&sid, &id)?;
                if !item.waiting() {
                    return Err("任务已改变，请刷新");
                }
                Ok(Response::Question(sid, item))
            }
            Request::Cancel(sid, id) => {
                if !valid(&sid) || !valid(&id) {
                    return Err(UNAVAILABLE);
                }
                let body = format!(r#"{{"_sid":"{sid}","op":"cancel","id":"{id}"}}"#);
                self.json(&http("tasks", &body)?, |_| Ok(()))?;
                Ok(Response::Changed(sid, id, "已停止任务".into()))
            }
            Request::Check(sid, id) => {
                if !valid(&sid) || !valid(&id) {
                    return Err(UNAVAILABLE);
                }
                let body = format!(r#"{{"_sid":"{sid}","op":"photo-check","id":"{id}"}}"#);
                let text = self.json(&http("agent", &body)?, |r| Ok(r.get("text")))?;
                Ok(Response::Changed(sid, id, text))
            }
            Request::Log(sid, id) => {
                if !valid(&id) || !valid(&sid) {
                    return Err(UNAVAILABLE);
                }
                let body = format!(r#"{{"_sid":"{sid}","op":"log","id":"{id}"}}"#);
                let text = self.json(&http("agent", &body)?, |r| Ok(r.get("text")))?;
                Ok(Response::Log(id, text))
            }
        }
    }
}

#[test]
fn policy_is_fail_closed() {
    let api = Api::open().unwrap();
    assert!(api.policy(br#"{"mode":"full","grants":[]}"#));
    for doc in [
        r#"{"mode":"full","mode":"ask"}"#,
        r#"{"mode":"full\u0000x"}"#,
        r#"{"mode":"full"}oops"#,
        r#"{"mode":"full","grants":{}}"#,
        r#"{"mode":"ask"}"#,
    ] {
        assert!(!api.policy(doc.as_bytes()));
    }
}

fn http(route: &str, body: &str) -> Res<Vec<u8>> {
    if !matches!(
        route,
        "timeline" | "tasks" | "agent" | "sessions" | "info" | "background" | "files"
    ) {
        return Err(UNAVAILABLE);
    }
    let token = OpenOptions::new()
        .read(true)
        .custom_flags(0x20000 | 0x800)
        .open(format!("{STORE}/admin.token"))
        .map_err(|_| UNAVAILABLE)?;
    let meta = token.metadata().map_err(|_| UNAVAILABLE)?;
    if !meta.is_file() || meta.len() > 256 || meta.mode() & 0o007 != 0 {
        return Err(UNAVAILABLE);
    }
    let mut secret = String::new();
    token
        .take(257)
        .read_to_string(&mut secret)
        .map_err(|_| UNAVAILABLE)?;
    let key = secret.trim();
    if !(16..=256).contains(&key.len()) || !key.bytes().all(|c| c.is_ascii_graphic()) {
        return Err(UNAVAILABLE);
    }
    let addr = SocketAddr::from(([127, 0, 0, 1], 18766));
    let deadline = Duration::from_secs(3);
    let mut socket = TcpStream::connect_timeout(&addr, deadline).map_err(|_| UNAVAILABLE)?;
    socket
        .set_read_timeout(Some(deadline))
        .map_err(|_| UNAVAILABLE)?;
    socket
        .set_write_timeout(Some(deadline))
        .map_err(|_| UNAVAILABLE)?;
    let request=format!("POST /v1/{route} HTTP/1.1\r\nHost: 127.0.0.1\r\nX-Go-Token: {key}\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",body.len());
    socket
        .write_all(request.as_bytes())
        .map_err(|_| UNAVAILABLE)?;
    let mut buf = Vec::new();
    socket
        .take(LIMIT + 1)
        .read_to_end(&mut buf)
        .map_err(|_| UNAVAILABLE)?;
    decode_response(buf)
}

fn decode_response(mut buf: Vec<u8>) -> Res<Vec<u8>> {
    // reactor26 encodes an application rejection as HTTP 400 + JSON.
    // Pass only a complete error envelope to Api::json; a truncated ACK
    // or malformed response must remain uncertain for write operations.
    let rejected = buf.starts_with(b"HTTP/1.1 400 ");
    if buf.len() as u64 > LIMIT || !(rejected || buf.starts_with(b"HTTP/1.1 200 ")) {
        return Err(UNAVAILABLE);
    }
    let end = buf
        .windows(4)
        .position(|s| s == b"\r\n\r\n")
        .ok_or(UNAVAILABLE)?;
    let size = std::str::from_utf8(&buf[..end])
        .ok()
        .and_then(|h| {
            h.lines()
                .find_map(|l| l.strip_prefix("Content-Length: ")?.parse::<usize>().ok())
        })
        .ok_or(UNAVAILABLE)?;
    if size != buf.len() - end - 4 {
        return Err(UNAVAILABLE);
    }
    buf.drain(..end + 4);
    if rejected && !buf.starts_with(br#"{"error":"#) {
        return Err(UNAVAILABLE);
    }
    Ok(buf)
}

#[test]
fn local_daemon_rejection_is_distinct_from_an_uncertain_ack() {
    let api = Api::open().unwrap();
    let read = |status, body: &str, extra: usize| {
        let wire = format!(
            "HTTP/1.1 {status} Error\r\nContent-Length: {}\r\n\r\n{body}",
            body.len() + extra
        );
        api.json(&decode_response(wire.into_bytes())?, |r| Ok(r.get("id")))
    };
    assert_eq!(read(200, r#"{"id":"81"}"#, 0), Ok("81".into()));
    assert_eq!(
        read(400, r#"{"error":"会话已切换，请在当前会话重试"}"#, 0),
        Err(REFUSED)
    );
    assert_eq!(
        read(400, r#"{"error":"操作未完成，请检查文件及服务状态"}"#, 0),
        Err(UNAVAILABLE)
    );
    for (status, body, extra) in [
        (400, r#"{"id":"1"}"#, 0),
        (400, r#"{"error":"x"}"#, 2),
        (400, r#"{"error":"x""#, 0),
        (503, r#"{"error":"busy"}"#, 0),
    ] {
        assert_eq!(read(status, body, extra), Err(UNAVAILABLE));
    }
}

pub fn start(demo: bool) -> Option<Worker> {
    let (tx, queue) = mpsc::channel();
    let (done, rx) = mpsc::channel();
    let api = Api::open()?;
    std::thread::Builder::new()
        .name("ui53-queue".into())
        .stack_size(256 * 1024)
        .spawn(move || {
            while let Ok(req) = queue.recv() {
                let result = if demo { sample(req) } else { api.process(req) };
                if done.send(result).is_err() {
                    break;
                }
            }
        })
        .ok()?;
    Some(Worker { tx, rx })
}
fn demo_task() -> Item {
    Item {
        id: "37".into(),
        kind: "chat".into(),
        agent: true,
        text: "用代码计算 1 到 20 的和，并保存结果。".into(),
        state: "running".into(),
        output: "正在检查文件内容".into(),
        ..Default::default()
    }
}
fn sample(req: Request) -> Res<Response> {
    match req {
        Request::Tool(call) => Ok(Response::Tool(bridge::demo(call))),
        Request::Refresh(all) => Ok(Response::Refresh(
            Snapshot {
                skin: Some(4),
                sid: "4".into(),
                name: "松果实验室".into(),
                full: true,
                key: true,
                events: vec![
                    Item {
                        id: "12".into(),
                        kind: "assistant".into(),
                        text: "总和是 210。计算过程和运行结果都已保存在 sum.txt。".into(),
                        ..Item::default()
                    },
                    Item {
                        id: "11".into(),
                        kind: "user".into(),
                        text: "用代码计算 1 到 20 的和，并保存结果。".into(),
                        ..Item::default()
                    },
                ],
                jobs: vec![demo_task()],
            },
            all,
        )),
        Request::Detail(sid, id) => Ok(Response::Detail(sid, Item { id, ..demo_task() })),
        Request::Log(_, id) => Ok(Response::Log(id, "#37 · 1.1  terminal  done  80 ms".into())),
        Request::Send(goal) => {
            goal.wire(true)?;
            Ok(Response::Sent("37".into()))
        }
        Request::Cancel(sid, id) | Request::Check(sid, id) => {
            Ok(Response::Changed(sid, id, "已更新".into()))
        }
        Request::Question(sid, id) => Ok(Response::Question(sid, Item { id, ..demo_task() })),
    }
}

#[cfg(test)]
#[test]
fn selection_prefers_shared_profile_and_ignores_bad_values() {
    use std::{fs, os::unix::fs::symlink};
    let dir = std::env::temp_dir().join(format!("go-avatar-{}", std::process::id()));
    fs::create_dir(&dir).unwrap();
    let s = dir.join("pet-skin.json");
    let old = dir.join("pet.json");
    let api = Api::open().unwrap();
    assert_eq!(api.skin_at(&dir), None);
    fs::write(&old, r#"{"skin":2}"#).unwrap();
    for kind in 0..6 {
        fs::write(&s, format!(r#"{{"skin":{kind}}}"#)).unwrap();
        assert_eq!(api.skin_at(&dir), Some(kind));
    }
    for raw in [
        "",
        "{",
        r#"{"skin":false}"#,
        r#"{"skin":"5"}"#,
        r#"{"skin":8}"#,
        r#"{"skin":1.2}"#,
    ] {
        fs::write(&s, raw).unwrap();
        assert_eq!(api.skin_at(&dir), Some(2));
    }
    fs::remove_file(&s).unwrap();
    symlink(&old, &s).unwrap();
    fs::write(&old, r#"{"skin":-1}"#).unwrap();
    assert_eq!(api.skin_at(&dir), None);
    fs::remove_file(s).unwrap();
    fs::remove_file(old).unwrap();
    fs::remove_dir(dir).unwrap();
}
