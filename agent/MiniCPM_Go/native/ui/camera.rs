//! The viewfinder never creates a task. One frame credit is in flight; the
//! displayed frame number is the only one a shutter operation may request.
use crate::{APP, PY};
use std::{
    io::{self, Read, Write},
    net::Shutdown,
    os::{fd::OwnedFd, unix::net::UnixStream},
    process::{Child, Command, Stdio},
    time::{Duration, Instant},
};

const RGB: usize = 320 * 240 * 3;
const MAX_PHOTO: usize = 1024 * 1024;
const STOPPED: &str = "取景中断，请重新打开相机";
const TIMEOUT: &str = "取景已超时，镜头已释放";
const BUSY: &str = "镜头正被占用，请稍后重试";

struct Source {
    socket: UnixStream,
    child: Option<Child>,
}

fn reap(mut child: Child) {
    for _ in 0..60 {
        match child.try_wait() {
            Ok(Some(status)) => {
                if !status.success() {
                    clear_abandoned_lease(child.id());
                }
                return;
            }
            Ok(None) => std::thread::sleep(Duration::from_millis(50)),
            Err(_) => break,
        }
    }
    let _ = child.kill();
    if child.wait().is_ok() {
        clear_abandoned_lease(child.id());
    }
}

fn clear_abandoned_lease(id: u32) {
    // Normal release is in live.resources(). Intervene only after the worker
    // was reaped, and only for an unmodified lease naming that exact child.
    use std::os::unix::fs::MetadataExt;
    let path = std::path::Path::new("/maixapp/modelbest/run/busy");
    let Ok(a) = path.symlink_metadata() else {
        return;
    };
    if !a.is_file() || a.uid() != 0 || a.len() > 16 || a.nlink() != 1 {
        return;
    }
    if std::fs::read_to_string(path).ok().as_deref() != Some(&id.to_string()) {
        return;
    }
    if path.symlink_metadata().is_ok_and(|b| {
        (a.dev(), a.ino(), a.ctime(), a.ctime_nsec())
            == (b.dev(), b.ino(), b.ctime(), b.ctime_nsec())
    }) {
        let _ = std::fs::remove_file(path);
    }
}

impl Source {
    fn start() -> io::Result<Self> {
        let (socket, peer) = UnixStream::pair()?;
        socket.set_nonblocking(true)?;
        let child = Command::new(PY)
            .current_dir(APP)
            .args(["-IBu", "bridge54.py", "--viewfinder"])
            .stdin(Stdio::from(OwnedFd::from(peer)))
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()?;
        let mut source = Self {
            socket,
            child: Some(child),
        };
        source.socket.write_all(b"N")?;
        Ok(source)
    }
}

impl Drop for Source {
    fn drop(&mut self) {
        let _ = self.socket.shutdown(Shutdown::Both);
        let Some(child) = self.child.take() else {
            return;
        };
        // Don't block the desktop on the ISP's normal close. If thread
        // creation fails, the unclaimed reaper still runs synchronously.
        struct ReapOnDrop(Option<Child>);
        impl Drop for ReapOnDrop {
            fn drop(&mut self) {
                if let Some(c) = self.0.take() {
                    reap(c)
                }
            }
        }
        let reaper = ReapOnDrop(Some(child));
        let _ = std::thread::Builder::new()
            .name("go-camera-close".into())
            .spawn(move || drop(reaper));
    }
}

pub struct LiveCamera {
    demo: bool,
    source: Option<Source>,
    shown: Vec<u8>,
    number: u32,
    header: [u8; 5],
    header_len: usize,
    pending: Vec<u8>,
    used: usize,
    started: Instant,
    deadline: Instant,
    shutter: bool,
    photo: Option<String>,
}

