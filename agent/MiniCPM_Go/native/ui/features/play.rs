//! Bounded local preview. The producer gets one credit for one 320×240 frame.
use std::{
    io::{self, Read, Write},
    os::{fd::OwnedFd, unix::net::UnixStream},
    process::{Command, Child, Stdio},
    time::{Instant, Duration},
};
use crate::{Canvas, APP, PY, CARD, BG, TEXT, MINT};
const SIZE: usize = 512 + 320 * 240 * 3;
struct Source {
    channel: UnixStream,
    child: Option<Child>,
}
impl Drop for Source {
    fn drop(&mut self) {
        let _ = self.channel.shutdown(std::net::Shutdown::Both);
        if let Some(mut child) = self.child.take() {
            let _ = std::thread::Builder::new()
                .name("lab-close".into())
                .spawn(move || {
                    for _ in 0..40 {
                        if let Ok(Some(_)) = child.try_wait() {
                            return;
                        }
                        std::thread::sleep(Duration::from_millis(75));
                    }
                    let _ = child.kill();
                    let _ = child.wait();
                });
        }
    }
}
pub struct Play {
    source: Option<Source>,
    key: String,
    buf: Vec<u8>,
    used: usize,
    shown: Vec<u8>,
    score: u8,
    at: Instant,
    first: bool,
    second: u64,
    caught: Option<u64>,
    pub done: bool,
    pub error: bool,
}
impl Play {
    pub fn start(key: &str, demo: bool) -> io::Result<Self> {
        let source = if key == "catch" || demo {
            None
        } else {
            if key.len() > 40
                || !key
                    .bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"_:".contains(&b))
            {
                return Err(io::ErrorKind::InvalidInput.into());
            }
            let (mut channel, to) = UnixStream::pair()?;
            channel.set_nonblocking(true)?;
            let child = Command::new(PY)
                .current_dir(APP)
                .args(["-IBu", "lab54.py", key])
                .stdin(Stdio::from(OwnedFd::from(to)))
                .stdout(Stdio::null())
                .stderr(Stdio::null())
                .spawn()?;
            channel.write_all(b"N")?;
            Some(Source {
                channel,
                child: Some(child),
            })
        };
        Ok(Self {
            key: key.split(':').next().unwrap_or_default().into(),
            source,
            score: 0,
            at: Instant::now(),
            buf: vec![0; SIZE],
            shown: vec![0; SIZE],
            first: key != "catch",
            used: 0,
            second: 0,
            caught: None,
            done: false,
            error: false,
        })
    }
    pub fn result(&self) -> Option<String> {
        if self.error || self.first || self.key != "catch" && self.score == 0 {
            return None;
        }
        Some(format!("{}:{}", self.key, self.score))
    }
    fn target(&self) -> (i32, i32) {
        let n = self.second as i32 / 2;
        (82 + (n * 239 + 34) % 466, 148 + (n * 97 + 11) % 181)
    }
    pub fn tap(&mut self, x: i32, y: i32, xx: i32, yy: i32) {
        if y >= 399 && yy >= 399 {
            self.done = true;
            return;
        }
        if self.key != "catch" || self.caught == Some(self.second / 2) {
            return;
        }
        let (a, b) = self.target();
        if (x - a).abs() < 47 && (y - b).abs() < 47 && (xx - a).abs() < 47 && (yy - b).abs() < 47 {
            self.score += 1;
            self.caught = Some(self.second / 2)
        }
    }
    pub fn tick(&mut self) -> bool {
        let sec = self.at.elapsed().as_secs();
        let mut dirty = sec != self.second;
        self.second = sec;
        if sec
            >= if self.key == "catch" {
                20
            } else if self.first {
                16
            } else {
                90
            }
        {
            self.done = true;
            return true;
        }
        if let Some(link) = &mut self.source {
            match link.channel.read(&mut self.buf[self.used..]) {
                Ok(0) => {
                    self.error = true;
                    self.done = true;
                }
                Ok(n) => {
                    self.used += n;
                    if self.used == SIZE {
                        if self.first {
                            self.first = false;
                            self.at = Instant::now();
                            self.second = 0
                        }
                        self.score = (self.score + u8::from(self.buf[0] == 1)).min(12);
                        if self.key == "peek" && self.score >= 3 {
                            self.done = true
                        }
                        std::mem::swap(&mut self.buf, &mut self.shown);
                        self.used = 0;
                        dirty = true;
                        if link.channel.write_all(b"N").is_err() {
                            self.done = true;
                            self.error = true
                        }
                    }
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => (),
                Err(_) => {
                    self.error = true;
                    self.done = true;
                }
            }
        }
        dirty
    }
    pub fn draw(&self, c: &mut Canvas) {
        c.rect(0, 0, 640, 480, 0, BG);
        let catch = self.key == "catch";
        c.rect(0, 0, 640, 75, 0, CARD);
        c.text(
            26,
            36,
            if catch {
                "接松果"
            } else {
                "探索乐园 · 仅本机识别"
            },
            23,
            TEXT,
            340,
        );
        c.center(
            482,
            36,
            &format!(
                "{} 分    剩余 {} 秒",
                self.score,
                if catch { 20 } else { 90 } - self.second
            ),
            19,
            MINT,
            296,
        );
        if catch {
            c.rect(19, 96, 602, 287, 25, "#D4F3EA");
            let (x, y) = self.target();
            if self.caught == Some(self.second / 2) {
                c.center(x, y, "+1", 34, MINT, 96)
            } else {
                c.circle(x, y, 31, "#C8793F");
                c.circle(x - 11, y + 3, 6, "#F6BD77");
                c.line(x, y - 25, x + 7, y - 44, 6, "#693F32");
                c.rect(x - 35, y - 26, 70, 24, 11, "#854326");
            }
        } else if self.first {
            c.center(320, 227, "正在启动本地模型…", 23, MINT, 550)
        } else {
            for (j, line) in self.shown[512..].chunks_exact(960).enumerate() {
                let k = ((117 + j) * 640 + 21) * 3;
                c.pixels[k..k + 960].copy_from_slice(line)
            }
            let desc = String::from_utf8_lossy(&self.shown[1..512]);
            let mut y = 118;
            for line in desc.trim_end_matches('\0').lines().take(3) {
                for chunk in line.chars().collect::<Vec<_>>().chunks(13) {
                    if y < 380 {
                        c.text(362, y, &chunk.iter().collect::<String>(), 18, TEXT, 256);
                        y += 30
                    }
                }
                y += 10
            }
        }
        c.rect(20, 400, 600, 60, 18, MINT);
        c.center(320, 430, "结束本局", 21, CARD, 560)
    }
}
