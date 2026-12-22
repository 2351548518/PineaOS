//! MiniCPM Go is a direct PineaDesk client. The desktop owns display and
//! touch, while the agent service owns history and execution.
use std::{
    ffi::{CStr, c_char, c_void},
    fs::File,
    io::{self},
    os::unix::{fs::FileExt, io::FromRawFd, net::UnixDatagram},
    time::{Duration, Instant},
};

#[allow(dead_code)]
#[path = "../../../../frameworks/PineaUI/src/canvas.rs"]
mod canvas;
#[allow(dead_code)]
#[path = "../../../../frameworks/PineaUI/src/projection.rs"]
mod projection;
#[allow(dead_code)]
#[path = "../../../../frameworks/PineaInput/src/ime.rs"]
mod ime;
#[path = "../../../../frameworks/PineaInput/src/hid_keys.rs"]
mod hid_keys;
mod font;
mod keys;
mod ui;
mod layout;
mod service;
mod features;
mod voice;
mod terminal;
mod camera;
#[cfg(test)]
mod tests;
use canvas::Canvas;
use service::{Request, Worker};
use ui::{Key, Effect, Ui};
const BG: &str = "#F0F5F7";
const CARD: &str = "#FFFFFF";
const TEXT: &str = "#132F3D";
const MINT: &str = "#087E70";
const APP: &str = "/maixapp/apps/minicpm_go";
const PY: &str = "/usr/local/bin/python3";

