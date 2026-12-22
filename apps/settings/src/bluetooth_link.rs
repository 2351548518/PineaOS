//! Single-owner local IPC. The UI never waits for BlueZ or for socket reads.
use std::sync::mpsc::{sync_channel, Receiver, SyncSender, TryRecvError};
use std::thread::{Builder, JoinHandle};
use super::State;

#[cfg(unix)]
fn exchange(cmd: &str) -> Option<State> {
    use std::io::{Read, Write};
    use std::net::Shutdown;
    use std::os::unix::net::UnixStream;
    use std::time::{Duration, Instant};
    let mut sock = UnixStream::connect("/run/pinea-bt/control").ok()?;
    let limit = Instant::now() + Duration::from_millis(200);
    sock.set_write_timeout(Some(Duration::from_millis(200)))
        .ok()?;
    sock.write_all(format!("{cmd}\n").as_bytes()).ok()?;
    sock.shutdown(Shutdown::Write).ok()?;
    let mut data = Vec::with_capacity(1024);
    let mut buf = [0u8; 4096];
    loop {
        sock.set_read_timeout(Some(limit.checked_duration_since(Instant::now())?))
            .ok()?;
        let n = sock.read(&mut buf).ok()?;
        if n == 0 {
            break;
        }
        if data.len() + n > 65536 {
            return None;
        }
        data.extend_from_slice(&buf[..n]);
    }
    State::parse(std::str::from_utf8(&data).ok()?)
}

#[cfg(not(unix))]
fn exchange(_cmd: &str) -> Option<State> {
    None
}

pub(super) struct Link {
    tx: Option<SyncSender<String>>,
    rx: Receiver<Option<State>>,
    worker: Option<JoinHandle<()>>,
}

impl Link {
    #[cfg(test)]
    pub fn mock() -> (Self, Receiver<String>, SyncSender<Option<State>>) {
        let (tx, commands) = sync_channel(2);
        let (responses, rx) = sync_channel(2);
        (
            Self {
                tx: Some(tx),
                rx,
                worker: None,
            },
            commands,
            responses,
        )
    }
    pub fn open() -> Option<Self> {
        let (tx, recv) = sync_channel::<String>(2);
        // One status read and at most one user action behind it. Both can
        // finish even if the user has already left the page.
        let (send, rx) = sync_channel(2);
        let worker = Builder::new()
            .name("settings-bt".into())
            .spawn(move || {
                while let Ok(cmd) = recv.recv() {
                    if send.send(exchange(&cmd)).is_err() {
                        break;
                    }
                }
            })
            .ok()?;
        Some(Self {
            tx: Some(tx),
            rx,
            worker: Some(worker),
        })
    }
    pub fn send(&self, cmd: String) -> bool {
        self.tx.as_ref().is_some_and(|q| q.try_send(cmd).is_ok())
    }
    pub fn poll(&self) -> Option<Option<State>> {
        match self.rx.try_recv() {
            Ok(v) => Some(v),
            Err(TryRecvError::Empty) => None,
            Err(TryRecvError::Disconnected) => Some(None),
        }
    }
}

impl Drop for Link {
    fn drop(&mut self) {
        // The host may unload this library as soon as pd_close returns.
        self.tx.take();
        if let Some(t) = self.worker.take() {
            let _ = t.join();
        }
    }
}
