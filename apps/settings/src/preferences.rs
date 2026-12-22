//! Read only documented settings from the boot preferences file and update
//! one existing value after confirmation. No filenames, values, raw config or
//! vendor diagnostics are returned on failure. The SDK owns live policy checks.
#![cfg(target_os = "linux")]

use std::collections::BTreeMap;
use std::fs::{self, File, Metadata, OpenOptions, Permissions};
use std::io::{Read, Seek, Write};
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

const MAX: usize = 65_536;
const CONFIG: &str = "/boot/configs";
const FIELDS: &[(&str, &str, &str)] = &[
    ("locale", "locale", "maix_language_locale"),
    ("camera", "isp", "maix_npu_ai_isp"),
    ("comm", "method", "maix_comm_method"),
    ("comm", "port", "maix_comm_uart_port"),
    ("sound", "speaker", "maix_audio_output_volume"),
    ("sound", "mic", "maix_audio_input_volume"),
    ("usb", "mode", "maix_usb_mode"),
    ("usb", "ncm", "maix_usb_ncm"),
    ("usb", "rndis", "maix_usb_rndis"),
    ("usb", "mass_storage", "maix_usb_mass_storage"),
    ("usb", "uvc", "maix_usb_uvc"),
    ("usb", "hid_mouse", "maix_usb_hid_mouse"),
    ("usb", "hid_keyboard", "maix_usb_hid_keyboard"),
    ("usb", "hid_touchpad", "maix_usb_hid_touchpad"),
    ("usb", "hid_adb", "maix_usb_hid_adb"),
];

fn allowed(field: &str, value: &str) -> bool {
    match field {
        "locale" => matches!(value, "zh" | "en" | "zh-tw" | "ja"),
        "method" => matches!(value, "none" | "uart"),
        "port" => matches!(value, "default" | "uart1" | "uart2" | "uart3" | "uart4"),
        "mode" => matches!(value, "device" | "host"),
        "speaker" | "mic" => value
            .parse::<u8>()
            .is_ok_and(|n| n <= 100 && n.to_string() == value),
        "isp" | "ncm" | "rndis" | "uvc" | "hid_mouse" | "hid_keyboard" | "hid_touchpad" => {
            matches!(value, "0" | "1")
        }
        _ => false, // Includes read-only ADB and mass storage.
    }
}

type Index<'a> = BTreeMap<&'a str, (usize, &'a [u8])>;

fn parse(raw: &[u8]) -> Option<Index<'_>> {
    if raw.len() > MAX || raw.contains(&0) {
        return None;
    }
    let mut entries = Index::new();
    let mut offset = 0;
    for bytes in raw.split_inclusive(|b| matches!(b, b'\r' | b'\n')) {
        let start = offset;
        offset += bytes.len();
        let line = bytes
            .strip_suffix(b"\r")
            .or_else(|| bytes.strip_suffix(b"\n"))
            .unwrap_or(bytes);
        let trimmed = line.trim_ascii_start();
        if trimmed.is_empty() || trimmed.starts_with(b"#") {
            continue;
        }
        let eq = line.iter().position(|b| *b == b'=')?;
        let key = std::str::from_utf8(&line[..eq]).ok()?;
        let (group, name) = key.strip_prefix("maix_")?.split_once('_')?;
        let value = &line[eq + 1..];
        if group.is_empty()
            || name.is_empty()
            || !group.bytes().all(|b| b.is_ascii_alphanumeric())
            || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
            || value.iter().any(|b| *b < 32 || *b == b'=')
            || entries.insert(key, (start + eq + 1, value)).is_some()
        {
            return None;
        }
    }
    Some(entries)
}

fn public(raw: &[u8], section: &str) -> Option<String> {
    let entries = parse(raw)?;
    let mut result = String::new();
    for &(group, field, key) in FIELDS {
        if group != section {
            continue;
        }
        let value = match entries.get(key) {
            None | Some((_, b"")) => "—",
            Some((_, bytes)) => {
                let v = std::str::from_utf8(bytes).ok()?;
                let flag = (section == "usb" && field != "mode") || field == "isp";
                if !allowed(field, v)
                    && !(flag
                        && matches!(
                            v.to_ascii_lowercase().as_str(),
                            "1" | "0"
                                | "on"
                                | "off"
                                | "true"
                                | "false"
                                | "enable"
                                | "disable"
                                | "yes"
                                | "no"
                        ))
                {
                    // Unknown firmware representations go through its own read API.
                    return None;
                }
                v
            }
        };
        if !result.is_empty() {
            result.push('|');
        }
        result.push_str(field);
        result.push('=');
        result.push_str(value);
    }
    (!result.is_empty()).then_some(result)
}

