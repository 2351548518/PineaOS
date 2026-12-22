//! Interactive terminals are a user-driven PTY, separate from the Agent's
//! command tools. Rust owns the PTY; a transient systemd user owns the shell.
//! A remote name is always one argv element, never part of a shell string.
use crate::Canvas;
use std::{
    collections::VecDeque,
    ffi::{c_char, c_int, CStr, OsStr},
    fs::{File, OpenOptions},
    io::{self, Read, Write},
    os::unix::{
        ffi::OsStrExt,
        fs::OpenOptionsExt,
        io::{AsRawFd, FromRawFd},
        process::CommandExt,
    },
    process::{Child, Command, Stdio},
    thread,
    time::Duration,
};

const HOME: &str = "/var/lib/minicpm-go-console";
const ROWS: usize = 11;
const COLS: usize = 36;
const PROPERTIES: &[&str] = &[
    "DynamicUser=yes",
    "PrivateTmp=yes",
    "PrivateDevices=yes",
    "ProtectHome=yes",
    "NoNewPrivileges=yes",
    "ProtectSystem=strict",
    "ProtectKernelTunables=yes",
    "ProtectControlGroups=yes",
    "ProtectKernelModules=yes",
    "CapabilityBoundingSet=",
    "StateDirectory=minicpm-go-console",
    "StateDirectoryMode=0700",
    "WorkingDirectory=/var/lib/minicpm-go-console",
    "UMask=0077",
    "RuntimeMaxSec=1800",
    "TimeoutStopSec=2",
    "TasksMax=24",
    "MemoryMax=72M",
    "RestrictSUIDSGID=yes",
    "RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX",
];

fn endpoint(value: &str) -> Option<(&str, u16)> {
    let (host, port) = value.split_once(':').unwrap_or((value, "22"));
    let (user, name) = host.split_once('@')?;
    let valid = |s: &str, extra: &[u8]| {
        s.bytes()
            .all(|b| b.is_ascii_alphanumeric() || extra.contains(&b))
    };
    if user.len() > 32
        || name.len() > 191
        || port.len() > 5
        || !(user.as_bytes().first()?.is_ascii_alphanumeric() || user.starts_with('_'))
        || !name.as_bytes().first()?.is_ascii_alphanumeric()
        || !valid(user, b"_.-")
        || !valid(name, b".-")
        || !valid(port, b"")
    {
        return None;
    }
    Some((host, port.parse::<u16>().ok().filter(|&p| p != 0)?))
}

fn shell(unit: &str, op: &str, remote: &str) -> Result<Command, &'static str> {
    let mut cmd = Command::new("/usr/bin/systemd-run");
    cmd.env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("TERM", "dumb")
        .env("LANG", "C.UTF-8")
        .args([
            "--quiet",
            "--collect",
            "--wait",
            "--pty",
            "--service-type=exec",
        ])
        .arg(format!("--unit={unit}"))
        .arg(format!("--setenv=HOME={HOME}"))
        .args(["--setenv=TERM=dumb", "--setenv=LANG=C.UTF-8"]);
    for prop in PROPERTIES {
        cmd.args(["-p", prop]);
    }
    if op == "sys.term" && remote.is_empty() {
        cmd.args([
            "--setenv=HISTFILE=/dev/null",
            "--setenv=PS1=go:\\w$ ",
            "/bin/bash",
            "--noprofile",
            "--norc",
            "-i",
        ]);
    } else if matches!(op, "sys.ssh" | "sys.sftp") {
        let (host, port) = endpoint(remote).ok_or("请输入 user@host 或 user@host:端口")?;
        let ftp = op == "sys.sftp";
        cmd.arg(if ftp { "/usr/bin/sftp" } else { "/usr/bin/ssh" })
            .args([
                "-F",
                "none",
                "-o",
                "ForwardAgent=no",
                "-o",
                "ConnectTimeout=10",
                "-o",
                "StrictHostKeyChecking=ask",
                "-o",
            ])
            .arg(format!("UserKnownHostsFile={HOME}/known_hosts"))
            .args(["-o", "ServerAliveInterval=15"])
            .arg(if ftp { "-P" } else { "-p" })
            .arg(port.to_string());
        if !ftp {
            cmd.arg("-t");
        }
        cmd.args(["--", host]);
    } else {
        return Err("终端类型或参数无效");
    }
    Ok(cmd)
}

