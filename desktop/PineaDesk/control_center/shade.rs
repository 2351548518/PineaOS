// Single-contact top window. A contact has exactly one owner for its lifetime.
use super::{buffers, copy, ROW, SIZE};
const PASS: i32 = 0;
const HOLD: i32 = 1;
const MOVE: i32 = 2;
const SHOW: i32 = 3;
const HIDE: i32 = 4;
const CANCEL: i32 = 5;
const RESET: i32 = 6;
const TAP: i32 = 7;
const CLOSED: i32 = 0;
const ABOVE: i32 = 1;
const BELOW: i32 = 2;
const INSIDE: i32 = 3;

/// state = owner, open, x0, y0, last_x, last_y, max_distance, rows,
/// velocity anchor (y,ms), last distinct (y,ms), release velocity (px/s).
/// A release packet may have zero or stale coordinates. Use the last down.
#[no_mangle]
pub unsafe extern "C" fn pinea_window_event(
    raw: *mut i32,
    n: usize,
    x: i32,
    y: i32,
    down: i32,
    ms: i32,
) -> i32 {
    if raw.is_null() || n != 13 {
        return -1;
    }
    let s = &mut *(raw as *mut [i32; 13]);
    let (x, y) = (x.clamp(0, 639), y.clamp(0, 479));
    if s[0] == CLOSED {
        if down == 0 {
            return if s[1] != 0 { HOLD } else { PASS };
        }
        s[0] = if s[1] != 0 {
            INSIDE
        } else if y < 24 {
            ABOVE
        } else {
            BELOW
        };
        s[2] = x;
        s[3] = y;
        s[6] = 0;
        s[8] = y;
        s[9] = ms;
        s[10] = y;
        s[11] = ms;
        s[12] = 0;
    }
    if s[0] == BELOW {
        if down == 0 {
            s[0] = CLOSED
        }
        return PASS;
    }
    if down != 0 {
        s[4] = x;
        s[5] = y;
        if y != s[10] {
            // Ignore duplicate polls. A held finger has zero release velocity.
            let dt = ms.wrapping_sub(s[9]);
            let elapsed = ms.wrapping_sub(s[11]);
            if !(0..=120).contains(&elapsed) {
                s[8] = y;
                s[9] = ms;
                s[12] = 0;
            } else if (y - s[10]) * s[12].signum() <= -12 && elapsed >= 12 {
                s[12] = (y - s[10]) * 1000 / elapsed;
                s[8] = s[10];
                s[9] = s[11];
            } else if dt >= 18 {
                let v = (y - s[8]) * 1000 / dt;
                s[12] = if v * s[12].signum() < 0 {
                    v
                } else {
                    (s[12] + v * 3) / 4
                };
                if dt >= 47 {
                    s[8] = s[10];
                    s[9] = s[11]
                }
            }
            s[10] = y;
            s[11] = ms;
        }
    }
    let dx = s[4] - s[2];
    let dy = s[5] - s[3];
    s[6] = s[6].max(dx.abs() + dy.abs());
    let owner = s[0];
    let upright = 4 * dy.abs() >= 5 * dx.abs();
    if down != 0 {
        let rows = if owner == ABOVE {
            if dy >= 7 && dy > dx.abs() {
                (dy * 122 / 100).min(480)
            } else {
                0
            }
        } else if dy < -7 && -dy > dx.abs() {
            (480 + dy * 135 / 100).max(0)
        } else {
            480
        };
        if rows == s[7] {
            return HOLD;
        }
        s[7] = rows;
        return MOVE;
    }
    s[0] = CLOSED;
    let v = if (0..=86).contains(&ms.wrapping_sub(s[11])) {
        s[12]
    } else {
        0
    };
    // One-step compact shade: short deliberate flicks count; a fast reversal
    // cancels an otherwise committed drag. Never expand from a tap.
    if owner == ABOVE {
        if upright && ((dy >= 58 && v > -520) || (dy >= 32 && v >= 520)) {
            s[1] = 1;
            return SHOW;
        }
        return CANCEL;
    }
    let back =
        dx.abs() * 4 >= dy.abs() * 5 && ((s[2] < 22 && dx >= 60) || (s[2] >= 618 && dx <= -60));
    if back || (upright && ((dy <= -58 && v < 520) || (dy <= -32 && v <= -520))) {
        s[1] = 0;
        return HIDE;
    }
    if s[6] < 22 {
        TAP
    } else {
        RESET
    }
}

