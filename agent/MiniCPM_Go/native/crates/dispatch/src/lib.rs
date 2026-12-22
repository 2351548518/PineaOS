//! Worker selection and cooperative scheduling, independent of SQLite and the UI.
use std::path::Path;
use std::process::{Command, Stdio};
use std::time::Duration;

pub const IDLE: Duration = Duration::from_millis(350);
pub const STARTING: Duration = Duration::from_millis(50);
const STARTUP_WINDOW: Duration = Duration::from_millis(260);
const MAX_RUN_SECONDS: u64 = 100;

#[derive(Debug, PartialEq, Eq)]
pub enum Action {
    Kill,
    Wait(Duration),
}

/// Preserve the service ABI's whole-second watchdog and its short startup polls.
pub fn poll(elapsed: Duration, running: bool) -> Action {
    if !running || elapsed.as_secs() > MAX_RUN_SECONDS {
        Action::Kill
    } else if elapsed < STARTUP_WINDOW {
        Action::Wait(STARTING)
    } else {
        Action::Wait(IDLE)
    }
}

/// Unknown lanes must never fall through to the compatibility worker.
pub fn worker(root: &Path, lane: i32, id: i64) -> Option<Command> {
    if id <= 0 {
        return None;
    }
    let mut command = match lane {
        0 => {
            let mut compat = Command::new("/usr/local/bin/python3");
            compat.args(["-I", "-B"]).arg(root.join("worker.py"));
            compat
        }
        1 => Command::new(root.join("go-terminal")),
        2 => Command::new(root.join("go-agent")),
        _ => return None,
    };
    command
        .arg(id.to_string())
        .env_clear()
        .env("PATH", "/usr/bin:/bin")
        .env("MALLOC_ARENA_MAX", "1")
        .stdin(Stdio::null());
    Some(command)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn polling_boundaries_and_cancellation() {
        assert_eq!(
            poll(Duration::from_millis(259), true),
            Action::Wait(STARTING)
        );
        assert_eq!(poll(STARTUP_WINDOW, true), Action::Wait(IDLE));
        assert_eq!(
            poll(Duration::from_millis(100_999), true),
            Action::Wait(IDLE)
        );
        assert_eq!(poll(Duration::from_secs(101), true), Action::Kill);
        assert_eq!(poll(Duration::ZERO, false), Action::Kill);
    }

    #[test]
    fn lane_selection_and_argv() {
        let root = Path::new("/synthetic root");
        for (lane, program) in [
            (0, "/usr/local/bin/python3"),
            (1, "/synthetic root/go-terminal"),
            (2, "/synthetic root/go-agent"),
        ] {
            let command = worker(root, lane, 17).unwrap();
            assert_eq!(command.get_program(), program);
            let args: Vec<_> = command.get_args().collect();
            if lane == 0 {
                assert_eq!(args, ["-I", "-B", "/synthetic root/worker.py", "17"]);
            } else {
                assert_eq!(args, ["17"]);
            }
            assert_eq!(command.get_envs().count(), 2);
        }
    }

    #[test]
    fn reject_invalid_worker() {
        let root = Path::new("/test");
        for (lane, id) in [(-1, 1), (3, 1), (0, -1), (1, 0), (i32::MAX, 17)] {
            assert!(worker(root, lane, id).is_none());
        }
    }
}