fn changed(raw: &[u8], field: &str, before: &str, after: &str) -> Option<Vec<u8>> {
    if !allowed(field, before) || !allowed(field, after) {
        return None;
    }
    let &(group, _, key) = FIELDS.iter().find(|(_, name, _)| *name == field)?;
    let entries = parse(raw)?;
    let &(offset, old) = entries.get(key)?;
    if old != before.as_bytes() || raw.len() - old.len() + after.len() > MAX {
        return None;
    }
    if group == "usb"
        && !["maix_usb_ncm", "maix_usb_rndis"].iter().any(|&k| {
            if key == k {
                after == "1"
            } else {
                entries.get(k).is_some_and(|(_, b)| *b == b"1")
            }
        })
    {
        return None;
    }
    let mut out = Vec::with_capacity(raw.len() - old.len() + after.len());
    out.extend_from_slice(&raw[..offset]);
    out.extend_from_slice(after.as_bytes());
    out.extend_from_slice(&raw[offset + old.len()..]);
    Some(out)
}

#[derive(Eq, PartialEq)]
struct Id(u64, u64, u32, u32, u32, u64);
fn id(s: &Metadata) -> Id {
    Id(s.dev(), s.ino(), s.mode(), s.uid(), s.gid(), s.nlink())
}

fn bytes(file: &mut File) -> Option<Vec<u8>> {
    let mut raw = Vec::with_capacity(file.metadata().ok()?.len().min(MAX as u64) as usize);
    file.rewind().ok()?;
    file.take((MAX + 1) as u64).read_to_end(&mut raw).ok()?;
    (raw.len() <= MAX).then_some(raw)
}

fn matches(path: &Path, file: &mut File, expected: &Id, raw: &[u8]) -> bool {
    let (Ok(info), Ok(fd)) = (path.symlink_metadata(), file.metadata()) else {
        return false;
    };
    info.is_file()
        && info.nlink() == 1
        && info.len() == raw.len() as u64
        && id(&info) == *expected
        && id(&fd) == *expected
        && bytes(file).as_deref() == Some(raw)
}

unsafe extern "C" {
    fn geteuid() -> u32;
}
// Linux arm64's file flags differ from the x86_64 Linux test host.
#[cfg(any(target_arch = "aarch64", target_arch = "arm"))]
const NOFOLLOW: i32 = 0o100000;
#[cfg(not(any(target_arch = "aarch64", target_arch = "arm")))]
const NOFOLLOW: i32 = 0o400000;

fn open(path: &Path, write: bool) -> Option<(File, Vec<u8>)> {
    let st = path.symlink_metadata().ok()?;
    if !st.is_file()
        || st.nlink() != 1
        || st.len() > MAX as u64
        || st.uid() != unsafe { geteuid() }
        || path.canonicalize().ok()? != path
    {
        return None;
    }
    let mut file = OpenOptions::new()
        .read(true)
        .custom_flags(NOFOLLOW | 0o4000)
        .open(path)
        .ok()?;
    if write {
        file.try_lock().ok()?;
    }
    if id(&file.metadata().ok()?) != id(&st) {
        return None;
    }
    let raw = bytes(&mut file)?;
    matches(path, &mut file, &id(&st), &raw).then_some((file, raw))
}

struct Stage {
    file: File,
    path: PathBuf,
    installed: bool,
}
impl Stage {
    fn create(parent: &Path) -> Option<Self> {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        for _ in 0..16 {
            let seq = NEXT.fetch_add(1, Ordering::Relaxed);
            let path = parent.join(format!(".pinea-settings-{}-{seq}", std::process::id()));
            match OpenOptions::new()
                .read(true)
                .write(true)
                .create_new(true)
                .mode(0o600)
                .open(&path)
            {
                Ok(file) => {
                    return Some(Self {
                        file,
                        path,
                        installed: false,
                    })
                }
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(_) => return None,
            }
        }
        None
    }
}
impl Drop for Stage {
    fn drop(&mut self) {
        if !self.installed {
            if let (Ok(fd), Ok(cur)) = (self.file.metadata(), self.path.symlink_metadata()) {
                if id(&fd) == id(&cur) {
                    let _ = fs::remove_file(&self.path);
                }
            }
        }
    }
}