extern "C" {
    fn dlopen(name: *const c_char, flags: i32) -> *mut c_void;
    fn dlsym(handle: *mut c_void, name: *const c_char) -> *mut c_void;
    fn fcntl(fd: i32, cmd: i32, ...) -> i32;
}
struct Dyn(*mut c_void);
impl Dyn {
    unsafe fn open(name: &CStr) -> Option<Self> {
        let p = dlopen(name.as_ptr(), 2);
        (!p.is_null()).then_some(Self(p))
    }
    unsafe fn get<T: Copy>(&self, name: &CStr) -> Option<T> {
        let p = dlsym(self.0, name.as_ptr());
        if p.is_null() || size_of::<T>() != size_of::<*mut c_void>() {
            return None;
        }
        Some(std::mem::transmute_copy(&p))
    }
}
// Impossible touch sample. PineaDesk can request the foreground only on J/T.
const YIELD_REQUEST: [u8; 5] = [0xff; 5];
struct Session {
    frame: File,
    link: UnixDatagram,
    demo: bool,
}
impl Session {
    fn exchange(&self, op: u8) -> io::Result<[u8; 5]> {
        self.link.send(&[op])?;
        let mut buf = [0; 5];
        let n = self.link.recv(&mut buf)?;
        if n == 1 && buf[0] == b'X' {
            return Err(io::ErrorKind::Interrupted.into());
        }
        match (n, op, buf[0]) {
            (1, b'J' | b'T', b'P') => Ok(YIELD_REQUEST),
            (1, b'B', b'0'..=b'2') | (5, b'J' | b'T', _) | (1, _, b'K') => Ok(buf),
            _ => Err(io::ErrorKind::InvalidData.into()),
        }
    }
    fn frame(&self, c: &Canvas) -> io::Result<()> {
        self.frame.write_all_at(&c.pixels, 0)?;
        self.exchange(b'R')?;
        Ok(())
    }
    fn destination(&self) -> io::Result<Option<&'static str>> {
        let mode = self.exchange(b'B')?[0];
        if !self.demo && std::path::Path::new("/var/lib/minicpm-go-ui/talk.json").exists() {
            return Ok(Some("background-live"));
        }
        Ok(match mode {
            b'1' => Some("background"),
            b'2' => Some("ai"),
            _ => None,
        })
    }
    fn handoff(&self, op: u8, value: &str) -> io::Result<bool> {
        if self.demo
            || !matches!(op, b'O' | b'Q')
            || value.is_empty()
            || value.len() > 512
            || !value.is_ascii()
        {
            return Ok(false);
        }
        let mut message = vec![op];
        message.extend_from_slice(value.as_bytes());
        self.accepted(&message)
    }
    fn accepted(&self, message: &[u8]) -> io::Result<bool> {
        self.link.send(message)?;
        let mut buf = [0; 5];
        let n = self.link.recv(&mut buf)?;
        if n == 1 && buf[0] == b'X' {
            return Err(io::ErrorKind::Interrupted.into());
        }
        Ok(n == 1 && buf[0] == b'K')
    }
    fn run(&self) -> io::Result<()> {
        self.exchange(b'I')?;
        let mut entry = self.destination()?;
        font::init().ok_or(io::ErrorKind::NotFound)?;
        let worker = service::start(self.demo).ok_or(io::ErrorKind::NotFound)?;
        let mut ui = Ui::new();
        ui.media.demo = self.demo;
        let mut voice = voice::Voice::new();
        let mut terminal = terminal::Terminal::new();
        let mut play: Option<features::play::Play> = None;
        let mut speaking = false;
        let mut shell = false;
        voice::collect(self.demo);
        let mut c = Canvas::new();
        c.raster = Some(font::raster);
        let mut dirty = true;
        let mut deadline = Instant::now();
        let mut contact: Option<Contact> = None;
        loop {
            // A contact always acts on the exact frame which was visible
            // on touch-down. Never switch list rows under a pressed finger.
            let mut effect = None;
            if contact.is_none() {
                if let Some(lens) = ui.media.lens.as_mut() {
                    dirty |= lens.tick()
                }
                if let Some(game) = play.as_mut() {
                    dirty |= game.tick();
                    if game.done {
                        if game.error {
                            ui.warn("本地视觉未启动或已中断，请检查镜头");
                        } else if let Some(arg) = game.result() {
                            effect = Some(ui.dispatch(
                                features::Action {
                                    arg,
                                    ..features::Action::new("pet.score")
                                },
                                String::new(),
                                false,
                            ))
                        }
                        play = None;
                        dirty = true
                    }
                }
                if speaking {
                    dirty |= voice.poll();
                    if let Some(action) = voice.take_action() {
                        let accepted = match action {
                            voice::Action::Desktop => {
                                self.exchange(b'H')?;
                                true
                            }
                            voice::Action::Open(id) => self.handoff(b'O', &id)?,
                            voice::Action::Sequence(seq) => self.handoff(b'Q', &seq)?,
                        };
                        if accepted {
                            voice.accepted();
                            voice.close();
                            return Ok(());
                        }
                        voice.close();
                        ui.warn("桌面未接收操作，请检查任务状态");
                    }
                    if voice.finished() {
                        voice.close();
                        speaking = false;
                        ui.stale = true;
                        dirty = true;
                    }
                }
                if shell {
                    dirty |= terminal.poll();
                    if terminal.finished() {
                        terminal.close();
                        shell = false;
                        if ui.nav.form.is_some() {
                            ui.pop_view();
                        }
                        dirty = true
                    }
                }
                if ui.busy {
                    match worker.rx.try_recv() {
                        Ok(result) => {
                            ui.fresh = true;
                            let outcome = ui.receive(result);
                            deadline = Instant::now()
                                + Duration::from_millis(if ui.active() { 620 } else { 2250 });
                            if ui.fresh {
                                effect = Some(outcome)
                            }
                        }
                        Err(std::sync::mpsc::TryRecvError::Disconnected) => {
                            return Err(io::ErrorKind::BrokenPipe.into())
                        }
                        _ => (),
                    }
                }
                dirty |= ui.clear_notice();
                dirty |= ui.spinner_due();
                if !ui.data.sid.is_empty() && !ui.busy && !speaking && !shell {
                    if let Some(name) = entry.take() {
                        effect = Some(ui.open(name))
                    }
                }
                if !speaking
                    && !shell
                    && effect.is_none()
                    && ui.refresh()
                    && (ui.stale || Instant::now() >= deadline)
                {
                    ui.stale = false;
                    queue(&mut ui, &worker, None)?;
                }
                if !speaking
                    && !shell
                    && effect.is_none()
                    && !ui.busy
                    && ui.page == ui::Page::Feature
                    && ui.nav.pet_wake.is_some_and(|t| Instant::now() >= t)
                    && play.is_none()
                    && matches!(ui.nav.view.refresh.as_str(), "pet.settings" | "pet.home")
                    && ui.nav.pet_choice.is_none()
                    && ui.nav.review.is_none()
                {
                    ui.nav.pet_wake = None;
                    effect = Some(ui.reload());
                }
            }
            if effect.is_none() {
                if dirty {
                    if let Some(game) = &play {
                        game.draw(&mut c)
                    } else if speaking {
                        voice.draw(&mut c)
                    } else if shell && ui.nav.form.is_none() {
                        terminal.draw(&mut c)
                    } else {
                        ui.draw(&mut c)
                    }
                    self.frame(&c)?;
                    dirty = false;
                }
            }
            // Poll only after presenting the editor. This ensures the IME has
            // the current field's mask and byte limits before the first key.
            // Yield to the active contact and release the HID device on exit
            // from input, including when a voice or game overlay takes focus.
            if !self.demo {
                let enabled = effect.is_none()
                    && contact.is_none()
                    && !speaking
                    && play.is_none()
                    && (!shell || ui.nav.form.is_some())
                    && ui.accepts_hardware_keys();
                if let Some(k) = hid_keys::poll(enabled) {
                    if enabled {
                        effect = Some(ui.ime_key(k))
                    }
                }
            }
            if effect.is_none() {
                let preview =
                    ui.media.lens.as_ref().is_some_and(|v| v.live.is_some()) && !self.demo;
                if preview && contact.is_none() {
                    std::thread::sleep(Duration::from_millis(15));
                }
                let [xh, xl, yh, yl, d] = self.exchange(if contact.is_none() && !preview {
                    b'J'
                } else {
                    b'T'
                })?;
                if [xh, xl, yh, yl, d] == YIELD_REQUEST {
                    if contact.is_none() && !speaking && !shell && play.is_none() && ui.can_yield()
                    {
                        effect = Some(Effect::Park);
                    } else {
                        self.exchange(b'F')?;
                        continue;
                    }
                } else {
                    let (x, y) = (
                        u16::from_be_bytes([xh, xl]) as i32,
                        u16::from_be_bytes([yh, yl]) as i32,
                    );
                    if d != 0 {
                        contact
                            .get_or_insert_with(|| Contact::new(x, y))
                            .motion(x, y);
                        std::thread::sleep(Duration::from_millis(10));
                    } else if let Some(released) = contact.take() {
                        let (dx, dy) = released.delta();
                        if let Some(game) = play.as_mut() {
                            match released.edge() {
                                Some("home") => {
                                    self.exchange(b'H')?;
                                    return Ok(());
                                }
                                Some("settings") => {
                                    self.exchange(b'D')?;
                                    return Ok(());
                                }
                                Some("back") => game.done = true,
                                _ if released.distance < 34 => {
                                    game.tap(released.x, released.y, released.end_x, released.end_y)
                                }
                                _ => (),
                            }
                            dirty = true;
                            continue;
                        }
                        if speaking || (shell && ui.nav.form.is_none()) {
                            let (x, y, a, b) =
                                (released.x, released.y, released.end_x, released.end_y);
                            match released.edge() {
                                Some("home" | "settings") => {
                                    voice.close();
                                    terminal.close();
                                    self.exchange(if released.edge() == Some("home") {
                                        b'H'
                                    } else {
                                        b'D'
                                    })?;
                                    return Ok(());
                                }
                                Some("back") => {
                                    voice.close();
                                    terminal.close();
                                    speaking = false;
                                    shell = false;
                                    ui.stale = true;
                                }
                                _ if released.distance < 34
                                    && speaking
                                    && voice.same_button(x, y, a, b) =>
                                {
                                    voice.press(x, y)
                                }
                                _ if released.distance < 34
                                    && shell
                                    && terminal.same_button(x, y, a, b) =>
                                {
                                    if let Some(secret) = terminal.press(x, y) {
                                        ui.edit_action(features::Action {
                                            op: "term.input".into(),
                                            secret,
                                            input: if secret {
                                                "私密输入"
                                            } else {
                                                "终端输入"
                                            }
                                            .into(),
                                            ..Default::default()
                                        })
                                    }
                                }
                                _ => (),
                            }
                            dirty = true;
                            continue;
                        }
                        if ui.nav.pad.is_some() && released.edge().is_none() {
                            let (x, y, a, b) =
                                (released.x, released.y, released.end_x, released.end_y);
                            if x >= 64
                                && x <= 575
                                && y >= 74
                                && y <= 457
                                && a >= 64
                                && a <= 575
                                && b >= 74
                                && b <= 457
                            {
                                let mut text =
                                    format!("{},{}", (x - 64) * 640 / 512, (y - 74) * 480 / 384);
                                if released.distance >= 15 {
                                    text.push_str(&format!(
                                        ",{},{}",
                                        (a - 64) * 640 / 512,
                                        (b - 74) * 480 / 384
                                    ))
                                }
                                let action = ui.nav.pad.take().unwrap();
                                effect = Some(ui.dispatch(action, text, false));
                            } else if y < 70 && b < 70 {
                                ui.nav.pad = None;
                                dirty = true
                            }
                        } else {
                            let key = match released.edge() {
                                Some("home") => Some(Key::Exit),
                                Some("settings") => {
                                    self.exchange(b'D')?;
                                    return Ok(());
                                }
                                Some("back") => Some(Key::Back),
                                _ if released.reserved() && released.distance >= 16 => None,
                                _ if dx.abs() >= 36
                                    && dx.abs() > dy.abs() * 2
                                    && ui.page == ui::Page::Input
                                    && (82..140).contains(&released.y) =>
                                {
                                    Some(Key::Cursor(-dx / 18))
                                }
                                _ if dx.abs() >= 54
                                    && dx.abs() > dy.abs() * 2
                                    && ui.page == ui::Page::Feature
                                    && ui.nav.view.tabs
                                    && ui.nav.review.is_none() =>
                                {
                                    Some(if dx < 0 { Key::Older } else { Key::Newer })
                                }
                                _ if dx.abs() >= 98
                                    && dx.abs() > dy.abs() * 2
                                    && ui.page == ui::Page::Home
                                    && released.y < 390 =>
                                {
                                    Some(if dx < 0 {
                                        Key::Open("tools")
                                    } else {
                                        Key::Open("ws.sessions")
                                    })
                                }
                                _ if dy.abs() >= 40 && dy.abs() > dx.abs() => {
                                    let older = if ui.page == ui::Page::Home {
                                        dy > 0
                                    } else {
                                        dy < 0
                                    };
                                    Some(if older { Key::Older } else { Key::Newer })
                                }
                                _ if released.distance < 34 => ui.tap_target(
                                    released.x,
                                    released.y,
                                    released.end_x,
                                    released.end_y,
                                ),
                                _ => None,
                            };
                            if let Some(key) = key {
                                let park = matches!(key, Key::Exit)
                                    && !released.reserved()
                                    && released.start.elapsed().as_millis() >= 750;
                                effect = Some(ui.press(key, park));
                            }
                        }
                    }
                }
            }
            match effect {
                Some(Effect::Draw) => dirty = true,
                Some(Effect::Request(req)) => {
                    queue(&mut ui, &worker, Some(req))?;
                    dirty |= ui.nav.pending_until.is_none();
                }
                Some(Effect::Exit) => {
                    self.exchange(b'H')?;
                    return Ok(());
                }
                Some(Effect::Launch(target)) => {
                    if self.handoff(b'O', &target)? {
                        return Ok(());
                    }
                    ui.warn("桌面未接收操作，请检查应用状态");
                    dirty = true
                }
                Some(Effect::Voice(mode)) => {
                    match voice.start(&mode, &ui.data.sid, self.demo) {
                        Ok(()) => speaking = true,
                        Err(e) => {
                            ui.warn(e);
                        }
                    }
                    dirty = true
                }
                Some(Effect::Terminal(mode, remote)) => {
                    match terminal.start(&mode, &remote, self.demo) {
                        Ok(()) => shell = true,
                        Err(e) => {
                            ui.warn(e);
                        }
                    }
                    dirty = true
                }
                Some(Effect::Play(key)) => {
                    match features::play::Play::start(&key, self.demo) {
                        Ok(game) => play = Some(game),
                        Err(_) => {
                            ui.warn("本地游戏启动失败");
                        }
                    }
                    dirty = true
                }
                Some(Effect::Write(line)) => {
                    if let Err(e) = terminal.write(&line) {
                        terminal.close();
                        shell = false;
                        ui.warn(e);
                    }
                    dirty = true
                }
                Some(action @ (Effect::Park | Effect::Photo(_))) => {
                    if let Effect::Photo(photo) = action {
                        let mut msg = [b'U'; 9];
                        msg[1..].copy_from_slice(&photo);
                        if self.demo || !self.accepted(&msg)? {
                            ui.warn("无法打开这张照片，请核对保存结果");
                            dirty = true;
                            continue;
                        }
                    }
                    // A parked client cannot display private messages after
                    // the desktop has switched to another session.
                    ui.park();
                    c.pixels.fill(0);
                    self.frame.write_all_at(&c.pixels, 0)?;
                    self.exchange(b'P')?;
                    entry = self.destination()?;
                    voice::collect(self.demo);
                    dirty = true;
                    ui.stale = true;
                }
                None => (),
            }
        }
    }
}
fn queue(ui: &mut Ui, worker: &Worker, req: Option<Request>) -> io::Result<()> {
    let req = req.unwrap_or_else(|| ui.refresh_request());
    ui.start(&req);
    worker
        .tx
        .send(req)
        .map_err(|_| io::ErrorKind::BrokenPipe.into())
}
struct Contact {
    x: i32,
    y: i32,
    end_x: i32,
    end_y: i32,
    distance: i32,
    start: Instant,
}
impl Contact {
    fn new(x: i32, y: i32) -> Self {
        Self {
            x,
            y,
            end_x: x,
            end_y: y,
            distance: 0,
            start: Instant::now(),
        }
    }
    fn delta(&self) -> (i32, i32) {
        (self.end_x - self.x, self.end_y - self.y)
    }
    fn motion(&mut self, x: i32, y: i32) {
        self.end_x = x;
        self.end_y = y;
        self.distance = self.distance.max((x - self.x).abs() + (y - self.y).abs())
    }
    fn reserved(&self) -> bool {
        self.x < 22 || self.x >= 618 || self.y < 24 || self.y >= 456
    }
    fn edge(&self) -> Option<&'static str> {
        let (dx, dy) = self.delta();
        if dy.abs() * 4 >= dx.abs() * 5 {
            if self.y >= 456 && dy <= -58 {
                return Some("home");
            }
            if self.y < 24 && dy >= 58 {
                return Some("settings");
            }
        }
        if dx.abs() * 4 >= dy.abs() * 5
            && ((self.x < 22 && dx >= 60) || (self.x >= 618 && dx <= -60))
        {
            return Some("back");
        }
        None
    }
}
fn main() {
    let args: Vec<_> = std::env::args().collect();
    let demo = args.len() == 4 && args[3] == "--demo";
    if args.len() != 3 && !demo {
        std::process::exit(64)
    }
    let fd = |s: &str| {
        s.parse::<i32>()
            .ok()
            .filter(|v| *v >= 3)
            .unwrap_or_else(|| std::process::exit(64))
    };
    let (frame, link) = (fd(&args[1]), fd(&args[2]));
    if frame == link || unsafe { fcntl(frame, 2, 1i32) < 0 || fcntl(link, 2, 1i32) < 0 } {
        std::process::exit(64)
    }
    if !demo && std::env::current_dir().ok().as_deref() != Some(std::path::Path::new(APP)) {
        std::process::exit(64)
    }
    let session = unsafe {
        Session {
            frame: File::from_raw_fd(frame),
            link: UnixDatagram::from_raw_fd(link),
            demo,
        }
    };
    if session.frame.metadata().map(|m| m.len()).ok() != Some(640 * 480 * 4) {
        std::process::exit(64)
    }
    if let Err(err) = session.run() {
        if err.kind() != io::ErrorKind::Interrupted {
            let _ = session.link.send(b"!native-ui53");
            std::process::exit(1)
        }
    }
    let _ = session.link.send(b"E");
}
