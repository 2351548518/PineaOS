//! Loopback runtime. The C++ adapter owns one SQLite connection. No Rust thread
//! shares the connection. Each FFI pointer is borrowed for one synchronous call.
use std::{fs, io, net::TcpListener, ffi::c_char, process::Child, path::Path, time::Instant};
use go_dispatch::{self as dispatch, Action};
mod ipc;
extern "C" {
    fn go_api(path: *const c_char, body: *const c_char, admin: bool) -> *const c_char;
    fn go_tick(busy: bool) -> i64;
    fn go_take_wake() -> bool;
    fn go_running(id: i64) -> bool;
    fn go_worker_lane(id: i64) -> i32;
    fn go_reap(id: i64);
    fn go_stopping() -> bool;
}
const ROOT: &str = match option_env!("MINICPM_RUNTIME_ROOT") {
    Some(value) => value,
    None => "/opt/pineacam/minicpm-go",
};
type Result<T> = io::Result<T>;
fn invalid() -> io::Error {
    io::ErrorKind::InvalidData.into()
}

fn run(port: u16) -> Result<()> {
    let key = fs::read_to_string("admin.token")?;
    let voice = fs::read_to_string("voice.token")?;
    let (key, voice) = (key.trim(), voice.trim());
    if key.len() < 32 || voice.len() < 32 || key == voice {
        return Err(invalid());
    }
    let listener = TcpListener::bind(("127.0.0.1", port))?;
    listener.set_nonblocking(true)?;
    let mut child: Option<(i64, Child, Instant)> = None;
    let mut next = Instant::now();
    let mut io = ipc::Reactor::new();
    let mut failure = None;
    while !unsafe { go_stopping() } {
        if let Err(e) = io.pump(&listener, key, voice, next) {
            failure = Some(e);
            break;
        }
        if !unsafe { go_take_wake() } && Instant::now() < next {
            continue;
        }
        next = Instant::now() + dispatch::IDLE;
        if let Some((id, p, started)) = &mut child {
            let delay = match dispatch::poll(started.elapsed(), unsafe { go_running(*id) }) {
                Action::Kill => {
                    let _ = p.kill();
                    dispatch::IDLE
                }
                Action::Wait(delay) => delay,
            };
            if p.try_wait()?.is_some() {
                unsafe { go_reap(*id) };
                child = None;
            } else {
                next = Instant::now() + delay;
            }
        }
        let id = unsafe { go_tick(child.is_some()) };
        if id > 0 {
            let Some(mut command) =
                dispatch::worker(Path::new(ROOT), unsafe { go_worker_lane(id) }, id)
            else {
                unsafe { go_reap(id) };
                continue;
            };
            match command.spawn() {
                Ok(p) => {
                    child = Some((id, p, Instant::now()));
                    next = Instant::now() + dispatch::STARTING;
                }
                Err(_) => unsafe { go_reap(id) },
            }
        }
    }
    if let Some((_, mut p, _)) = child {
        let _ = p.kill();
        let _ = p.wait();
    }
    match failure {
        Some(e) => Err(e),
        None => Ok(()),
    }
}
#[cfg_attr(not(test), no_mangle)]
pub extern "C" fn go_run(port: u16) -> i32 {
    match run(port) {
        Ok(()) => 0,
        Err(e) => {
            eprintln!("MiniCPM Go: {e}");
            1
        }
    }
}