/// Cubic deceleration with a bounded duration independent of client frame rate.
#[no_mangle]
pub extern "C" fn pinea_window_rows(start: i32, target: i32, elapsed_ms: i32) -> i32 {
    let (a, b) = (start.clamp(0, 480), target.clamp(0, 480));
    let span = 57 + (a - b).abs() * 95 / 480;
    let left = (span - elapsed_ms.clamp(0, span)) as i64;
    b + (((a - b) as i64 * left * left * left) / (span as i64 * span as i64 * span as i64)) as i32
}

/// Slide the sheet over a still-live window. Darken only the exposed background.
/// Both sources must contain SIZE readable bytes. No output aliases either input.
#[no_mangle]
pub unsafe extern "C" fn pinea_window_frame(
    base: *const u8,
    panel: *const u8,
    out: *mut u8,
    len: usize,
    rows: i32,
) -> i32 {
    if !buffers(base, panel, out, len) || !(0..=480).contains(&rows) {
        return -1;
    }
    let count = rows as usize * ROW;
    copy(panel.add(SIZE - count), out, count);
    if count == 0 {
        copy(base, out, SIZE);
        return 0;
    }
    let gain = 256 - (rows * 93 / 480) as u16;
    let src = core::slice::from_raw_parts(base.add(count), SIZE - count);
    let dst = core::slice::from_raw_parts_mut(out.add(count), SIZE - count);
    for (d, s) in dst.iter_mut().zip(src.iter()) {
        *d = (((*s as u16) * gain) >> 8) as u8
    }
    0
}
#[cfg(test)]
mod test {
    use super::*;
    fn event(s: &mut [i32; 13], x: i32, y: i32, d: i32) -> i32 {
        unsafe { pinea_window_event(s.as_mut_ptr(), 13, x, y, d, 0) }
    }
    #[test]
    fn release_uses_velocity() {
        for (dt, expect) in [(45, SHOW), (250, CANCEL)] {
            let mut s = [0; 13];
            unsafe {
                pinea_window_event(s.as_mut_ptr(), 13, 240, 9, 1, 0);
                pinea_window_event(s.as_mut_ptr(), 13, 240, 51, 1, dt);
                assert_eq!(
                    pinea_window_event(s.as_mut_ptr(), 13, 0, 0, 0, dt + 8),
                    expect
                );
            }
        }
        let mut s = [0; 13];
        unsafe {
            for (t, y) in [(0, 10), (65, 80), (105, 181), (155, 95)] {
                pinea_window_event(s.as_mut_ptr(), 13, 240, y, 1, t);
            }
            assert_eq!(pinea_window_event(s.as_mut_ptr(), 13, 0, 0, 0, 161), CANCEL);
        }
    }
    #[test]
    fn origin_keeps_contact() {
        let mut s = [0; 13];
        assert_eq!(event(&mut s, 5, 24, 1), PASS);
        assert_eq!(event(&mut s, 5, 0, 1), PASS);
        assert_eq!(event(&mut s, 5, 120, 1), PASS);
        assert_eq!(event(&mut s, 0, 0, 0), PASS);
    }
    #[test]
    fn drawer_roundtrip() {
        let mut s = [0; 13];
        assert_eq!(event(&mut s, 222, 8, 1), HOLD);
        assert_eq!(event(&mut s, 222, 60, 1), MOVE);
        assert_eq!(event(&mut s, 0, 0, 0), CANCEL);
        event(&mut s, 222, 8, 1);
        event(&mut s, 222, 205, 1);
        assert_eq!(event(&mut s, 0, 0, 0), SHOW);
        s[7] = 480;
        event(&mut s, 320, 400, 1);
        assert_eq!(event(&mut s, 0, 0, 0), TAP);
        event(&mut s, 639, 210, 1);
        event(&mut s, 500, 212, 1);
        assert_eq!(event(&mut s, 0, 0, 0), HIDE);
    }
    #[test]
    fn curves_clamped() {
        for start in 0..=480 {
            for end in [0, 480] {
                let mut last = start;
                for ms in 0..=159 {
                    let row = pinea_window_rows(start, end, ms);
                    assert!((row - end).abs() <= (last - end).abs());
                    last = row;
                }
                assert_eq!(last, end)
            }
        }
    }
}
