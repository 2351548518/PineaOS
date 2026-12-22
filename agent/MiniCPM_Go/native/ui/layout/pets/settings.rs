//! Single-screen companion settings. Keep the broker's original row indices
//! so confirmation, editing and submission use the same actions as the list.
use super::*;

const GREEN: &str = "#08796D";
const INK: &str = "#14313E";
const SUB: &str = "#506A76";

struct Settings {
    skin: usize,
    level: u64,
    stats: [u64; 4],
    rows: [usize; 7],
}

fn settings(s: &Screen) -> Option<Settings> {
    if s.refresh != "pet.settings" || s.rows.len() != 7 {
        return None;
    }
    let mut parts = s.refresh_arg.split(':');
    if parts.next()? != "v2" {
        return None;
    }
    let skin = parts.next()?.parse().ok()?;
    let level = parts.next()?.parse().ok()?;
    let mut stats = [0u64; 4];
    for value in &mut stats {
        *value = parts.next()?.parse().ok()?
    }
    if parts.next().is_some() || skin >= NAMES.len() || level == 0 || stats[3] > 10 {
        return None;
    }
    let find = |op: &str| s.rows.iter().position(|row| row.op == op);
    let rows = [
        find("pet.quiet")?,
        find("pet.overlay")?,
        find("pet.exclusive")?,
        find("pet.theme")?,
        find("pet.size")?,
        find("pet.snooze").or_else(|| find("pet.visible"))?,
        find("pet.question")?,
    ];
    if rows[..3]
        .iter()
        .any(|&i| !matches!(s.rows[i].hint.as_str(), "开" | "关"))
    {
        return None;
    }
    Some(Settings {
        skin,
        level,
        stats,
        rows,
    })
}

fn path(c: &mut Canvas, x: i32, y: i32, points: &[(i32, i32)], color: &str) {
    for pair in points.windows(2) {
        let ((a, b), (u, v)) = (pair[0], pair[1]);
        c.line(x + a, y + b, x + u, y + v, 2, color);
    }
}

fn glyph(c: &mut Canvas, x: i32, y: i32, op: &str) {
    let (fg, bg) = match op {
        "pet.quiet" | "pet.snooze" | "pet.visible" => ("#6961A7", "#EFECFC"),
        "pet.exclusive" => ("#3769A5", "#E7F0FE"),
        "pet.theme" => ("#B56A16", "#FFF1D9"),
        _ => ("#09776C", "#DEF4EE"),
    };
    c.rect(x - 19, y - 18, 37, 37, 12, bg);
    match op {
        "pet.quiet" => {
            path(
                c,
                x,
                y,
                &[
                    (-2, -8),
                    (-5, -7),
                    (-8, -4),
                    (-9, 0),
                    (-8, 4),
                    (-5, 7),
                    (-1, 8),
                    (3, 8),
                    (6, 6),
                    (8, 2),
                    (5, 2),
                    (1, 1),
                    (-2, -2),
                    (-3, -5),
                    (-2, -8),
                ],
                fg,
            );
            c.line(x + 5, y - 8, x + 5, y - 3, 2, fg);
            c.line(x + 2, y - 6, x + 8, y - 6, 2, fg);
        }
        "pet.overlay" => {
            path(c, x, y, &[(-8, 3), (-8, -8), (3, -8), (3, -6)], fg);
            c.rect(x - 6, y - 4, 15, 13, 3, fg);
            c.rect(x - 4, y - 2, 11, 9, 1, bg);
        }
        "pet.exclusive" | "pet.size" => {
            let size = op == "pet.size";
            let r = if size { 7 } else { 8 };
            for (a, b) in [(-1, -1), (-1, 1), (1, -1), (1, 1)] {
                path(
                    c,
                    x,
                    y,
                    &[(3 * a, r * b), (r * a, r * b), (r * a, 3 * b)],
                    fg,
                );
            }
            if size {
                c.rect(x - 4, y - 4, 8, 8, 1, fg);
                c.rect(x - 2, y - 2, 4, 4, 0, bg);
            } else {
                c.line(x - 3, y, x + 3, y, 2, fg)
            }
        }
        "pet.theme" => {
            c.circle(x, y, 5, fg);
            c.circle(x, y, 3, bg);
            for (a, b) in [(1, 0), (-1, 0), (0, 1), (0, -1)] {
                c.line(x + 8 * a, y + 8 * b, x + 10 * a, y + 10 * b, 2, fg);
            }
            for (a, b) in [(-1, -1), (-1, 1), (1, -1), (1, 1)] {
                c.line(x + 6 * a, y + 6 * b, x + 7 * a, y + 7 * b, 2, fg);
            }
        }
        "pet.snooze" | "pet.visible" => {
            c.circle(x, y, 10, fg);
            c.circle(x, y, 8, bg);
            path(c, x, y, &[(0, -5), (0, 0), (4, 2)], fg);
        }
        "pet.question" => {
            c.rect(x - 9, y - 9, 18, 15, 3, fg);
            c.rect(x - 7, y - 7, 14, 11, 1, bg);
            path(c, x, y, &[(-4, 5), (-4, 8), (0, 5)], fg);
            path(
                c,
                x,
                y,
                &[(-2, -4), (-1, -6), (2, -6), (2, -4), (0, -2)],
                fg,
            );
            c.rect(x - 1, y, 2, 2, 1, fg);
        }
        _ => (),
    }
}

