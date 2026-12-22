//! Bounded loopback I/O. Only the owner thread can call go_api or advance jobs.
use super::{go_api, invalid, Result, ROOT};
use std::{
    ffi::{CStr, CString},
    fs::File,
    io::{self, Read, Write},
    net::{TcpListener, TcpStream},
    os::fd::AsRawFd,
    time::{Duration, Instant},
};

const SLOTS: usize = 8;
const QUANTUM: usize = 65536;
const HEADER: usize = 8192;
const MAX_BODY: usize = 3_000_000;
const MAX_QUEUED: usize = 8 * 1024 * 1024;
const IN: i16 = 1;
const OUT: i16 = 4;
#[repr(C)]
#[derive(Default, Copy, Clone)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}
extern "C" {
    fn poll(fds: *mut PollFd, count: usize, timeout: i32) -> i32;
}

struct Peer {
    socket: TcpStream,
    data: Vec<u8>,
    deadline: Instant,
    limit: Instant,
    request: Option<Request>,
    write_pos: Option<usize>,
    file: Option<File>,
}
enum Request {
    Static(&'static str, &'static str),
    Api {
        start: usize,
        end: usize,
        admin: bool,
        denied: bool,
        path: CString,
    },
    TooLarge,
}

fn parse(text: &str, key: &str, voice: &str) -> Result<Request> {
    let mut lines = text.lines();
    let mut first = lines.next().ok_or_else(invalid)?.split_whitespace();
    let method = first.next().ok_or_else(invalid)?;
    let path = first.next().ok_or_else(invalid)?;
    if method == "GET" {
        match path {
            "/" => return Ok(Request::Static("index.html", "text/html; charset=utf-8")),
            "/ui.js" => {
                return Ok(Request::Static(
                    "ui.js",
                    "application/javascript; charset=utf-8",
                ))
            }
            _ => {}
        }
    }
    let mut len = None;
    let mut auth = None;
    for line in lines {
        let (name, value) = line.split_once(':').ok_or_else(invalid)?;
        if name.eq_ignore_ascii_case("transfer-encoding") {
            return Err(invalid());
        }
        if name.eq_ignore_ascii_case("content-length") {
            if len.is_some() {
                return Err(invalid());
            }
            len = Some(value.trim().parse::<usize>().map_err(|_| invalid())?);
        }
        if name.eq_ignore_ascii_case("x-go-token") {
            if auth.replace(value.trim()).is_some() {
                return Err(invalid());
            }
        }
    }
    let admin = auth == Some(key);
    let denied = method != "POST" || !path.starts_with("/v1/") || (!admin && auth != Some(voice));
    let count = len.unwrap_or(0);
    if count > if admin { MAX_BODY } else { 24000 } {
        return Ok(Request::TooLarge);
    }
    let start = text.len() + 4;
    Ok(Request::Api {
        start,
        end: start + count,
        admin,
        denied,
        path: CString::new(path.strip_prefix("/v1/").unwrap_or_default())?,
    })
}

