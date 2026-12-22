// Linux session scheduling and gesture routing. A descriptor is borrowed for
// this poll only. Input ownership and reads always stay with the Maix driver.
#[repr(C)]
#[derive(Clone, Copy)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}
#[cfg(target_os = "linux")]
extern "C" {
    fn poll(fds: *mut PollFd, n: usize, timeout: i32) -> i32;
}

const DOWN: i32 = 1;
const ANIMATION: i32 = 2;
const DIALOG: i32 = 4;
const QUIET: i32 = 8;
const PET: i32 = 16;

#[no_mangle]
pub extern "C" fn pinea_deadline(ms: i32, flags: i32) -> i32 {
    let cap = if flags & ANIMATION != 0 {
        7
    } else if flags & DOWN != 0 {
        12
    } else if flags & DIALOG != 0 {
        28
    } else if flags & PET != 0 {
        38
    } else if flags & QUIET != 0 {
        200
    } else {
        85
    };
    ms.clamp(0, cap)
}

#[no_mangle]
pub extern "C" fn pinea_wait_input(input: i32, peer: i32, ms: i32, flags: i32) -> i32 {
    if input < 0 || peer == input || peer < -1 {
        return -1;
    }
    #[cfg(target_os = "linux")]
    unsafe {
        let mut fds = [
            PollFd {
                fd: input,
                events: 1,
                revents: 0,
            },
            PollFd {
                fd: peer,
                events: 1,
                revents: 0,
            },
        ];
        let result = poll(
            fds.as_mut_ptr(),
            if peer < 0 { 1 } else { 2 },
            pinea_deadline(ms, flags),
        );
        if result < 0 || fds.iter().any(|fd| fd.revents & 0x38 != 0) {
            return -1;
        }
        return (fds[0].revents as i32 & 1) | ((fds[1].revents as i32 & 1) << 1);
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (ms, flags);
        -1
    }
}

#[no_mangle]
pub extern "C" fn pinea_edge(x: i32, y: i32, delta_x: i32, delta_y: i32) -> i32 {
    let (dx, dy) = (i64::from(delta_x), i64::from(delta_y));
    if dy.abs() * 4 >= dx.abs() * 5 {
        if y >= 456 && dy <= -58 {
            return 2;
        }
        if y < 24 && dy >= 58 {
            return 3;
        }
    }
    if dx.abs() * 4 >= dy.abs() * 5 && ((x < 22 && dx >= 60) || (x >= 618 && dx <= -60)) {
        return 1;
    }
    0
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn directions() {
        for (x, y, dx, dy, want) in [
            (0, 230, 59, 0, 0),
            (21, 240, 60, 48, 1),
            (22, 200, 200, 0, 0),
            (618, 455, -61, 49, 0),
            (619, 200, -150, 0, 1),
            (360, 456, 0, -58, 2),
            (640, 15, 1, 100, 3),
            (0, 470, 3, -122, 2),
            (0, 460, 102, -14, 1),
            (305, 40, i32::MIN, i32::MAX, 0),
        ] {
            assert_eq!(pinea_edge(x, y, dx, dy), want);
        }
    }
    #[test]
    fn bounds() {
        assert_eq!(pinea_deadline(500, QUIET), 200);
        assert_eq!(pinea_deadline(500, ANIMATION | QUIET | DOWN), 7);
        assert_eq!(pinea_deadline(500, DOWN | QUIET | PET), 12);
        assert_eq!(pinea_deadline(500, PET | QUIET), 38);
        assert_eq!(pinea_deadline(-1, 0), 0);
        assert_eq!(pinea_deadline(3, 0), 3);
        assert_eq!(pinea_wait_input(5, 5, 100, 0), -1);
    }
    #[cfg(target_os = "linux")]
    #[test]
    fn observe_without_consuming() {
        use std::os::unix::net::UnixDatagram;
        use std::os::fd::AsRawFd;
        let (a, b) = UnixDatagram::pair().unwrap();
        let (c, d) = UnixDatagram::pair().unwrap();
        let check = || pinea_wait_input(a.as_raw_fd(), c.as_raw_fd(), 0, 0);
        assert_eq!(check(), 0);
        d.send(b"x").unwrap();
        assert_eq!(check(), 2);
        b.send(b"y").unwrap();
        assert_eq!(check(), 3);
        let mut buf = [0; 1];
        assert_eq!(c.recv(&mut buf).unwrap(), 1);
        assert_eq!(&buf, b"x");
        assert_eq!(check(), 1);
    }
}
