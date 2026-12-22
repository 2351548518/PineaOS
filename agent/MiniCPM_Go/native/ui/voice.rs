//! Native call controls. Only a transient, headless media process can own
//! recording. Closing a page releases its foreground call, never an existing
//! systemd background call. Subtitles are display data, never commands.
use crate::Canvas;
use std::{
    io,
    os::{fd::OwnedFd, unix::net::UnixDatagram},
    path::Path,
    process::{Child, Command, Stdio},
    thread,
    time::{Duration, Instant},
};

mod view;
const APP: &str = "/maixapp/apps/minicpm_go";

fn bridge() -> Command {
    let mut cmd = Command::new("/usr/local/bin/python3");
    cmd.current_dir(APP)
        .args(["-I", "-B", "-u", "/maixapp/apps/minicpm_go/headless54.py"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    cmd
}

pub fn collect(demo: bool) {
    if !demo && Path::new("/run/pineadesk/go-handoff").is_file() {
        let _ = thread::Builder::new().name("go-receipt".into()).spawn(|| {
            let _ = bridge().arg("collect").status();
        });
    }
}

#[derive(Debug, PartialEq)]
pub enum Action {
    Desktop,
    Open(String),
    Sequence(String),
}

#[derive(Copy, Clone, PartialEq, Debug)]
enum Phase {
    Connecting,
    Consent,
    Live,
    Playback,
    Background,
    Review,
    Waiting,
    Error,
    Done,
}
#[derive(Copy, Clone, PartialEq, Debug)]
enum Button {
    Back,
    Mute,
    Interrupt,
    Start,
    End,
    StopBg,
    Previous,
    Next,
    Approve,
}

struct Channel {
    socket: UnixDatagram,
    child: Option<Child>,
}

impl Channel {
    fn open(mode: &str, sid: &str) -> io::Result<Self> {
        let (socket, peer) = UnixDatagram::pair()?;
        socket.set_nonblocking(true)?;
        let child = bridge()
            .args([mode, sid])
            .arg(std::process::id().to_string())
            .stdin(Stdio::from(OwnedFd::from(peer)))
            .spawn()?;
        Ok(Self {
            socket,
            child: Some(child),
        })
    }
}

impl Drop for Channel {
    fn drop(&mut self) {
        let _ = self.socket.send(b"quit");
        let Some(mut child) = self.child.take() else {
            return;
        };
        if matches!(child.try_wait(), Ok(Some(_))) {
            return;
        }
        // Wait in a reaper, so the desktop never stalls on ALSA/network I/O.
        // The peer also checks its parent pid if the client is killed.
        let _ = thread::Builder::new()
            .name("go-audio-close".into())
            .spawn(move || {
                let _ = child.wait();
            });
    }
}

pub struct Voice {
    channel: Option<Channel>,
    mode: String,
    video_sid: String,
    phase: Phase,
    status: String,
    elapsed: u32,
    meter: i32,
    muted: bool,
    caption: String,
    agent: String,
    review: Vec<String>,
    page: usize,
    action: Option<Action>,
    since: Instant,
    demo: bool,
}

impl Voice {
    pub fn new() -> Self {
        Self {
            channel: None,
            mode: String::new(),
            video_sid: String::new(),
            phase: Phase::Done,
            status: String::new(),
            elapsed: 0,
            meter: -1,
            muted: false,
            caption: String::new(),
            agent: String::new(),
            review: Vec::new(),
            page: 0,
            action: None,
            since: Instant::now(),
            demo: false,
        }
    }

    pub fn start(&mut self, mode: &str, sid: &str, demo: bool) -> Result<(), &'static str> {
        let playback = mode.strip_prefix("play:").is_some_and(|id| {
            !id.is_empty() && id.len() <= 18 && id.bytes().all(|b| b.is_ascii_digit())
        });
        if !playback
            && !matches!(
                mode,
                "voice" | "video" | "casual" | "background" | "start-bg"
            )
        {
            return Err("语音模式不支持");
        }
        if mode != "background"
            && !demo
            && (sid.is_empty() || sid.len() > 20 || !sid.bytes().all(|b| b.is_ascii_digit()))
        {
            return Err("请等待会话加载完成");
        }
        if self.channel.is_some() {
            return Err("请先结束当前语音");
        }
        *self = Self::new();
        self.mode = mode.into();
        self.demo = demo;
        self.status = "正在连接".into();
        // Opening a video consent sheet must not acquire a camera, create a
        // Python process, or read any account state before explicit approval.
        if mode == "video" {
            self.video_sid = sid.into();
            self.phase = Phase::Consent;
        } else if demo {
            if playback {
                self.phase = Phase::Playback;
            } else if matches!(mode, "start-bg" | "background") {
                self.phase = Phase::Consent;
            } else {
                self.status = "界面预览".into();
                self.phase = Phase::Live;
            }
        } else {
            if std::env::var_os("GO54_NO_CAPTURE").is_some() {
                return Err("此检查不启用音视频设备");
            }
            let sid = if sid.len() <= 20 && sid.bytes().all(|b| b.is_ascii_digit()) {
                sid
            } else {
                ""
            };
            self.channel = Some(Channel::open(mode, sid).map_err(|_| "语音服务启动失败")?);
            self.phase = Phase::Connecting;
        }
        Ok(())
    }

    pub fn take_action(&mut self) -> Option<Action> {
        self.action.take()
    }

    pub fn accepted(&self) {
        if let Some(ch) = &self.channel {
            let _ = ch.socket.send(b"accepted");
        }
    }

    pub fn close(&mut self) {
        self.channel = None;
        self.phase = Phase::Done;
        self.action = None;
        self.video_sid.clear();
        self.review.clear();
        self.caption.clear();
    }

    pub fn finished(&self) -> bool {
        self.phase == Phase::Done
    }

    fn fail(&mut self, why: &str) {
        self.close();
        self.phase = Phase::Error;
        self.status = why.to_owned();
    }

    fn packet(&mut self, raw: &[u8]) -> Option<()> {
        let wire = std::str::from_utf8(raw).ok()?;
        let parts = wire.split('\t').collect::<Vec<_>>();
        match parts.as_slice() {
            ["S", seconds, level, muted, status, text, note] => {
                if !matches!(self.phase, Phase::Connecting | Phase::Live) {
                    return None;
                }
                self.phase = Phase::Live;
                self.elapsed = seconds.parse().ok()?;
                self.meter = level.parse::<i32>().ok()?.clamp(-1, 10);
                self.muted = match *muted {
                    "0" => false,
                    "1" => true,
                    _ => return None,
                };
                self.status = (*status).into();
                if !text.is_empty() {
                    self.caption = (*text).into();
                }
                self.agent = (*note).into();
            }
            ["B", seconds] => {
                if self.phase == Phase::Waiting {
                    return Some(());
                }
                self.phase = Phase::Background;
                self.elapsed = seconds.parse::<u32>().ok()?.min(180);
            }
            ["W", seconds] if self.mode.starts_with("play:") => {
                self.phase = Phase::Playback;
                self.elapsed = seconds.parse().ok()?;
            }
            ["P"] if matches!(self.mode.as_str(), "background" | "start-bg") => {
                self.phase = Phase::Consent;
            }
            ["R", title, detail] if !detail.is_empty() => {
                self.phase = Phase::Review;
                self.status = (*title).into();
                self.review = view::wrap(detail, 25);
                self.page = 0;
            }
            ["D"] => self.phase = Phase::Done,
            ["E", why] => self.fail(why),
            ["H"] => self.action = Some(Action::Desktop),
            ["O", id]
                if !id.is_empty()
                    && id.len() <= 64
                    && id
                        .bytes()
                        .all(|b| b.is_ascii_alphanumeric() || b"_-.".contains(&b)) =>
            {
                self.action = Some(Action::Open((*id).into()));
            }
            ["Q", plan] if valid_plan(plan) => self.action = Some(Action::Sequence((*plan).into())),
            _ => return None,
        }
        self.since = Instant::now();
        Some(())
    }

    pub fn poll(&mut self) -> bool {
        if self.channel.is_none() || self.finished() || self.action.is_some() {
            return false;
        }
        let mut changed = false;
        let mut data = [0; 15_001];
        for _ in 0..12 {
            let Some(ch) = &mut self.channel else {
                break;
            };
            match ch.socket.recv(&mut data) {
                Ok(n) => {
                    changed = true;
                    if n > 15000 || self.packet(&data[..n]).is_none() {
                        self.fail("无法读取语音状态");
                        break;
                    }
                    if self.action.is_some() || self.finished() {
                        break;
                    }
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => {
                    // Let a queued final packet drain before declaring failure.
                    if ch
                        .child
                        .as_mut()
                        .is_some_and(|child| matches!(child.try_wait(), Ok(Some(_))))
                    {
                        if let Ok(n) = ch.socket.recv(&mut data) {
                            if n <= 15000 && self.packet(&data[..n]).is_some() {
                                return true;
                            }
                        }
                        self.fail("语音服务已退出");
                        return true;
                    }
                    break;
                }
                Err(_) => {
                    self.fail("语音连接已断开");
                    return true;
                }
            }
        }
        if matches!(
            self.phase,
            Phase::Connecting | Phase::Waiting | Phase::Live | Phase::Background | Phase::Playback
        ) && self.since.elapsed() > Duration::from_secs(18)
        {
            self.fail("语音服务长时间无响应，请重试");
            return true;
        }
        changed
    }

    fn send(&mut self, cmd: &[u8], waiting: bool) {
        if self.demo {
            if cmd == b"mute" {
                self.muted = !self.muted;
            }
            if waiting {
                self.close();
            }
            return;
        }
        if !self
            .channel
            .as_ref()
            .is_some_and(|ch| ch.socket.send(cmd).is_ok())
        {
            self.fail("操作未送达，请检查通话状态");
        } else if waiting {
            self.phase = if cmd == b"begin" {
                Phase::Connecting
            } else {
                Phase::Waiting
            };
            self.since = Instant::now();
        }
    }

    pub fn press(&mut self, x: i32, y: i32) {
        match self.hit(x, y) {
            Some(Button::Back | Button::End) => self.close(),
            Some(Button::Start) => {
                if self.mode == "video" && !self.demo {
                    if std::env::var_os("GO54_NO_CAPTURE").is_some() {
                        self.fail("此检查不启用音视频设备");
                        return;
                    }
                    match Channel::open("video", &self.video_sid) {
                        Ok(ch) => self.channel = Some(ch),
                        Err(_) => {
                            self.fail("语音服务启动失败");
                            return;
                        }
                    }
                }
                self.send(b"begin", true);
            }
            Some(Button::Mute) => self.send(b"mute", false),
            Some(Button::Interrupt) => self.send(b"interrupt", false),
            Some(Button::StopBg) => self.send(b"end-bg", true),
            Some(Button::Previous) => self.page = self.page.saturating_sub(1),
            Some(Button::Next) => self.page += 1,
            Some(Button::Approve) => self.send(b"approve", true),
            None => (),
        }
    }

    pub fn same_button(&self, x: i32, y: i32, x2: i32, y2: i32) -> bool {
        let a = self.hit(x, y);
        a.is_some() && a == self.hit(x2, y2)
    }
}

fn valid_plan(plan: &str) -> bool {
    let Some((tag, steps)) = plan.split_once('|') else {
        return false;
    };
    plan.len() <= 128
        && tag.len() == 16
        && tag.bytes().all(|b| b.is_ascii_hexdigit())
        && (2..=8).contains(&steps.split(',').count())
        && steps.split(',').all(|s| {
            matches!(
                s,
                "camera" | "snap" | "photos" | "read" | "view" | "settings" | "home" | "pet"
            ) || s
                .strip_prefix("brightness:")
                .and_then(|v| v.parse::<u8>().ok())
                .is_some_and(|v| (10..=100).contains(&v))
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn voice_native_pages() {
        let mut c = Canvas::new();
        let mut v = Voice::new();
        v.start("video", "1", false).unwrap();
        assert!(v.channel.is_none() && v.phase == Phase::Consent);
        v.press(68, 433);
        assert!(v.finished() && v.channel.is_none());
        for mode in [
            "video",
            "casual",
            "start-bg",
            "background",
            "play:9",
            "voice",
        ] {
            v.start(mode, "1", true).unwrap();
            assert!(v.channel.is_none());
            v.draw(&mut c);
        }
        assert!(!v.same_button(36, 433, 500, 433));
        assert!(v.same_button(50, 438, 98, 440));
        v.press(70, 417);
        assert!(v.muted);
        v.packet("S\t3\t8\t0\t回答中\tO camera\t".as_bytes())
            .unwrap();
        assert_eq!(v.meter, 8);
        assert_eq!(v.caption, "O camera");
        assert_eq!(v.take_action(), None);
        v.packet(b"S\t4\t-1\t0\tOK\t\t").unwrap();
        assert_eq!(v.caption, "O camera");
        v.press(532, 429);
        assert!(v.finished());
        assert!(v.start("play:../secret", "1", true).is_err());
    }

    #[test]
    fn voice_review_and_handoff() {
        let mut v = Voice::new();
        let body = "第一步再第二步。".repeat(35);
        v.packet(format!("R\t确认\t{body}").as_bytes()).unwrap();
        assert_eq!(v.review.concat(), body);
        assert_eq!(v.hit(460, 426), Some(Button::Next));
        v.press(460, 426);
        assert_eq!(v.hit(460, 426), Some(Button::Approve));
        assert!(v.packet(b"O\t../foo").is_none());
        assert!(v.packet(b"Q\tbad|camera,snap").is_none());
        assert!(v.packet(b"Q\t0123456789abcdef|camera,invalid").is_none());
        v.packet(b"Q\t0123456789abcdef|settings,brightness:72,home,pet")
            .unwrap();
        assert!(matches!(v.take_action(), Some(Action::Sequence(_))));
        assert_eq!(v.take_action(), None);
    }
}
