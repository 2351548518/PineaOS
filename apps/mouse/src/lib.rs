//! Relative pointer with a physical-coordinate touch surface and explicit USB lease.
use pinea_sdk::*;
pinea_sdk::application!(Pad, "mouse", Pad::new());

fn send(value: String) -> Action {
    Action::Request("pointer".into(), value)
}
#[derive(Default)]
struct Pad {
    active: bool,
    confirm: bool,
    pressed: bool,
    dragged: bool,
    drag_lock: bool,
    x: i32,
    y: i32,
    last: (i32, i32),
    speed: usize,
    notice: &'static str,
}
impl Pad {
    fn new() -> Self {
        Self {
            speed: 1,
            ..Self::default()
        }
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back | Event::Tap(0..=81, 0..=81) => {
                if self.confirm {
                    self.confirm = false;
                    return Action::Redraw;
                }
                Action::Home
            }
            Event::Data(k, v) if k == "pointer" => {
                self.confirm = false;
                self.active = v == "on";
                if !self.active {
                    self.drag_lock = false;
                }
                self.notice = match v.as_str() {
                    "error" => "检查设置中的 USB 鼠标和数据线",
                    "timeout" => "操作已超时，请重新连接",
                    _ => "",
                };
                Action::Redraw
            }
            Event::Hold(328..=615, 330..=412) if self.confirm => send("on".into()),
            Event::Tap(24..=303, 330..=412) if self.confirm => {
                self.confirm = false;
                Action::Redraw
            }
            _ if self.confirm => Action::None,
            Event::Tap(448..=621, 16..=78) => {
                if self.active {
                    return send("off".into());
                }
                self.confirm = true;
                Action::Redraw
            }
            Event::Tap(272..=431, 20..=75) => {
                self.speed = (self.speed + 1) % 3;
                Action::Redraw
            }
            Event::Data(k, v) if k == "drag" => {
                if v.is_empty() {
                    self.pressed = false;
                    self.last = (0, 0);
                    return Action::Redraw;
                }
                let mut a = v.split_whitespace().filter_map(|n| n.parse::<i32>().ok());
                let (Some(x), Some(y), Some(dx), Some(dy)) =
                    (a.next(), a.next(), a.next(), a.next())
                else {
                    return Action::None;
                };
                if !(23..618).contains(&x)
                    || !(92..360).contains(&y)
                    || dx.unsigned_abs() > 640
                    || dy.unsigned_abs() > 480
                {
                    return Action::None;
                }
                if !self.pressed {
                    self.dragged = false;
                    self.last = (0, 0);
                }
                self.pressed = true;
                self.x = (x + dx).clamp(30, 609);
                self.y = (y + dy).clamp(101, 350);
                if dx.abs() + dy.abs() <= 4 && !self.dragged {
                    return Action::None;
                }
                self.dragged = true;
                let gain = [6, 10, 16][self.speed];
                let position = if x >= 517 {
                    (0, -dy / 14)
                } else {
                    (dx * gain / 10, dy * gain / 10)
                };
                let (a, b) = (position.0 - self.last.0, position.1 - self.last.1);
                self.last = position;
                if (a, b) == (0, 0) {
                    return Action::None;
                }
                if !self.active {
                    return Action::Redraw;
                }
                if x >= 517 {
                    send(format!("wheel {}", b.clamp(-8, 8)))
                } else {
                    send(format!(
                        "move {} {}",
                        a.clamp(-127, 127),
                        b.clamp(-127, 127)
                    ))
                }
            }
            Event::Tap(x, y) if self.active => {
                if (382..455).contains(y) {
                    if (22..217).contains(x) {
                        return send("left".into());
                    }
                    if (226..414).contains(x) {
                        self.drag_lock = !self.drag_lock;
                        return send(if self.drag_lock { "hold" } else { "release" }.into());
                    }
                    if (424..618).contains(x) {
                        return send("right".into());
                    }
                }
                if (23..510).contains(x) && (92..360).contains(y) && !self.dragged {
                    return send("left".into());
                }
                Action::None
            }
            _ => Action::None,
        }
    }
    fn draw(&self, c: &mut Canvas) {
        c.header(
            "触控板",
            if self.confirm {
                ""
            } else if self.active {
                "断开 USB"
            } else {
                "连接 USB"
            },
        );
        if self.confirm {
            c.card(22, 105, 596, 204);
            c.center(320, 152, "将控制已连接的电脑", 26, TEXT, 530);
            c.center(320, 208, "确认数据线连接到你信任的设备。", 19, DIM, 530);
            c.center(320, 256, "退出或闲置 2 分钟后会断开。", 18, AMBER, 530);
            c.button(24, 330, 280, 82, "取消", false);
            c.button(328, 330, 288, 82, "长按允许", true);
            return;
        }
        c.button(
            272,
            20,
            156,
            54,
            ["慢速", "标准", "快速"][self.speed],
            false,
        );
        c.card(18, 91, 488, 274);
        c.rect(517, 91, 105, 274, 22, "#173D4C");
        for i in 0..15 {
            for j in 0..8 {
                c.circle(43 + i * 31, 117 + j * 31, 1, "#446879");
            }
        }
        c.rect(58, 185, 408, 80, 20, "#153746");
        c.center(
            262,
            210,
            if self.active {
                "滑动移动  ·  轻点单击"
            } else {
                "本地试滑"
            },
            21,
            if self.active { MINT } else { TEXT },
            368,
        );
        let line = if !self.notice.is_empty() {
            self.notice
        } else if self.active {
            "拖拽锁定后再次点按可松开"
        } else {
            "点右上角连接 USB 鼠标"
        };
        c.center(262, 243, line, 16, DIM, 384);
        for (y, s) in [(131, -1), (325, 1)] {
            c.line(558, y - 10 * s, 569, y, 3, MINT);
            c.line(580, y - 10 * s, 569, y, 3, MINT);
        }
        c.center(569, 228, "滚动", 18, TEXT, 98);
        if self.pressed {
            c.circle(self.x, self.y, 15, "#598F95");
            c.circle(self.x, self.y, 8, MINT);
        }
        for (i, t) in [
            "左键",
            if self.drag_lock {
                "松开拖拽"
            } else {
                "锁定拖拽"
            },
            "右键",
        ]
        .iter()
        .enumerate()
        {
            c.button(
                21 + i as i32 * 202,
                382,
                192,
                73,
                t,
                self.drag_lock && i == 1,
            )
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn no_motion_before_explicit_hold() {
        let mut p = Pad::new();
        let drag = Event::Data("drag".into(), "96 135 85 -10".into());
        assert_eq!(p.event(&drag), Action::Redraw);
        p.event(&Event::Data("drag".into(), String::new()));
        p.event(&Event::Tap(548, 50));
        assert_eq!(p.event(&Event::Tap(506, 390)), Action::None);
        assert_eq!(p.event(&Event::Hold(506, 390)), send("on".into()));
        p.event(&Event::Data("pointer".into(), "on".into()));
        assert_eq!(p.event(&drag), send("move 85 -10".into()));
        assert_eq!(p.event(&drag), Action::None);
        p.event(&Event::Data("drag".into(), String::new()));
        assert_eq!(p.event(&Event::Tap(96, 135)), Action::None);
        assert_eq!(p.event(&Event::Tap(548, 50)), send("off".into()));
    }
}
