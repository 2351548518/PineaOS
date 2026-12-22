//! One pointer per page. A Back packet discards the pending gesture before
//! dispatch, including the release on clients served by the desktop filter.
use crate::shell::pinea_edge;

pub const DRAG: i32 = 8;
pub const CLEAR: i32 = 16;
#[derive(Default)]
pub struct Pointer {
    start: Option<(i32, i32, u64)>,
    delta: (i32, i32),
    travel: i64,
}
impl Pointer {
    pub fn update(
        &mut self,
        point: (i32, i32),
        state: i32,
        edge: i32,
        drag: bool,
        us: u64,
        out: &mut [i32; 4],
    ) -> i32 {
        if state < 0 {
            return 4 | if self.start.take().is_some() && drag {
                CLEAR
            } else {
                0
            };
        }
        if state == 1 && self.start.is_none() {
            self.start = Some((point.0, point.1, us));
            self.travel = 0;
        }
        let Some((x, y, t)) = self.start else {
            return 0;
        };
        let rim = edge != 0 && (x < 22 || x >= 618 || y < 24 || y >= 456);
        if state == 1 {
            let (dx, dy) = (point.0.saturating_sub(x), point.1.saturating_sub(y));
            self.delta = (dx, dy);
            self.travel = self.travel.max((dx as i64).abs() + (dy as i64).abs());
            *out = [x, y, dx, dy];
            return if drag && !rim { DRAG } else { 0 };
        }
        self.start = None;
        let (dx, dy) = self.delta;
        *out = [x, y, dx, dy];
        let act = if edge == 0 {
            0
        } else {
            pinea_edge(x, y, dx, dy)
        };
        let release = if drag && !rim { CLEAR } else { 0 };
        let op = match act {
            1 => 4,
            2 => 5,
            3 if edge == 2 => 6,
            _ if rim && self.travel >= 16 => 0,
            _ if self.travel > 32 => 3,
            _ if us.saturating_sub(t) > 650_000 => 2,
            _ => 1,
        };
        release | op
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn release_once() {
        for (x, y, u, v, edge, want) in [
            (4, 201, 137, 220, 2, 4),
            (637, 211, 501, 213, 2, 4),
            (300, 464, 304, 350, 1, 5),
            (300, 4, 300, 130, 2, 6),
            (300, 4, 300, 130, 1, 0),
            (4, 211, 49, 218, 2, 0),
            (20, 100, 100, 111, 0, 3),
            (230, 302, 230, 299, 0, 1),
        ] {
            let mut p = Pointer::default();
            let mut out = [0; 4];
            for pt in [(x, y), (u, v)] {
                assert_eq!(p.update(pt, 1, edge, false, 0, &mut out), 0);
            }
            assert_eq!(p.update((0, 0), 0, edge, false, 100, &mut out), want);
            assert_eq!(out, [x, y, u - x, v - y]);
            assert_eq!(p.update((0, 0), 0, edge, false, 101, &mut out), 0);
        }
    }
    #[test]
    fn hold_and_cancel() {
        let mut p = Pointer::default();
        let mut out = [0; 4];
        p.update((200, 320), 1, 0, false, 10, &mut out);
        assert_eq!(p.update((0, 0), 0, 0, false, 650011, &mut out), 2);
        assert_eq!(p.update((150, 150), 1, 0, true, 0, &mut out), DRAG);
        assert_eq!(p.update((0, 0), -1, 0, true, 10, &mut out), CLEAR | 4);
        assert_eq!(p.update((0, 0), 0, 0, true, 15, &mut out), 0);
    }
}