fn landscape(c: &mut Canvas) {
    c.rect(14, 72, 612, 92, 17, "#D8F3E9");
    // Two hills, clipped to the lower-left radius of the summary card.
    for x in 0..134i32 {
        let edge = if x < 17 {
            75 + ((17 * 17 - (17 - x) * (17 - x)) as f32).sqrt().round() as i32
        } else {
            92
        };
        let far = if x < 100 {
            56 + 58 * (x - 42) * (x - 42) / 10000
        } else {
            75 + (x - 100) * 17 / 33
        };
        let near = if x < 103 {
            76 + 40 * (x - 52) * (x - 52) / 10609
        } else {
            84 + (x - 103) * 8 / 31
        };
        c.rect(14 + x, 72 + far, 1, edge - far, 0, "#B2E6D5");
        c.rect(14 + x, 72 + near, 1, edge - near, 0, "#94DACA");
    }
    for (x, y, r) in [(27, 95, 7i32), (93, 90, 4)] {
        for dy in -r..=r {
            let half = [7, 5, 3, 2, 1, 1, 0, 0][dy.unsigned_abs() as usize] * r / 7;
            c.rect(x - half, y + dy, half * 2 + 1, 1, 0, CARD);
        }
    }
}

// Leave room for the unit even on long-lived profiles.
fn compact(n: u64) -> String {
    match n {
        0..=99_999 => n.to_string(),
        100_000..=99_999_999 => format!("{}万", n / 10_000),
        100_000_000..=999_999_999_999 => format!("{}亿", n / 100_000_000),
        _ => "万亿+".into(),
    }
}

fn summary(c: &mut Canvas, p: &Settings) {
    landscape(c);
    avatar_scaled(c, 24, 78, p.skin, 80);
    c.text(110, 107, NAMES[p.skin], 21, INK, 95);
    c.text(
        110,
        133,
        &format!("Lv.{}", compact(p.level)),
        16,
        "#0A7066",
        95,
    );
    c.rect(210, 93, 1, 51, 0, "#ACD6C9");
    for (i, (unit, label)) in [
        ("次", "喂食"),
        ("项", "完成任务"),
        ("局", "游戏"),
        ("颗", "最佳成绩"),
    ]
    .into_iter()
    .enumerate()
    {
        let x = 262 + 102 * i as i32;
        let value = compact(p.stats[i]);
        let width = value
            .chars()
            .map(|ch| if ch.is_ascii() { 13 } else { 24 })
            .sum::<i32>();
        c.center(x - 9, 106, &value, 24, "#143D42", 80);
        c.text(x + width / 2 - 6, 109, unit, 15, "#143D42", 17);
        c.center(x, 134, label, 15, "#365B5D", 98);
    }
}