impl LiveCamera {
    pub fn start(demo: bool) -> Result<Self, &'static str> {
        if !demo && std::env::var_os("GO54_NO_CAPTURE").is_some() {
            return Err("此检查不启用摄像头");
        }
        let source = if demo {
            None
        } else {
            Some(Source::start().map_err(|_| STOPPED)?)
        };
        let now = Instant::now();
        let mut camera = Self {
            demo,
            source,
            shown: Vec::new(),
            number: 0,
            header: [0; 5],
            header_len: 0,
            pending: Vec::new(),
            used: 0,
            started: now,
            deadline: now + Duration::from_secs(12),
            shutter: false,
            photo: None,
        };
        // The synthetic UI runner never opens hardware or sends an image.
        if demo {
            camera.shown = vec![0; RGB];
            for (i, pixel) in camera.shown.chunks_exact_mut(3).enumerate() {
                let (x, y) = (i % 320, i / 320);
                let color = if (x as i32 - 218).pow(2) + (y as i32 - 58).pow(2) < 23 * 23 {
                    [255, 220, 145]
                } else if y > 143 + x.abs_diff(206) / 3 {
                    [26, 93, 96]
                } else if y > 86 + x.abs_diff(78) / 2 {
                    [86, 157, 148]
                } else {
                    [188, 229, 231]
                };
                pixel.copy_from_slice(&color)
            }
            camera.number = 1;
        }
        Ok(camera)
    }

    pub fn pixels(&self) -> &[u8] {
        &self.shown
    }
    pub fn captured(&self) -> bool {
        self.shutter
    }
    pub fn take_photo(&mut self) -> Option<String> {
        self.photo.take()
    }

    pub fn shutter(&mut self) -> Result<(), &'static str> {
        if self.number == 0 {
            return Err("取景准备中，请稍候");
        }
        if self.shutter {
            return Err("照片正在处理");
        }
        if !self.demo && Instant::now() >= self.deadline {
            self.source.take();
            return Err(TIMEOUT);
        }
        if let Some(link) = self.source.as_mut() {
            let mut packet = [b'P'; 5];
            packet[1..].copy_from_slice(&self.number.to_be_bytes());
            if link.socket.write_all(&packet).is_err() {
                self.source.take();
                return Err(STOPPED);
            }
        } else if self.demo {
            // An intentionally invalid offline sentinel, never produced on a live camera.
            self.photo = Some("demo-only".into());
        } else {
            return Err(STOPPED);
        }
        self.shutter = true;
        self.deadline = Instant::now() + Duration::from_secs(6);
        Ok(())
    }

    pub fn tick(&mut self) -> Result<bool, &'static str> {
        if self.source.is_none() {
            return Ok(false);
        }
        let next = self.poll();
        if next.is_err() || self.photo.is_some() {
            self.source.take();
        }
        next
    }

    fn poll(&mut self) -> Result<bool, &'static str> {
        if Instant::now() >= self.deadline || self.started.elapsed().as_secs() >= 135 {
            return Err(TIMEOUT);
        }
        let link = self.source.as_mut().ok_or(STOPPED)?;
        for _ in 0..12 {
            if self.header_len < self.header.len() {
                match link.socket.read(&mut self.header[self.header_len..]) {
                    Ok(0) => return Err(STOPPED),
                    Ok(n) => self.header_len += n,
                    Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(false),
                    Err(_) => return Err(STOPPED),
                }
                if self.header_len < 5 {
                    continue;
                }
                let value = u32::from_be_bytes(self.header[1..].try_into().unwrap());
                let size = match self.header[0] {
                    b'F' if value == self.number + 1 => RGB,
                    b'J' if self.shutter
                        && (8..=MAX_PHOTO).contains(&(value as usize))
                        && value % 4 == 0 =>
                    {
                        value as usize
                    }
                    b'E' if value == 1 => return Err(BUSY),
                    b'E' if value == 2 => return Err(TIMEOUT),
                    _ => return Err(STOPPED),
                };
                self.pending.resize(size, 0);
                self.used = 0;
            }
            match link.socket.read(&mut self.pending[self.used..]) {
                Ok(0) => return Err(STOPPED),
                Ok(n) => self.used += n,
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => return Ok(false),
                Err(_) => return Err(STOPPED),
            }
            if self.used != self.pending.len() {
                continue;
            }
            self.header_len = 0;
            if self.header[0] == b'J' {
                if !self.pending.starts_with(b"/9j/") {
                    return Err(STOPPED);
                }
                self.photo = Some(
                    String::from_utf8(std::mem::take(&mut self.pending)).map_err(|_| STOPPED)?,
                );
                return Ok(true);
            }
            // A newer preview can have been queued just before the shutter.
            // Drain it without ever changing what the user saw or requesting N.
            if self.shutter {
                continue;
            }
            std::mem::swap(&mut self.shown, &mut self.pending);
            self.number += 1;
            self.deadline = Instant::now() + Duration::from_secs(6);
            link.socket.write_all(b"N").map_err(|_| STOPPED)?;
            return Ok(true);
        }
        Ok(false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> (LiveCamera, UnixStream) {
        let mut cam = LiveCamera::start(true).unwrap();
        let (socket, remote) = UnixStream::pair().unwrap();
        socket.set_nonblocking(true).unwrap();
        remote
            .set_read_timeout(Some(Duration::from_secs(2)))
            .unwrap();
        remote
            .set_write_timeout(Some(Duration::from_secs(2)))
            .unwrap();
        cam.demo = false;
        cam.shown.clear();
        cam.number = 0;
        cam.source = Some(Source {
            socket,
            child: None,
        });
        (cam, remote)
    }

    fn frame(peer: &mut UnixStream, n: u8) {
        peer.write_all(&[b'F', 0, 0, 0, n]).unwrap();
        peer.write_all(&vec![n; RGB]).unwrap();
    }

    #[test]
    fn only_the_visible_frame_is_captured() {
        let (mut cam, mut peer) = fixture();
        assert!(cam.shutter().is_err());
        let sender = std::thread::spawn(move || {
            frame(&mut peer, 1);
            let mut packet = [0; 5];
            peer.read_exact(&mut packet[..1]).unwrap();
            assert_eq!(packet[0], b'N');
            // The next frame is already in flight when the shutter is pressed.
            frame(&mut peer, 2);
            peer.read_exact(&mut packet).unwrap();
            assert_eq!(packet, [b'P', 0, 0, 0, 1]);
            peer.write_all(b"J\0\0\0\x08/9j/Af/Z").unwrap();
        });
        let until = Instant::now() + Duration::from_secs(4);
        while cam.pixels().is_empty() {
            cam.tick().unwrap();
            assert!(Instant::now() < until);
            std::thread::yield_now();
        }
        assert_eq!(cam.pixels().len(), RGB);
        assert!(cam.take_photo().is_none() && !cam.captured());
        cam.shutter().unwrap();
        assert!(cam.captured() && cam.shutter().is_err());
        while cam.photo.is_none() {
            cam.tick().unwrap();
            assert_eq!(cam.pixels()[0], 1);
            assert!(Instant::now() < until);
            std::thread::yield_now();
        }
        assert_eq!(cam.take_photo().as_deref(), Some("/9j/Af/Z"));
        assert!(cam.take_photo().is_none() && cam.source.is_none());
        sender.join().unwrap();
    }

    #[test]
    fn reject_unsolicited_photo_and_release_failed_or_expired_viewfinder() {
        let (mut cam, mut peer) = fixture();
        peer.write_all(b"J\0\0\0\x08").unwrap();
        assert_eq!(cam.tick(), Err(STOPPED));
        assert!(cam.source.is_none() && cam.take_photo().is_none());
        let (mut cam, mut peer) = fixture();
        peer.write_all(b"E\0\0\0\x01").unwrap();
        assert_eq!(cam.tick(), Err(BUSY));
        assert!(cam.source.is_none());
        let (mut cam, _) = fixture();
        cam.deadline = Instant::now();
        assert_eq!(cam.tick(), Err(TIMEOUT));
        assert!(cam.source.is_none());
    }
}