impl Peer {
    fn new(socket: TcpStream) -> Result<Self> {
        socket.set_nonblocking(true)?;
        let now = Instant::now();
        Ok(Self {
            socket,
            data: Vec::with_capacity(2048),
            request: None,
            deadline: now + Duration::from_secs(2),
            limit: now + Duration::from_secs(6),
            write_pos: None,
            file: None,
        })
    }
    fn headers(&mut self, code: u16, typ: &str, len: usize) -> Result<()> {
        let status = if code == 200 { "OK" } else { "Error" };
        let now = Instant::now();
        self.deadline = now + Duration::from_secs(3);
        self.limit = now + Duration::from_secs(12);
        self.write_pos = Some(0);
        self.data = Vec::with_capacity(512);
        write!(self.data,"HTTP/1.1 {code} {status}\r\nConnection: close\r\nContent-Type: {typ}\r\nContent-Length: {len}\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\nContent-Security-Policy: default-src 'self'; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'\r\n\r\n")
    }
    fn json(&mut self, code: u16, body: &[u8]) -> Result<()> {
        self.headers(code, "application/json", body.len())?;
        self.data.extend_from_slice(body);
        Ok(())
    }
    fn file(&mut self, name: String, typ: &str, max: u64) -> Result<()> {
        let f = File::open(name)?;
        let m = f.metadata()?;
        if !m.is_file() || m.len() > max {
            return Err(invalid());
        }
        self.headers(200, typ, m.len() as usize)?;
        self.file = Some(f);
        Ok(())
    }
    fn dispatch(&mut self, r: Request) -> Result<()> {
        match r {
            Request::Static(file, ty) => self.file(format!("{ROOT}/web/{file}"), ty, 1024 * 1024),
            Request::TooLarge => self.json(413, br#"{"error":"too large"}"#),
            Request::Api { denied: true, .. } => self.json(403, br#"{"error":"private API"}"#),
            Request::Api {
                start,
                end,
                path,
                admin,
                ..
            } => {
                let raw = if start == end {
                    "{}"
                } else {
                    std::str::from_utf8(&self.data[start..end]).map_err(|_| invalid())?
                };
                if raw.contains("\\u0000") || raw.contains('\0') {
                    return self.json(400, br#"{"error":"invalid NUL"}"#);
                }
                let body = CString::new(raw)?;
                // The C++ response is borrowed only until the next call. Copy it now.
                let response =
                    unsafe { CStr::from_ptr(go_api(path.as_ptr(), body.as_ptr(), admin)) }
                        .to_bytes();
                if admin && response.starts_with(b"audio:") {
                    let id = std::str::from_utf8(&response[6..])
                        .ok()
                        .and_then(|s| s.parse::<u64>().ok())
                        .ok_or_else(invalid)?;
                    return self.file(format!("audio-{id}.wav"), "audio/wav", 12 * 1024 * 1024);
                }
                self.json(
                    if response.starts_with(br#"{"error":"#) {
                        400
                    } else {
                        200
                    },
                    response,
                )
            }
        }
    }
    // Work per socket per poll is bounded, even if it remains readable.
    fn read_ready(&mut self, key: &str, voice: &str, remaining: usize) -> Result<()> {
        let mut block = [0u8; 8192];
        let mut budget = QUANTUM;
        while budget > 0 {
            let n = match self.socket.read(&mut block) {
                Ok(0) => return Err(invalid()),
                Ok(n) => n,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(()),
                Err(e) => return Err(e),
            };
            self.deadline = Instant::now() + Duration::from_secs(2);
            budget = budget.saturating_sub(n);
            let prev = self.data.len();
            if prev + n > remaining {
                return self.json(503, br#"{"error":"busy"}"#);
            }
            self.data.extend_from_slice(&block[..n]);
            if self.request.is_none() {
                let from = prev.saturating_sub(3);
                if let Some(pos) = self.data[from..].windows(4).position(|s| s == b"\r\n\r\n") {
                    let sep = pos + from;
                    if sep > HEADER {
                        return Err(invalid());
                    }
                    let text = std::str::from_utf8(&self.data[..sep]).map_err(|_| invalid())?;
                    self.request = Some(parse(text, key, voice)?);
                } else if self.data.len() > HEADER + 3 {
                    return Err(invalid());
                }
            }
            match self.request.as_ref() {
                None => continue,
                Some(Request::Api { end, .. }) if self.data.len() < *end => continue,
                _ => {
                    let req = self.request.take().ok_or_else(invalid)?;
                    return self.dispatch(req);
                }
            }
        }
        Ok(())
    }
    fn write_ready(&mut self) -> Result<bool> {
        let mut budget = QUANTUM;
        while budget > 0 {
            let pos = self.write_pos.ok_or_else(invalid)?;
            if self.data.len() == pos {
                let Some(file) = &mut self.file else {
                    return Ok(false);
                };
                self.data.resize(16384, 0);
                let n = file.read(&mut self.data)?;
                if n == 0 {
                    return Ok(false);
                }
                self.data.truncate(n);
                self.write_pos = Some(0);
                continue;
            }
            match self
                .socket
                .write(&self.data[pos..self.data.len().min(pos + budget)])
            {
                Ok(0) => return Ok(false),
                Ok(n) => {
                    self.deadline = Instant::now() + Duration::from_secs(3);
                    self.write_pos = Some(pos + n);
                    budget -= n;
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(true),
                Err(e) => return Err(e),
            }
        }
        Ok(true)
    }
}

pub struct Reactor {
    peers: [Option<Peer>; SLOTS],
}
impl Reactor {
    pub fn new() -> Self {
        Self {
            peers: std::array::from_fn(|_| None),
        }
    }
    pub fn pump(
        &mut self,
        listener: &TcpListener,
        key: &str,
        voice: &str,
        next: Instant,
    ) -> Result<()> {
        let mut fds = [PollFd {
            fd: -1,
            ..Default::default()
        }; SLOTS + 1];
        let mut due = next;
        if self.peers.iter().any(Option::is_none) {
            fds[0] = PollFd {
                fd: listener.as_raw_fd(),
                events: IN,
                revents: 0,
            };
        }
        for (i, peer) in self.peers.iter().enumerate() {
            if let Some(p) = peer {
                fds[i + 1] = PollFd {
                    fd: p.socket.as_raw_fd(),
                    events: if p.write_pos.is_none() { IN } else { OUT },
                    revents: 0,
                };
                due = due.min(p.limit).min(p.deadline);
            }
        }
        let wait = due.saturating_duration_since(Instant::now());
        let ms = wait.as_nanos().div_ceil(1_000_000).min(350) as i32;
        if unsafe { poll(fds.as_mut_ptr(), fds.len(), ms) } >= 0 {
            for i in 0..SLOTS {
                let flags = fds[i + 1].revents;
                let held: usize = self
                    .peers
                    .iter()
                    .enumerate()
                    .filter_map(|(j, x)| {
                        if j != i {
                            x.as_ref().map(|v| v.data.len())
                        } else {
                            None
                        }
                    })
                    .sum();
                let Some(p) = self.peers[i].as_mut() else {
                    continue;
                };
                let now = Instant::now();
                let mut keep = now < p.deadline && now < p.limit;
                if keep && flags != 0 {
                    if p.write_pos.is_none() {
                        keep = flags & IN != 0
                            && p.read_ready(key, voice, MAX_QUEUED.saturating_sub(held))
                                .is_ok();
                    }
                    if keep && p.write_pos.is_some() {
                        keep = p.write_ready().unwrap_or(false);
                    }
                }
                if !keep {
                    self.peers[i] = None
                }
            }
            if fds[0].revents & IN != 0 {
                for slot in self.peers.iter_mut().filter(|p| p.is_none()) {
                    match listener.accept() {
                        Ok((s, _)) => *slot = Peer::new(s).ok(),
                        Err(e)
                            if matches!(
                                e.kind(),
                                io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                            ) =>
                        {
                            break
                        }
                        Err(e) if e.kind() == io::ErrorKind::ConnectionAborted => continue,
                        Err(e) => return Err(e),
                    }
                }
            }
        } else {
            let e = io::Error::last_os_error();
            if e.kind() != io::ErrorKind::Interrupted {
                return Err(e);
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn request(headers: &str) -> Result<Request> {
        parse(
            &format!("POST /v1/tasks HTTP/1.1\r\n{headers}"),
            "owner",
            "speech",
        )
    }

    #[test]
    fn access_levels_and_unknown_token() {
        assert!(matches!(
            request("X-go-token: owner"),
            Ok(Request::Api {
                admin: true,
                denied: false,
                ..
            })
        ));
        assert!(matches!(
            request("X-go-token: speech"),
            Ok(Request::Api {
                admin: false,
                denied: false,
                ..
            })
        ));
        assert!(matches!(
            request("X-go-token: unknown"),
            Ok(Request::Api { denied: true, .. })
        ));
    }

    #[test]
    fn voice_payload_limit_and_ambiguous_headers() {
        assert!(matches!(
            request("X-go-token: speech\r\nContent-Length: 24001"),
            Ok(Request::TooLarge)
        ));
        assert!(matches!(
            request("X-go-token: owner\r\nContent-Length: 24001"),
            Ok(Request::Api { denied: false, .. })
        ));
        assert!(request("X-go-token: speech\r\nx-go-token: owner").is_err());
        assert!(request("Content-length: 7\r\nCONTENT-LENGTH: 1").is_err());
        assert!(request("Transfer-Encoding: chunked").is_err());
    }
}