// Both inodes stay locked until readback completes. On a failed readback,
// restore only the exact file this transaction installed. Never overwrite a
// concurrent writer's edit or leave a backup of the shared config.
fn replace(
    path: &Path,
    original: &mut File,
    before: &[u8],
    after: &[u8],
    policy: Option<&dyn Fn(i32) -> bool>,
) -> Option<()> {
    let parent = path.parent()?;
    let old = original.metadata().ok()?;
    let mut stage = Stage::create(parent)?;
    let f = &mut stage.file;
    f.try_lock().ok()?;
    if f.metadata().ok()?.mode() != old.mode() {
        f.set_permissions(Permissions::from_mode(old.mode() & 0o7777))
            .ok()?;
    }
    let new = f.metadata().ok()?;
    if new.dev() != old.dev()
        || new.uid() != old.uid()
        || new.gid() != old.gid()
        || new.mode() != old.mode()
        || new.nlink() != 1
    {
        return None;
    }
    f.write_all(after).ok()?;
    f.sync_all().ok()?;
    if policy.is_some_and(|p| !p(1))
        || !matches(&stage.path, f, &id(&new), after)
        || !matches(path, original, &id(&old), before)
        || id(&path.symlink_metadata().ok()?) != id(&old)
    {
        return None;
    }
    fs::rename(&stage.path, path).ok()?;
    stage.installed = true;
    if let Ok(dir) = File::open(parent) {
        let _ = dir.sync_all();
    }
    if !matches(path, f, &id(&new), after) {
        return None;
    }
    if policy.is_some_and(|p| !p(2)) {
        if matches(path, f, &id(&new), after) {
            let _ = replace(path, f, after, before, None);
        }
        return None;
    }
    matches(path, f, &id(&new), after).then_some(())
}

fn apply(
    path: &Path,
    field: &str,
    before: &str,
    after: &str,
    policy: &dyn Fn(i32) -> bool,
) -> Option<()> {
    if !allowed(field, before) || !allowed(field, after) || !policy(1) {
        return None;
    }
    let (mut file, raw) = open(path, true)?;
    let updated = changed(&raw, field, before, after)?;
    if raw == updated {
        let previous = id(&file.metadata().ok()?);
        return (policy(2) && matches(path, &mut file, &previous, &raw)).then_some(());
    }
    replace(path, &mut file, &raw, &updated, Some(policy))
}

/// # Safety
/// The caller supplies disjoint, valid input/output buffers for this call.
/// Only whitelisted public fields are copied to the result.
#[no_mangle]
pub unsafe extern "C" fn pd_settings_read(
    section: *const u8,
    n: usize,
    out: *mut u8,
    cap: usize,
) -> isize {
    if section.is_null() || n == 0 || n > 16 || out.is_null() {
        return -1;
    }
    std::panic::catch_unwind(|| {
        let section = std::str::from_utf8(std::slice::from_raw_parts(section, n)).ok()?;
        if !FIELDS.iter().any(|(group, _, _)| *group == section) {
            return None;
        }
        let (_, raw) = open(Path::new(CONFIG), false)?;
        let value = public(&raw, section)?;
        if value.len() > cap {
            return None;
        }
        std::ptr::copy_nonoverlapping(value.as_ptr(), out, value.len());
        Some(value.len() as isize)
    })
    .ok()
    .flatten()
    .unwrap_or(-1)
}