// Linux/aarch64 glibc. The termios storage is deliberately opaque and larger
// than the platform object; only libc reads/writes its contents.
#[repr(C, align(8))]
struct Termios([u8; 128]);
extern "C" {
    fn posix_openpt(flags: c_int) -> c_int;
    fn grantpt(fd: c_int) -> c_int;
    fn unlockpt(fd: c_int) -> c_int;
    fn ptsname_r(fd: c_int, path: *mut c_char, n: usize) -> c_int;
    fn tcgetattr(fd: c_int, options: *mut Termios) -> c_int;
    fn tcsetattr(fd: c_int, when: c_int, options: *const Termios) -> c_int;
    fn cfmakeraw(options: *mut Termios);
    fn ioctl(fd: c_int, op: u64, ...) -> c_int;
    fn setsid() -> c_int;
}

fn open_pty() -> io::Result<(File, File)> {
    const NOCTTY: c_int = 0x100;
    let mut path = [0; 128];
    let mut options = Termios([0; 128]);
    let size = [ROWS as u16, COLS as u16, 0, 0];
    unsafe {
        // O_RDWR | O_NOCTTY | O_NONBLOCK | O_CLOEXEC.
        let fd = posix_openpt(2 | NOCTTY | 0x800 | 0x80000);
        if fd < 0 {
            return Err(io::Error::last_os_error());
        }
        let master = File::from_raw_fd(fd);
        if grantpt(fd) != 0 || unlockpt(fd) != 0 {
            return Err(io::Error::last_os_error());
        }
        let err = ptsname_r(fd, path.as_mut_ptr(), path.len());
        if err != 0 {
            return Err(io::Error::from_raw_os_error(err));
        }
        let name = OsStr::from_bytes(CStr::from_ptr(path.as_ptr()).to_bytes());
        let slave = OpenOptions::new()
            .read(true)
            .write(true)
            .custom_flags(NOCTTY)
            .open(name)?;
        let child = slave.as_raw_fd();
        if ioctl(child, 0x5414, size.as_ptr()) != 0 || tcgetattr(child, &mut options) != 0 {
            return Err(io::Error::last_os_error());
        }
        // Do not allow the OUTER terminal to echo an SSH password or eat ^C.
        // systemd-run provides the connected application with its own tty.
        cfmakeraw(&mut options);
        if tcsetattr(child, 0, &options) != 0 {
            return Err(io::Error::last_os_error());
        }
        Ok((master, slave))
    }
}