fn setting(c: &mut Canvas, row: &Action, x: i32, y: i32) {
    glyph(c, x + 33, y, &row.op);
    let sub = match row.op.as_str() {
        "pet.quiet" => "减少气泡和动作",
        "pet.overlay" => "在其他应用显示宠物",
        "pet.exclusive" => "触摸会传给下方应用",
        "pet.snooze" => "1 小时后自动恢复",
        "pet.visible" | "pet.question" => row.hint.as_str(),
        _ => "",
    };
    c.text(
        x + 62,
        if sub.is_empty() { y } else { y - 12 },
        &row.label,
        19,
        INK,
        165,
    );
    if !sub.is_empty() {
        let max = if row.op == "pet.question" { 29 } else { 11 };
        c.text(
            x + 62,
            y + 13,
            &mono(sub, max),
            15,
            SUB,
            max as i32 * 15 + 2,
        );
    }
    match row.op.as_str() {
        "pet.quiet" | "pet.overlay" | "pet.exclusive" => {
            let on = row.hint == "开";
            c.rect(
                x + 236,
                y - 14,
                51,
                29,
                15,
                if on { GREEN } else { "#C6D3D8" },
            );
            let knob = x + if on { 272 } else { 250 };
            c.circle(knob, y + 1, 10, if on { "#07665D" } else { "#ADC1C7" });
            c.circle(knob, y, 10, CARD);
        }
        "pet.theme" | "pet.size" => {
            let value = mono(&row.hint, 3);
            c.text(
                x + 265 - 17 * value.chars().count() as i32,
                y,
                &value,
                17,
                GREEN,
                54,
            );
            path(c, x + 278, y, &[(-2, -5), (3, 0), (-2, 5)], "#789198");
        }
        "pet.visible" | "pet.snooze" => {
            c.text(
                x + 253,
                y,
                if row.op == "pet.visible" {
                    "恢复"
                } else {
                    "隐藏"
                },
                17,
                GREEN,
                36,
            );
        }
        "pet.question" => {
            c.rect(528, 415, 84, 39, 12, "#DDF5EF");
            path(
                c,
                550,
                y,
                &[(1, -5), (-6, -5), (-6, 6), (5, 6), (5, 1)],
                TEAL,
            );
            path(
                c,
                550,
                y,
                &[(4, -7), (7, -4), (0, 3), (-3, 3), (-3, 0), (4, -7)],
                TEAL,
            );
            c.text(565, y, "编辑", 17, TEAL, 38);
        }
        _ => (),
    }
}

impl Ui {
    pub(in crate::layout) fn draw_pet_settings(&mut self, c: &mut Canvas) -> bool {
        let s = &self.nav.view;
        let Some(p) = settings(s) else { return false };
        self.keys.clear();
        self.max = 0;
        self.scroll = 0;
        c.rect(0, 0, 640, 61, 0, CARD);
        c.rect(0, 61, 640, 1, 0, "#DAE8E9");
        c.rect(0, 62, 640, 418, 0, "#EFF5F6");
        path(c, 32, 31, &[(4, -8), (-4, 0), (4, 8)], INK);
        c.text(63, 31, "宠物设置", 23, INK, 160);
        self.keys.push(((8, 5, 49, 52), Key::Back));
        c.rect(499, 8, 127, 46, 14, "#D5F3EB");
        c.rect(515, 23, 17, 14, 4, TEAL);
        c.rect(517, 25, 13, 10, 2, "#D5F3EB");
        path(c, 516, 36, &[(0, -2), (0, 2), (3, 0)], TEAL);
        c.rect(519, 28, 8, 2, 1, TEAL);
        c.rect(519, 31, 5, 2, 1, TEAL);
        c.text(540, 31, "回到对话", 18, TEAL, 78);
        self.keys.push(((499, 8, 127, 46), Key::Home));
        summary(c, &p);
        self.keys.push(((14, 72, 196, 92), Key::Back));
        for x in [14, 325] {
            c.rect(x, 174, 301, 216, 17, CARD);
            for y in [246, 318] {
                c.rect(x + 58, y, 229, 1, 0, "#E5EDEE")
            }
        }
        c.rect(14, 400, 612, 68, 17, CARD);
        for (i, index) in p.rows.into_iter().enumerate() {
            let area = if i == 6 {
                (14, 400, 612, 68)
            } else {
                (
                    14 + 311 * (i / 3) as i32,
                    174 + 72 * (i % 3) as i32,
                    301,
                    72,
                )
            };
            let (x, y, _, h) = area;
            setting(c, &s.rows[index], x, y + h / 2);
            self.keys.push((area, Key::Row(index)));
        }
        true
    }
}

