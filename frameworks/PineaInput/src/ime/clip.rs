//! Optional handoff from Settings. Only a generation ID is checked on draw.
//! A tap must match that ID. Payloads are never read from a secret field.
#[cfg(unix)]
pub(super) fn token() -> Option<u64> {
    use std::os::unix::fs::MetadataExt;
    let file = "/run/pinea-bt/clip";
    let m = std::fs::symlink_metadata(file).ok()?;
    if !m.is_file() || m.uid() != 0 || m.mode() & 0o077 != 0 || m.len() > 20 {
        return None;
    }
    std::fs::read_to_string(file).ok()?.parse().ok()
}

#[cfg(unix)]
fn exchange(mut socket: std::os::unix::net::UnixStream, id: u64) -> Option<String> {
    use std::{
        time::Duration,
        io::{Read, Write},
    };
    let timeout = Some(Duration::from_millis(25));
    socket.set_write_timeout(timeout).ok()?;
    socket.set_read_timeout(timeout).ok()?;
    writeln!(socket, "paste {id}").ok()?;
    socket.shutdown(std::net::Shutdown::Write).ok()?;
    let mut text = String::new();
    socket.take(121).read_to_string(&mut text).ok()?;
    if text.is_empty()
        || text.len() > 120
        || text.chars().count() > 36
        || text.chars().any(|c| {
            c.is_control()
                || matches!(c,'\u{202a}'..='\u{202e}'|'\u{2066}'..='\u{2069}'|'\u{2028}'|'\u{2029}')
        })
    {
        return None;
    }
    Some(text)
}

#[cfg(unix)]
pub(super) fn load(id: u64) -> Option<String> {
    if token() != Some(id) {
        return None;
    }
    exchange(
        std::os::unix::net::UnixStream::connect("/run/pinea-bt/control").ok()?,
        id,
    )
}
#[cfg(not(unix))]
pub(super) fn token() -> Option<u64> {
    None
}
#[cfg(not(unix))]
pub(super) fn load(_: u64) -> Option<String> {
    None
}

#[cfg(all(test, unix))]
#[test]
fn bluetooth_private_exchange() {
    use std::io::{Read, Write};
    use std::os::unix::net::UnixStream;
    for (body, ok) in [
        ("在路上", true),
        ("line\nend", false),
        ("x\u{202e}", false),
        ("", false),
        (&"a".repeat(37), false),
    ] {
        let (a, mut b) = UnixStream::pair().unwrap();
        b.write_all(body.as_bytes()).unwrap();
        b.shutdown(std::net::Shutdown::Write).unwrap();
        assert_eq!(exchange(a, 714).is_some(), ok);
        let mut command = String::new();
        b.read_to_string(&mut command).unwrap();
        assert_eq!(command, "paste 714\n");
    }
}