/// # Safety
/// The adapter owns the input slice and synchronous callback. A callback
/// result other than exactly 1 vetoes the operation. The file path is fixed.
#[no_mangle]
pub unsafe extern "C" fn pd_settings_write(
    data: *const u8,
    n: usize,
    check: Option<extern "C" fn(i32) -> i32>,
) -> i32 {
    let Some(check) = check else { return 0 };
    if data.is_null() || n == 0 || n > 64 {
        return 0;
    }
    std::panic::catch_unwind(|| {
        let text = std::str::from_utf8(std::slice::from_raw_parts(data, n)).ok()?;
        let (field, values) = text.split_once(':')?;
        let (before, after) = values.split_once(':')?;
        apply(Path::new(CONFIG), field, before, after, &|phase| {
            check(phase) == 1
        })
    })
    .ok()
    .flatten()
    .is_some() as i32
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{symlink, DirBuilderExt};
    const SAMPLE:&[u8]=b"# Demo\r\nmaix_language_locale=zh\r\nmaix_audio_output_volume=25\nmaix_audio_input_volume=45\nmaix_other_keep=\xff";

    struct Fixture(PathBuf);
    impl Fixture {
        fn new() -> Self {
            static NEXT: AtomicU64 = AtomicU64::new(0);
            let base = std::env::temp_dir().canonicalize().unwrap().join(format!(
                "pinea-pref-test-{}-{}",
                std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)
            ));
            fs::DirBuilder::new().mode(0o700).create(&base).unwrap();
            let path = base.join("sample");
            fs::write(&path, SAMPLE).unwrap();
            fs::set_permissions(&path, Permissions::from_mode(0o640)).unwrap();
            Self(path)
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_file(&self.0);
            let _ = fs::remove_dir(self.0.parent().unwrap());
        }
    }

    #[test]
    fn only_publish_known_values_in_adapter_order() {
        assert_eq!(public(SAMPLE, "sound").unwrap(), "speaker=25|mic=45");
        assert_eq!(public(SAMPLE, "locale").unwrap(), "locale=zh");
        assert_eq!(public(SAMPLE, "camera").unwrap(), "isp=—");
        assert!(public(SAMPLE, "other").is_none());
        assert!(public(b"maix_language_locale=zh|other", "locale").is_none());
        let raw = b"maix_comm_method=uart\nmaix_comm_uart_port=uart4\nmaix_npu_ai_isp=1";
        assert_eq!(public(raw, "comm").unwrap(), "method=uart|port=uart4");
        assert_eq!(public(raw, "camera").unwrap(), "isp=1");
        for bad in [
            b"\x00".as_slice(),
            b"maix_audio_input_volume=45",
            b"unknown",
            b"maix_x_y=a=b",
        ] {
            assert!(changed(&[SAMPLE, b"\n", bad].concat(), "mic", "45", "55").is_none());
        }
        for value in ["01", "-1", "101", "+3", "1\n", "5|other", "٥"] {
            assert!(changed(SAMPLE, "mic", "45", value).is_none());
        }
    }

    #[test]
    fn commit_is_limited_to_one_field_and_checks_readback() {
        let f = Fixture::new();
        let raw=b"# Demo\r\nmaix_language_locale=zh-tw\r\nmaix_audio_output_volume=25\nmaix_audio_input_volume=45\nmaix_other_keep=\xff";
        assert_eq!(
            apply(&f.0, "locale", "zh", "zh-tw", &|phase| phase == 1
                || (phase == 2 && fs::read(&f.0).unwrap() == raw)),
            Some(())
        );
        assert_eq!(fs::read(&f.0).unwrap(), raw);
        assert_eq!(fs::metadata(&f.0).unwrap().mode() & 0o777, 0o640);
        assert!(apply(&f.0, "locale", "zh", "ja", &|_| true).is_none());
        assert!(apply(&f.0, "locale", "zh-tw", "ja", &|phase| phase == 1).is_none());
        assert_eq!(fs::read(&f.0).unwrap(), raw);
        assert_eq!(fs::read_dir(f.0.parent().unwrap()).unwrap().count(), 1);
    }

    #[test]
    fn usb_preserves_network_and_rechecks_guard_under_lock() {
        let f = Fixture::new();
        let raw=b"maix_usb_rndis=1\nmaix_usb_ncm=0\nmaix_usb_uvc=1\nmaix_usb_hid_adb=1\nmaix_usb_mass_storage=0\n";
        fs::write(&f.0, raw).unwrap();
        for field in ["rndis", "hid_adb", "mass_storage"] {
            assert!(changed(raw, field, "1", "0").is_none());
        }
        assert!(changed(raw, "mass_storage", "0", "1").is_none());
        let calls = std::cell::Cell::new(0);
        assert!(apply(&f.0, "uvc", "1", "0", &|phase| {
            assert_eq!(phase, 1);
            calls.set(calls.get() + 1);
            calls.get() == 1
        })
        .is_none());
        assert_eq!(calls.get(), 2);
        assert_eq!(fs::read(&f.0).unwrap(), raw);
    }

    #[test]
    fn reject_aliases_locks_and_concurrent_edits() {
        let f = Fixture::new();
        let alias = f.0.with_file_name("alias");
        symlink(&f.0, &alias).unwrap();
        assert!(apply(&alias, "speaker", "25", "0", &|_| true).is_none());
        fs::remove_file(&alias).unwrap();
        fs::hard_link(&f.0, &alias).unwrap();
        assert!(apply(&f.0, "speaker", "25", "0", &|_| true).is_none());
        fs::remove_file(alias).unwrap();
        let lock = File::open(&f.0).unwrap();
        lock.try_lock().unwrap();
        assert!(apply(&f.0, "speaker", "25", "0", &|_| true).is_none());
        drop(lock);
        for where_ in [2, 3] {
            fs::write(&f.0, SAMPLE).unwrap();
            let calls = std::cell::Cell::new(0);
            assert!(apply(&f.0, "speaker", "25", "0", &|phase| {
                calls.set(calls.get() + 1);
                if calls.get() == where_ {
                    fs::write(&f.0, b"external").unwrap();
                }
                phase == 1
            })
            .is_none());
            assert_eq!(fs::read(&f.0).unwrap(), b"external");
        }
    }
}
