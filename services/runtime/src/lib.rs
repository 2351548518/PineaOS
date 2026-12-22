//! Exclusive resource claims are scoped to a Unix connection, not a PID file.
//! No frames, command execution, device handles, or client-selected paths.
#[path = "../../../hardware/ax630c/media.rs"]
mod media;
#[path = "../../../hardware/ax630c/power.rs"]
mod power;
#[path = "../../../hardware/audio/paths.rs"]
mod audio;

use std::{
    io::{self, Read, Write},
    os::unix::net::{UnixListener, UnixStream},
    os::fd::FromRawFd,
    sync::{
        Arc,
        atomic::{AtomicU8, Ordering},
    },
    time::Duration,
};

#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Role {
    Camera,
    Audio,
    Power,
}

#[derive(Default)]
struct State {
    mask: AtomicU8,
    connected: AtomicU8,
}

struct Claim<'a>(&'a AtomicU8, u8);
impl Drop for Claim<'_> {
    fn drop(&mut self) {
        self.0.fetch_and(!self.1, Ordering::Release);
    }
}
impl State {
    fn reserve(&self, bits: u8) -> Option<Claim<'_>> {
        self.mask
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |used| {
                (used & bits == 0).then_some(used | bits)
            })
            .ok()?;
        Some(Claim(&self.mask, bits))
    }
    fn handle(&self, kind: Role, mut socket: UnixStream) -> io::Result<()> {
        let timeout = Some(Duration::from_millis(500));
        socket.set_read_timeout(timeout)?;
        socket.set_write_timeout(timeout)?;
        let mut buffer = [0u8; 32];
        let mut end = 0;
        loop {
            if end == buffer.len() {
                return socket.write_all(b"E");
            }
            socket.read_exact(&mut buffer[end..end + 1])?;
            if buffer[end] == b'\n' {
                break;
            }
            end += 1;
        }
        let line = &buffer[..end];
        match line {
            b"READ" if kind == Role::Power => {
                return socket.write_all(power::snapshot().as_bytes())
            }
            b"STATUS" => return writeln!(socket, "S1 {}", self.mask.load(Ordering::Acquire)),
            _ => (),
        }
        let Some(bits) = line.strip_prefix(b"HOLD ").and_then(|names| match kind {
            Role::Camera => media::engines(names),
            Role::Audio => audio::endpoints(names),
            Role::Power => None,
        }) else {
            return socket.write_all(b"E");
        };
        let Some(claim) = self.reserve(bits) else {
            return socket.write_all(b"B");
        };
        socket.set_read_timeout(None)?;
        socket.write_all(b"Y")?;
        // Hold until EOF, including SIGKILL of the client. No timers or polling.
        loop {
            match socket.read(&mut [0]) {
                Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
                _ => break,
            }
        }
        // Release before the peer sees EOF. A client can immediately reacquire.
        drop(claim);
        Ok(())
    }
}

pub fn serve(kind: Role) -> io::Result<()> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    let listener = match args.as_slice() {
        [flag, path] if flag == "--listen" => {
            // For isolated host tests only. Never unlink an existing socket.
            use std::os::unix::fs::PermissionsExt;
            let l = UnixListener::bind(path)?;
            std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o600))?;
            l
        }
        [] if std::env::var("LISTEN_PID").ok() == Some(std::process::id().to_string())
            && std::env::var("LISTEN_FDS").as_deref() == Ok("1") =>
        {
            // SAFETY: systemd socket activation gives the only descriptor to this process.
            unsafe { UnixListener::from_raw_fd(3) }
        }
        _ => {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "expected one systemd socket",
            ))
        }
    };
    let state = Arc::new(State::default());
    for incoming in listener.incoming() {
        let socket = match incoming {
            Err(e) if e.kind() == io::ErrorKind::Interrupted => continue,
            result => result?,
        };
        if state
            .connected
            .fetch_update(Ordering::AcqRel, Ordering::Acquire, |n| {
                (n < 12).then_some(n + 1)
            })
            .is_err()
        {
            continue;
        }
        let owner = Arc::clone(&state);
        if std::thread::Builder::new()
            .stack_size(128 * 1024)
            .spawn(move || {
                let _ = owner.handle(kind, socket);
                owner.connected.fetch_sub(1, Ordering::Release);
            })
            .is_err()
        {
            state.connected.fetch_sub(1, Ordering::Release);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn overlapping_claims_fail_without_losing_free_resources() {
        let state = State::default();
        let a = state.reserve(1).unwrap();
        assert!(state.reserve(3).is_none());
        let b = state.reserve(2).unwrap();
        drop(a);
        assert!(state.reserve(3).is_none());
        drop(b);
        assert!(state.reserve(3).is_some());
        assert!(audio::endpoints(b"camera").is_none());
        assert!(media::engines(b"speaker").is_none());
    }
}

#[cfg(test)]
mod protocol_tests {
    use super::*;
    fn connect(
        state: &Arc<State>,
        role: Role,
        command: &[u8],
        expected: u8,
    ) -> (UnixStream, std::thread::JoinHandle<()>) {
        let (mut user, socket) = UnixStream::pair().unwrap();
        let owner = Arc::clone(state);
        let t = std::thread::spawn(move || owner.handle(role, socket).unwrap());
        user.set_read_timeout(Some(Duration::from_secs(3))).unwrap();
        user.write_all(command).unwrap();
        let mut reply = [0];
        user.read_exact(&mut reply).unwrap();
        assert_eq!(reply[0], expected);
        (user, t)
    }
    #[test]
    fn close_releases_both_slots() {
        let state = Arc::new(State::default());
        let (a, worker) = connect(&state, Role::Camera, b"HOLD camera,npu\n", b'Y');
        connect(&state, Role::Camera, b"HOLD npu\n", b'B')
            .1
            .join()
            .unwrap();
        drop(a);
        worker.join().unwrap();
        let (a, worker) = connect(&state, Role::Camera, b"HOLD camera\n", b'Y');
        let (b, other) = connect(&state, Role::Camera, b"HOLD npu\n", b'Y');
        drop((a, b));
        worker.join().unwrap();
        other.join().unwrap();
        assert_eq!(state.mask.load(Ordering::Acquire), 0);
    }
    #[test]
    fn endpoints_deny_unknown_commands() {
        let state = Arc::new(State::default());
        connect(&state, Role::Audio, b"HOLD camera\n", b'E')
            .1
            .join()
            .unwrap();
        connect(&state, Role::Power, b"WRITE 99\n", b'E')
            .1
            .join()
            .unwrap();
        connect(&state, Role::Camera, b"HOLD invalid\n", b'E')
            .1
            .join()
            .unwrap();
        connect(&state, Role::Audio, &[b'x'; 32], b'E')
            .1
            .join()
            .unwrap();
    }
}