pub(crate) fn demo_pet_settings(skin: usize) -> Screen {
    let mut s = crate::features::menu(
        "宠物设置",
        "",
        &[
            ("pet.quiet", "安静模式", "关"),
            ("pet.theme", "伙伴光线", "随时间"),
            ("pet.overlay", "跨应用悬浮", "关"),
            ("pet.snooze", "暂时隐藏悬浮", "一小时"),
            ("pet.size", "悬浮尺寸", "标准"),
            ("pet.exclusive", "独占应用悬浮", "关"),
            ("pet.question", "悬浮读屏问题", "仅保存问题，不读取屏幕"),
        ],
    );
    s.rows[5].confirm = "切换独占悬浮？仅在支持的应用显示，触摸会传给下方应用。".into();
    s.rows[6].input = "输入读屏问题".into();
    s.refresh = "pet.settings".into();
    s.refresh_arg = format!("v2:{skin}:3:7:16:3:9");
    s
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn settings_targets_follow_operations_after_reordering() {
        let mut u = Ui::new();
        let mut c = Canvas::new();
        let mut s = demo_pet_settings(4);
        s.rows.reverse();
        u.finish_view(s);
        u.scroll = 2;
        assert!(u.draw_pet_settings(&mut c));
        assert_eq!((u.max, u.scroll), (0, 0));
        assert_eq!(u.hit(31, 30), Some(Key::Back));
        assert_eq!(u.hit(74, 113), Some(Key::Back));
        assert_eq!(u.hit(550, 30), Some(Key::Home));
        for (x, y, op) in [
            (275, 210, "pet.quiet"),
            (275, 282, "pet.overlay"),
            (275, 354, "pet.exclusive"),
            (550, 210, "pet.theme"),
            (550, 282, "pet.size"),
            (550, 354, "pet.snooze"),
            (568, 434, "pet.question"),
        ] {
            let Some(Key::Row(i)) = u.hit(x, y) else {
                panic!("missing {op}")
            };
            assert_eq!(u.nav.view.rows[i].op, op);
            let left = if x > 315 && y < 400 { 345 } else { 40 };
            assert_eq!(u.hit(left, y), Some(Key::Row(i)));
        }
        assert!(u.hit(320, 210).is_none());
        assert!(u.hit(110, 395).is_none());
    }

    #[test]
    fn switches_and_restore_reflect_the_latest_reply() {
        let mut u = Ui::new();
        let mut c = Canvas::new();
        u.finish_view(demo_pet_settings(4));
        let pixel = |c: &Canvas, x: usize, y: usize| {
            let k = (640 * y + x) * 3;
            [c.pixels[k], c.pixels[k + 1], c.pixels[k + 2]]
        };
        assert!(u.draw_pet_settings(&mut c));
        for y in [210, 282, 354] {
            assert_eq!(pixel(&c, 264, y), [255; 3]);
            assert_eq!(pixel(&c, 286, y), [198, 211, 216]);
        }
        let rows = &mut u.nav.view.rows;
        for i in [0, 2, 5] {
            rows[i].hint = "开".into()
        }
        rows[3].op = "pet.visible".into();
        rows[3].label = "恢复悬浮".into();
        rows[3].hint = "还剩 57 分钟".into();
        assert!(u.draw_pet_settings(&mut c));
        for y in [210, 282, 354] {
            assert_eq!(pixel(&c, 264, y), [8, 121, 109]);
            assert_eq!(pixel(&c, 286, y), [255; 3]);
        }
        assert_eq!(u.hit(588, 354), Some(Key::Row(3)));
    }

    #[test]
    fn malformed_or_incomplete_settings_fall_back_to_the_list() {
        let mut s = demo_pet_settings(0);
        for arg in [
            "",
            "v1:0:1:0:0:0:0",
            "v2:6:1:0:0:0:0",
            "v2:0:0:0:0:0:0",
            "v2:0:1:0:0:0:11",
            "v2:0:1:0:0:0",
        ] {
            s.refresh_arg = arg.into();
            assert!(settings(&s).is_none());
        }
        s.refresh_arg = "v2:0:1:0:0:0:10".into();
        assert!(settings(&s).is_some());
        s.rows.pop();
        assert!(settings(&s).is_none());
    }
}
