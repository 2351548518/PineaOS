//! Bluetooth HID keys are consumed only by the active editor. No grab, key
//! recording or background input client. The kernel owns repeat and pairing.
use super::ime::Key;
use std::{
    cell::RefCell,
    fs::{self, File, OpenOptions},
    io::{self, Read},
    os::unix::fs::OpenOptionsExt,
    time::{Duration, Instant},
};

#[derive(Default)]
struct State {
    shift: u8,
    caps: bool,
    blocked: u8,
}
impl State {
    fn key(&mut self, code: u16, value: i32) -> Option<Key> {
        if matches!(code, 42 | 54) {
            let bit = if code == 42 { 1 } else { 2 };
            if value > 0 {
                self.shift |= bit
            } else {
                self.shift &= !bit
            }
            return None;
        }
        if let Some(i) = [29, 97, 56, 100, 125, 126].iter().position(|&k| code == k) {
            if value > 0 {
                self.blocked |= 1 << i
            } else {
                self.blocked &= !(1 << i)
            }
            return None;
        }
        if code == 58 && value == 1 {
            self.caps = !self.caps;
            return None;
        }
        if value < 1 || self.blocked != 0 {
            return None;
        }
        let upper = self.shift != 0;
        let char_key = |c: u8| {
            Key::Char(if upper ^ self.caps {
                c.to_ascii_uppercase()
            } else {
                c
            } as char)
        };
        Some(match code {
            1 => Key::Cancel,
            14 => Key::Backspace,
            111 => Key::Delete,
            105 => Key::Left,
            106 => Key::Right,
            102 => Key::Home,
            107 => Key::End,
            104 => Key::PageUp,
            109 => Key::PageDown,
            28 | 96 if value == 1 => {
                if upper {
                    Key::Enter
                } else {
                    Key::Submit
                }
            }
            57 => Key::Char(' '),
            16..=25 => char_key(b"qwertyuiop"[(code - 16) as usize]),
            30..=38 => char_key(b"asdfghjkl"[(code - 30) as usize]),
            44..=50 => char_key(b"zxcvbnm"[(code - 44) as usize]),
            _ => {
                let c = [
                    2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 26, 27, 39, 40, 41, 43, 51, 52, 53,
                ]
                .iter()
                .position(|&n| code == n)?;
                let symbols = if upper {
                    b"!@#$%^&*()_+{}:\"~|<>?"
                } else {
                    b"1234567890-=[];'`\\,./"
                };
                Key::Char(symbols[c] as char)
            }
        })
    }
}
struct Reader {
    fd: File,
    state: State,
}
impl Reader {
    fn find() -> Option<Self> {
        for entry in fs::read_dir("/sys/class/input").ok()?.flatten() {
            let name = entry.file_name();
            let name = name.to_string_lossy();
            if !name.starts_with("event") {
                continue;
            }
            let p = entry.path().join("device");
            if !fs::read_to_string(p.join("id/bustype")).is_ok_and(|s| s.trim() == "0005") {
                continue;
            }
            let Some(keys) = fs::read_to_string(p.join("capabilities/key"))
                .ok()
                .and_then(|s| u64::from_str_radix(s.split_whitespace().last()?, 16).ok())
            else {
                continue;
            };
            if keys & (1 << 30) == 0 || keys & (1 << 28) == 0 {
                continue;
            }
            if let Ok(fd) = OpenOptions::new()
                .read(true)
                .custom_flags(0x20800)
                .open(format!("/dev/input/{name}"))
            {
                return Some(Self {
                    fd,
                    state: State::default(),
                });
            }
        }
        None
    }
    fn read(&mut self) -> io::Result<Option<Key>> {
        for _ in 0..32 {
            let mut ev = [0u8; 24];
            match self.fd.read(&mut ev) {
                Ok(24) if ev[16..18] == [1, 0] => {
                    if let Some(k) = self.state.key(
                        u16::from_le_bytes([ev[18], ev[19]]),
                        i32::from_le_bytes(ev[20..].try_into().unwrap()),
                    ) {
                        return Ok(Some(k));
                    }
                }
                Ok(24) => {
                    if ev[16..20] == [0, 0, 3, 0] {
                        self.state = State::default()
                    }
                }
                Err(e) if e.kind() == io::ErrorKind::WouldBlock => break,
                _ => return Err(io::ErrorKind::BrokenPipe.into()),
            }
        }
        Ok(None)
    }
}
thread_local! {static ACTIVE: RefCell<(Option<Reader>,Instant)>=RefCell::new((None,Instant::now()));}
pub fn poll(enabled: bool) -> Option<Key> {
    ACTIVE.with(|slot| {
        let mut slot = slot.borrow_mut();
        if !enabled {
            if slot.0.is_some() {
                slot.0 = None;
                slot.1 = Instant::now()
            }
            return None;
        }
        if slot.0.is_none() && Instant::now() >= slot.1 {
            slot.1 = Instant::now() + Duration::from_millis(1200);
            slot.0 = Reader::find()
        }
        // Opening Control Centre transfers keyboard focus to the system.
        // Drop the device so keys typed while hidden are never replayed.
        slot.0.as_ref()?;
        let foreground = fs::read_to_string("/run/pineadesk/state").unwrap_or_default();
        if !matches!(
            foreground.split_whitespace().nth(1),
            Some("active" | "system")
        ) {
            slot.0 = None;
            slot.1 = Instant::now() + Duration::from_millis(150);
            return None;
        }
        match slot.0.as_mut()?.read() {
            Ok(k) => k,
            Err(_) => {
                slot.0 = None;
                None
            }
        }
    })
}

#[test]
fn hid_typing_and_modifiers() {
    let mut s = State::default();
    assert!(matches!(s.key(30, 1), Some(Key::Char('a'))));
    s.key(42, 1);
    assert!(matches!(s.key(30, 1), Some(Key::Char('A'))));
    assert!(matches!(s.key(2, 1), Some(Key::Char('!'))));
    s.key(42, 0);
    s.key(29, 1);
    assert!(s.key(30, 1).is_none());
    s.key(29, 0);
    assert!(matches!(s.key(28, 1), Some(Key::Submit)));
    assert!(s.key(28, 2).is_none());
}