struct Pty {
    master: File,
    child: Option<Child>,
    unit: String,
}
impl Pty {
    fn open(unit: String, mut cmd: Command) -> io::Result<Self> {
        let (master, slave) = open_pty()?;
        cmd.stdin(slave.try_clone()?)
            .stdout(slave.try_clone()?)
            .stderr(slave);
        unsafe {
            cmd.pre_exec(|| {
                if setsid() < 0 {
                    return Err(io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let child = cmd.spawn()?;
        Ok(Self {
            master,
            child: Some(child),
            unit,
        })
    }
}
impl Drop for Pty {
    fn drop(&mut self) {
        let Some(mut child) = self.child.take() else {
            return;
        };
        if matches!(child.try_wait(), Ok(Some(_))) {
            return;
        }
        let unit = self.unit.clone() + ".service";
        let _ = thread::Builder::new()
            .name("go-pty-close".into())
            .spawn(move || {
                let _ = Command::new("/usr/bin/systemctl")
                    .env_clear()
                    .env("PATH", "/usr/bin:/bin")
                    .args(["--quiet", "--no-block", "stop", &unit])
                    .stdin(Stdio::null())
                    .stdout(Stdio::null())
                    .stderr(Stdio::null())
                    .status();
                for _ in 0..20 {
                    if matches!(child.try_wait(), Ok(Some(_))) {
                        return;
                    }
                    thread::sleep(Duration::from_millis(50));
                }
                let _ = child.kill();
                let _ = child.wait();
            });
    }
}

#[derive(Default)]
struct Output {
    rows: VecDeque<String>,
    row: String,
    width: usize,
    partial: Vec<u8>,
    escape: u8,
    returned: bool,
}
impl Output {
    fn newline(&mut self) {
        if self.rows.len() >= 300 {
            self.rows.pop_front();
        }
        self.rows.push_back(std::mem::take(&mut self.row));
        self.width = 0;
    }
    fn put(&mut self, c: char) {
        match self.escape {
            1 => {
                self.escape = match c {
                    '[' => 2,
                    ']' => 3,
                    _ => 0,
                };
                return;
            }
            2 => {
                if ('@'..='~').contains(&c) {
                    self.escape = 0;
                }
                return;
            }
            3 => {
                if c == '\x07' {
                    self.escape = 0;
                } else if c == '\x1b' {
                    self.escape = 4;
                }
                return;
            }
            4 => {
                self.escape = if c == '\\' { 0 } else { 3 };
                return;
            }
            _ => (),
        }
        if c == '\x1b' {
            self.escape = 1;
            return;
        }
        if self.returned {
            self.returned = false;
            if c != '\n' {
                self.row.clear();
                self.width = 0;
            }
        }
        match c {
            '\n' => self.newline(),
            '\r' => self.returned = true,
            '\x08' => {
                if self.row.pop().is_some() {
                    self.width -= 1;
                }
            }
            '\t' => {
                for _ in 0..4 - (self.width % 4) {
                    self.put(' ');
                }
            }
            _ if c.is_control()
                || matches!(c, '\u{202a}'..='\u{202e}' | '\u{2066}'..='\u{2069}') =>
            {
                ()
            }
            _ => {
                if self.width == COLS {
                    self.newline();
                }
                self.row.push(c);
                self.width += 1;
            }
        }
    }
    fn append(&mut self, bytes: &[u8]) {
        let mut buf = std::mem::take(&mut self.partial);
        buf.extend_from_slice(bytes);
        let mut start = 0;
        while start < buf.len() {
            match std::str::from_utf8(&buf[start..]) {
                Ok(text) => {
                    for c in text.chars() {
                        self.put(c);
                    }
                    start = buf.len();
                }
                Err(e) => {
                    let end = start + e.valid_up_to();
                    if let Ok(text) = std::str::from_utf8(&buf[start..end]) {
                        for c in text.chars() {
                            self.put(c);
                        }
                    }
                    start = end;
                    let Some(n) = e.error_len() else {
                        break;
                    };
                    self.put('�');
                    start += n;
                }
            }
        }
        buf.drain(..start);
        self.partial = buf;
    }
    fn password(&self) -> bool {
        let mut prompt = self.rows.back().cloned().unwrap_or_default();
        prompt.push_str(&self.row);
        let prompt = prompt.to_ascii_lowercase();
        ["password", "passphrase", "密码", "口令"]
            .iter()
            .any(|s| prompt.contains(s))
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Key {
    Back,
    PageUp,
    PageDown,
    CtrlC,
    Tab,
    Up,
    CtrlD,
    Enter,
    Secret,
    Input,
}
const KEYS: &[(Key, i32, i32, i32, i32, &str)] = &[
    (Key::PageUp, 14, 337, 83, 51, "上页"),
    (Key::PageDown, 102, 337, 83, 51, "下页"),
    (Key::CtrlC, 190, 337, 87, 51, "Ctrl+C"),
    (Key::CtrlD, 282, 337, 87, 51, "Ctrl+D"),
    (Key::Tab, 374, 337, 78, 51, "Tab"),
    (Key::Up, 457, 337, 81, 51, "↑"),
    (Key::Enter, 543, 337, 83, 51, "回车"),
    (Key::Back, 14, 397, 157, 69, "断开"),
    (Key::Secret, 181, 397, 169, 69, "密文输入"),
    (Key::Input, 360, 397, 266, 69, "输入命令"),
];

#[derive(Default)]
pub struct Terminal {
    connection: Option<Pty>,
    output: Output,
    label: String,
    page: usize,
    remote: bool,
    live: bool,
    demo: bool,
    done: bool,
}
impl Terminal {
    pub fn new() -> Self {
        Self {
            done: true,
            ..Self::default()
        }
    }
    pub fn start(&mut self, op: &str, remote: &str, demo: bool) -> Result<(), &'static str> {
        if self.connection.is_some() {
            return Err("请先关闭当前终端");
        }
        let mut nonce = [0u8; 6];
        if !demo {
            File::open("/dev/urandom")
                .and_then(|mut f| f.read_exact(&mut nonce))
                .map_err(|_| "终端初始化失败")?;
        }
        let mut unit = "minicpm-go-shell-".to_owned();
        for byte in nonce {
            unit.push_str(&format!("{byte:02x}"));
        }
        let cmd = shell(&unit, op, remote)?;
        *self = Self::new();
        self.demo = demo;
        self.remote = !remote.is_empty();
        self.label = match op {
            "sys.ssh" => format!("SSH  ·  {remote}"),
            "sys.sftp" => format!("SFTP  ·  {remote}"),
            _ => "本机终端  ·  Bash".into(),
        };
        if demo {
            self.output.append("界面预览，不执行命令。\r\n".as_bytes());
        } else {
            self.connection =
                Some(Pty::open(unit, cmd).map_err(|_| "终端启动失败，请检查系统服务")?);
        }
        self.done = false;
        self.live = true;
        Ok(())
    }
    pub fn finished(&self) -> bool {
        self.done
    }
    pub fn close(&mut self) {
        *self = Self::new();
    }

    pub fn poll(&mut self) -> bool {
        let Some(p) = &mut self.connection else {
            return false;
        };
        let mut changed = false;
        let mut buf = [0; 4096];
        let mut drained = false;
        for _ in 0..8 {
            match p.master.read(&mut buf) {
                Ok(0) => {
                    drained = true;
                    break;
                }
                Ok(n) => {
                    self.output.append(&buf[..n]);
                    changed = true;
                }
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                Err(_) => {
                    drained = true;
                    break;
                }
            }
        }
        if drained {
            if let Some(status) = p.child.as_mut().and_then(|ch| ch.try_wait().ok().flatten()) {
                let code = status.code().unwrap_or(-1);
                self.output
                    .append(format!("\r\n[会话结束，退出码 {code}]").as_bytes());
                self.connection = None;
                self.live = false;
                changed = true;
            }
        }
        changed
    }
    fn input(&mut self, bytes: &[u8]) -> Result<(), &'static str> {
        if !self.live {
            return Err("会话已经结束");
        }
        if self.demo {
            return Ok(());
        }
        let Some(p) = &mut self.connection else {
            return Err("会话已经结束");
        };
        let n = p.master.write(bytes).map_err(|_| "终端忙，输入未送达")?;
        if n != bytes.len() {
            return Err("输入不完整，请检查终端");
        }
        self.page = 0;
        Ok(())
    }
    pub fn write(&mut self, text: &str) -> Result<(), &'static str> {
        if text.len() >= 1024 || text.chars().any(char::is_control) {
            return Err("请输入单行，限 1023 字节");
        }
        let mut line = Vec::with_capacity(text.len() + 1);
        line.extend_from_slice(text.as_bytes());
        line.push(b'\r');
        let result = self.input(&line);
        line.fill(0);
        result
    }
    fn max_page(&self) -> usize {
        self.output.rows.len() / ROWS
    }
    fn hit(&self, x: i32, y: i32) -> Option<Key> {
        if (4..67).contains(&x) && (3..64).contains(&y) {
            return Some(Key::Back);
        }
        KEYS.iter().find_map(|&(key, l, t, w, h, _)| {
            if !(l..l + w).contains(&x) || !(t..t + h).contains(&y) {
                return None;
            }
            match key {
                Key::PageUp if self.page >= self.max_page() => None,
                Key::PageDown if self.page == 0 => None,
                Key::Back | Key::PageUp | Key::PageDown => Some(key),
                _ if !self.live => None,
                _ => Some(key),
            }
        })
    }
    pub fn same_button(&self, x: i32, y: i32, x2: i32, y2: i32) -> bool {
        let a = self.hit(x, y);
        a.is_some() && a == self.hit(x2, y2)
    }
    pub fn press(&mut self, x: i32, y: i32) -> Option<bool> {
        let key = self.hit(x, y)?;
        let bytes: &[u8] = match key {
            Key::Back => {
                self.close();
                return None;
            }
            Key::PageUp => {
                self.page += 1;
                return None;
            }
            Key::PageDown => {
                self.page -= 1;
                return None;
            }
            Key::Input => return Some(self.remote || self.output.password()),
            // For SSH the large primary key is private by default. Allow
            // visible commands separately, never while a password is asked.
            Key::Secret => return Some(!self.remote || self.output.password()),
            Key::CtrlC => b"\x03",
            Key::CtrlD => b"\x04",
            Key::Up => b"\x1b[A",
            Key::Tab => b"\t",
            Key::Enter => b"\r",
        };
        if let Err(msg) = self.input(bytes) {
            self.output.append(format!("\r\n[{msg}]").as_bytes());
        }
        None
    }
    pub fn draw(&self, c: &mut Canvas) {
        let (fg, ink, teal) = ("#132F3D", "#FFFFFF", "#087E70");
        c.rect(0, 0, 640, 480, 0, "#F0F5F7");
        c.rect(0, 0, 640, 66, 0, ink);
        c.line(41, 23, 30, 34, 3, fg);
        c.line(30, 34, 41, 45, 3, fg);
        c.text(69, 33, &self.label, 21, fg, 377);
        let state = if self.demo {
            "预览"
        } else if !self.live {
            "会话结束"
        } else if self.remote {
            "默认密文"
        } else {
            "隔离用户"
        };
        c.rect(470, 12, 152, 42, 18, "#D4F3EA");
        c.center(546, 33, state, 17, teal, 142);
        c.rect(14, 75, 612, 253, 16, "#102B36");
        let limit = (self.output.rows.len() + 1).saturating_sub(self.page * ROWS);
        let start = limit.saturating_sub(ROWS);
        for (i, n) in (start..limit).enumerate() {
            let line = self.output.rows.get(n).unwrap_or(&self.output.row);
            c.text(
                26,
                96 + i as i32 * 21,
                line,
                16,
                if n == self.output.rows.len() {
                    "#82F2CB"
                } else {
                    "#E4F2F5"
                },
                588,
            );
        }
        for &(key, x, y, w, h, title) in KEYS {
            let enabled = self.hit(x + 1, y + 1).is_some();
            let (fill, color) = match key {
                _ if !enabled => ("#E7EFF2", "#8098A3"),
                Key::Input => (teal, ink),
                Key::Secret => ("#D4F3EA", teal),
                Key::Back => (ink, "#B83B48"),
                _ => (ink, fg),
            };
            let label = match key {
                Key::Back if !self.live => "返回",
                Key::Input if self.remote => "密文输入",
                Key::Secret if self.remote && !self.output.password() => "明文命令",
                Key::Secret if self.remote => "输入密码",
                _ => title,
            };
            c.rect(x, y, w, h, 14, fill);
            c.center(
                x + w / 2,
                y + h / 2,
                label,
                if h < 60 { 17 } else { 20 },
                color,
                w - 7,
            );
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn native_pty_round_trip() {
        let (mut master, mut slave) = open_pty().unwrap();
        master.write_all(b"test\n").unwrap();
        let mut buf = [0; 5];
        slave.read_exact(&mut buf).unwrap();
        assert_eq!(&buf, b"test\n");
        slave.write_all(b"reply").unwrap();
        master.read_exact(&mut buf).unwrap();
        assert_eq!(&buf, b"reply");
    }

    #[test]
    #[ignore = "on-device systemd test; uses only a transient local shell"]
    fn terminal_local_service() {
        let mut t = Terminal::new();
        t.start("sys.term", "", false).unwrap();
        for _ in 0..100 {
            t.poll();
            if t.output.row.contains("go:") || !t.live {
                break;
            }
            thread::sleep(Duration::from_millis(50));
        }
        t.write(r#"if [ "$EUID" -gt 0 ] && [ "$HOME" = /var/lib/minicpm-go-console ]; then printf '\nPTY-%s\n' VERIFIED; fi; exit"#).unwrap();
        for _ in 0..100 {
            t.poll();
            if !t.live {
                break;
            }
            thread::sleep(Duration::from_millis(50));
        }
        assert!(!t.live);
        assert!(t.output.rows.iter().any(|s| s == "PTY-VERIFIED"));
    }

    #[test]
    fn terminal_policy_and_targets() {
        assert!(shell("test", "sys.term", "user@host").is_err());
        for bad in [
            "",
            "-o@host",
            "bad@ssh:",
            "x@-host",
            "x@host:0",
            "x@host:65536",
            "x@host:22\nid",
            "user@host;id",
            "a@host -Fbad",
            "a:b@host",
        ] {
            assert!(shell("test", "sys.ssh", bad).is_err(), "{bad}");
        }
        for op in ["sys.sftp", "sys.ssh"] {
            let cmd = shell("test", op, "zed@host.local:2202").unwrap();
            let a = cmd
                .get_args()
                .map(|arg| arg.to_str().unwrap())
                .collect::<Vec<_>>();
            assert!(a.ends_with(&["--", "zed@host.local"]));
            for required in [
                "DynamicUser=yes",
                "PrivateDevices=yes",
                "NoNewPrivileges=yes",
                "ProtectSystem=strict",
                "2202",
                "StrictHostKeyChecking=ask",
                "ForwardAgent=no",
            ] {
                assert!(a.contains(&required));
            }
            assert!(!a.contains(&"/bin/bash"));
        }
    }

    #[test]
    fn terminal_chunked_utf8_ansi_and_history() {
        let mut output = Output::default();
        for b in "正在...\r完成\x1b[0m\r\nab\x08c\r\nPassword: ".as_bytes() {
            output.append(&[*b]);
        }
        assert_eq!(output.rows[0], "完成");
        assert_eq!(output.rows[1], "ac");
        assert!(output.password());
        output.append(&[b'\n'; 1000]);
        assert_eq!(output.rows.len(), 300);
        assert!(!output.password());
        output.append(&[b'X'; 43]);
        assert_eq!(output.row, "XXXXXXX");
    }

    #[test]
    fn terminal_demo_is_offline() {
        let mut t = Terminal::new();
        let mut c = Canvas::new();
        t.start("sys.ssh", "user@host", true).unwrap();
        assert!(t.connection.is_none());
        assert_eq!(t.press(420, 431), Some(true));
        assert_eq!(t.press(215, 431), Some(false));
        t.output.append("密码：".as_bytes());
        assert_eq!(t.press(215, 431), Some(true));
        assert!(!t.same_button(215, 431, 420, 431));
        assert!(t.write("a\nb").is_err());
        assert!(t.write(&"a".repeat(1024)).is_err());
        assert!(t.write("test").is_ok());
        t.draw(&mut c);
        t.press(66, 428);
        assert!(t.finished());
        assert!(t.write("test").is_err());
    }
}
