//! Standalone compositor client for SDK model pages. The first frame, touch,
//! idle and back paths require neither Python nor access to a device.
use super::*;
use std::cell::RefCell;
use std::fs::File;
use std::io::{self, Error, Read, Write};
use std::net::Shutdown;
use std::os::fd::{FromRawFd, OwnedFd};
use std::os::unix::{fs::FileExt, net::UnixStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};
use std::{slice, thread};

const LIMIT: usize = 262144;
const FRAME: usize = 640 * 480 * 3;
const WAIT: Duration = Duration::from_secs(8);

fn require(valid: bool) -> io::Result<()> {
    if valid {
        Ok(())
    } else {
        Err(Error::other("invalid studio session"))
    }
}

struct Bridge {
    channel: UnixStream,
    child: Child,
    bitmap: Vec<u8>,
}

impl Drop for Bridge {
    fn drop(&mut self) {
        let _ = self.channel.shutdown(Shutdown::Both);
        for _ in 0..75 {
            if let Ok(Some(_)) = self.child.try_wait() {
                return;
            }
            thread::sleep(Duration::from_millis(20));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Bridge {
    fn start(script: &Path, name: &str) -> io::Result<Self> {
        let (channel, child_end) = UnixStream::pair()?;
        channel.set_read_timeout(Some(WAIT))?;
        channel.set_write_timeout(Some(WAIT))?;
        let child = Command::new("/usr/local/bin/python3")
            .arg("-IBu")
            .arg(script)
            .arg(name)
            .stdin(Stdio::from(OwnedFd::from(child_end)))
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()?;
        Ok(Self {
            channel,
            child,
            bitmap: Vec::new(),
        })
    }

    fn call(&mut self, data: &[u8], limit: usize) -> io::Result<Vec<u8>> {
        require((1..=LIMIT).contains(&data.len()))?;
        self.channel.write_all(&(data.len() as u32).to_be_bytes())?;
        self.channel.write_all(data)?;
        let mut len = [0; 4];
        self.channel.read_exact(&mut len)?;
        let size = u32::from_be_bytes(len) as usize;
        require(size <= limit)?;
        let mut out = vec![0; size];
        self.channel.read_exact(&mut out)?;
        Ok(out)
    }

    fn raster(&mut self, key: &[u8], w: i32, h: i32) -> Option<Bitmap> {
        let mut packet = vec![b'M'];
        packet.extend((w as u16).to_be_bytes());
        packet.extend((h as u16).to_be_bytes());
        packet.extend(key);
        self.bitmap = self.call(&packet, FRAME + 4).ok()?;
        let [a, b, c, d, raw @ ..] = self.bitmap.as_slice() else {
            return None;
        };
        let width = i32::from(u16::from_be_bytes([*a, *b]));
        let height = i32::from(u16::from_be_bytes([*c, *d]));
        if !(1..=w).contains(&width)
            || !(1..=h).contains(&height)
            || raw.len() != (width * height * 3) as usize
        {
            return None;
        }
        Some(Bitmap {
            data: raw.as_ptr(),
            len: raw.len(),
            w: width,
            h: height,
        })
    }
}

// The synchronous ABI 16 raster callback has no context argument. Keep its
// backing allocation on the one UI thread, alive until the next raster call.
thread_local! {
    static DEVICE: RefCell<Option<Bridge>> = const { RefCell::new(None) };
}

unsafe extern "C" fn media(
    kind: i32,
    p: *const u8,
    n: usize,
    w: i32,
    h: i32,
    out: *mut Bitmap,
) -> i32 {
    if kind == 0
        || p.is_null()
        || out.is_null()
        || n > 32
        || !(1..=640).contains(&w)
        || !(1..=480).contains(&h)
    {
        return 0;
    }
    let key = slice::from_raw_parts(p, n);
    if !matches!(key, b"@camera" | b"@picture") {
        return 0;
    }
    DEVICE.with(
        |slot| match slot.borrow_mut().as_mut().and_then(|b| b.raster(key, w, h)) {
            Some(pic) => {
                out.write(pic);
                1
            }
            None => 0,
        },
    )
}

struct Client {
    name: String,
    script: PathBuf,
    small: bool,
    start: Instant,
    window: Box<Window>,
    redraw: bool,
    done: bool,
}

impl Client {
    fn request(&self, msg: &[u8]) -> io::Result<Vec<u8>> {
        let v = msg
            .strip_prefix(b"ai\n")
            .ok_or_else(|| Error::other("unknown driver"))?;
        if v == b"status" {
            let local = Path::new("/root/models/lmS/lg_6m.sfst").is_file();
            let hint = match self.name.as_str() {
                "local_vlm" | "local_chat" | "image_generation" if self.small => {
                    "小内存版 · 当前使用离线算法，右上角切换模式"
                }
                "speech" if !local => "未安装普通话词库，请选择数字或唤醒词",
                _ => "",
            };
            return Ok(
                format!("ready\n{}\n{hint}", if local { "local" } else { "cloud" }).into_bytes(),
            );
        }
        DEVICE.with(|slot| {
            let mut driver = slot.borrow_mut();
            if driver.is_none() {
                if matches!(v, b"clear" | b"cancel" | b"mode") {
                    return Ok(Vec::new());
                }
                *driver = Some(Bridge::start(&self.script, &self.name)?);
            }
            let mut req = vec![b'A'];
            req.extend(v);
            driver.as_mut().unwrap().call(&req, LIMIT)
        })
    }

    fn event(
        &mut self,
        mut op: i32,
        [x, y, dx, dy]: [i32; 4],
        mut data: Vec<u8>,
    ) -> io::Result<()> {
        let ms = self.start.elapsed().as_millis() as u64;
        for _ in 0..8 {
            let mut out = Reply {
                data: null(),
                len: 0,
            };
            let flags = unsafe {
                ph_event(
                    &mut *self.window,
                    op,
                    x,
                    y,
                    dx,
                    dy,
                    ms,
                    data.as_ptr(),
                    data.len(),
                    &mut out,
                )
            };
            require(flags >= 0)?;
            self.redraw |= flags & 1 != 0;
            self.done |= flags & 2 != 0;
            if self.done || flags & 8 == 0 {
                return Ok(());
            }
            require(!out.data.is_null() && out.len < LIMIT)?;
            data = self.request(unsafe { slice::from_raw_parts(out.data, out.len) })?;
            if data.is_empty() {
                return Ok(());
            }
            op = 5;
        }
        Err(Error::other("device request loop"))
    }

    fn show(&mut self, frame: &File, link: &mut UnixStream) -> io::Result<bool> {
        let ptr = unsafe { ph_frame(&mut *self.window, media, 0, null_mut()) };
        require(!ptr.is_null())?;
        frame.write_all_at(unsafe { slice::from_raw_parts(ptr, FRAME) }, 0)?;
        self.redraw = false;
        ack(link, b"R")
    }

    fn process(&mut self, frame: &File, link: &mut UnixStream) -> io::Result<()> {
        if !ack(link, b"I")? || !ack(link, b"V")? || !self.show(frame, link)? {
            return Ok(());
        }
        let mut unchanged = 0;
        loop {
            let quiet = unchanged >= 16;
            let mut buf = [0; 16];
            let size = exchange(link, if quiet { b"Z" } else { b"T" }, &mut buf)?;
            let (x, y, state) = match &buf[..size] {
                b"X" => break,
                b"<" => (0, 0, -1),
                [a, b, c, d, s] if *s <= 1 => (
                    i32::from(u16::from_be_bytes([*a, *b])),
                    i32::from(u16::from_be_bytes([*c, *d])),
                    i32::from(*s),
                ),
                _ => return Err(Error::other("bad touch packet")),
            };
            let mut coords = [0; 4];
            let op = unsafe {
                ph_contact(
                    &mut *self.window,
                    x,
                    y,
                    state,
                    0,
                    self.start.elapsed().as_micros() as u64,
                    &mut coords,
                )
            };
            match op {
                0 => (),
                1..=4 => self.event(op, coords, Vec::new())?,
                5 => break,
                _ => return Err(Error::other("unsupported gesture")),
            }
            if self.done {
                break;
            }
            self.event(0, [0; 4], Vec::new())?;
            if self.done {
                break;
            }
            let item = DEVICE.with(|slot| {
                slot.borrow_mut()
                    .as_mut()
                    .map(|d| d.call(b"P", LIMIT))
                    .transpose()
            })?;
            if let Some(item) = item.filter(|it| !it.is_empty()) {
                self.redraw |= item.starts_with(b"media_ready\n");
                self.event(5, [0; 4], item)?;
            }
            if self.done {
                break;
            }
            let rendered = self.redraw;
            if rendered && !self.show(frame, link)? {
                break;
            }
            unchanged = if state != 0 || rendered {
                0
            } else {
                (unchanged + 1).min(16)
            };
            let flags =
                2 | u32::from(state == 1) | (4 * u32::from(rendered)) | (8 * u32::from(quiet));
            let delay = unsafe { ph_wait(&mut *self.window, flags) };
            if delay > 0 {
                thread::sleep(Duration::from_millis(delay as u64));
            }
        }
        Ok(())
    }
}

// The compositor channel preserves packet boundaries (SOCK_SEQPACKET).
fn exchange(link: &mut UnixStream, request: &[u8], buf: &mut [u8]) -> io::Result<usize> {
    require(link.write(request)? == request.len())?;
    link.read(buf)
}

fn ack(link: &mut UnixStream, op: &[u8]) -> io::Result<bool> {
    let mut packet = [0; 16];
    let n = exchange(link, op, &mut packet)?;
    require(matches!(&packet[..n], b"K" | b"X"))?;
    Ok(packet[0] == b'K')
}

pub(super) fn run() -> io::Result<()> {
    let args: Vec<_> = std::env::args().collect();
    require(
        args.len() == 5
            && matches!(
                args[1].as_str(),
                "local_chat"
                    | "local_vlm"
                    | "image_generation"
                    | "speech"
                    | "map_ocr_cam2"
                    | "map_vision_cam2"
                    | "map_omni_cam2"
                    | "map_voxcpm_cam2"
            )
            && matches!(args[4].as_str(), "0" | "1"),
    )?;
    let f = args[2].parse::<i32>().unwrap_or(-1);
    let s = args[3].parse::<i32>().unwrap_or(-1);
    require(f >= 3 && s >= 3 && f != s)?;
    extern "C" {
        fn fcntl(fd: i32, cmd: i32, ...) -> i32;
    }
    // Linux F_GET_SEALS, F_SETFD and FD_CLOEXEC. Never pass either to a driver.
    unsafe {
        let seals = fcntl(f, 1034);
        require(seals >= 0 && seals & 6 == 6 && fcntl(f, 2, 1i32) == 0 && fcntl(s, 2, 1i32) == 0)?;
    }
    let frame = unsafe { File::from_raw_fd(f) };
    let mut link = unsafe { UnixStream::from_raw_fd(s) };
    require(frame.metadata()?.len() == 640 * 480 * 4)?;
    link.set_read_timeout(Some(WAIT))?;
    link.set_write_timeout(Some(WAIT))?;
    let exe = std::env::current_exe()?;
    let sdk = exe.parent().ok_or_else(|| Error::other("no sdk"))?;
    let root = sdk.parent().ok_or_else(|| Error::other("no release"))?;
    let window = unsafe { loader::open(root, args[1].as_bytes()) }
        .ok_or_else(|| Error::other("bad model page"))?;
    let mut client = Client {
        name: args[1].clone(),
        script: sdk.join("studio_bridge.py"),
        small: args[4] == "1",
        start: Instant::now(),
        window,
        redraw: true,
        done: false,
    };
    let result = client.process(&frame, &mut link);
    DEVICE.with(|d| d.borrow_mut().take());
    drop(client);
    link.write_all(if result.is_ok() { b"E" } else { b"!studio" })?;
    result
}
