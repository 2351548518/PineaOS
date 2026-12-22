//! Companion picker, pose pad and daily care share one navigation entry.
//! Only profile changes need the broker. Display-only poses stay on this page.
use super::*;
use crate::features::{Action, Screen};
use std::{
    fs::File,
    io::{Read, Seek, SeekFrom},
    sync::OnceLock,
};
mod settings;
pub(crate) use settings::demo_pet_settings;
mod choices;
const NAMES: [&str; 6] = ["榛果", "白露", "薄荷", "团子", "月薪喵", "奶娃"];

const POSES: [&str; 25] = [
    "idle", "tilt", "angry", "blink", "wink", "wave", "highfive", "hug", "heart", "shy", "stretch",
    "nod", "surprise", "dance", "busy", "talk", "nap", "wake", "done", "joy", "sleep", "eat",
    "error", "review", "play",
];
const FRAME: usize = 160 * 160 * 3;
const SKINS: usize = 6;
const HALF: usize = SKINS * POSES.len();

// The existing PCA1 atlas contains independently compressed 160x160 RGB frames.
// Decode only the frame the user requests. Keep no open file or camera handle.
fn sprite(skin: usize, night: bool, pose: &str) -> Option<Vec<u8>> {
    if skin >= SKINS {
        return None;
    }
    let pose = POSES.iter().position(|p| *p == pose)?;
    let slot = usize::from(night) * HALF + skin * POSES.len() + pose;
    let mut f = File::open(std::path::Path::new(crate::APP).join("companion54.rgbz")).ok()?;
    let mut magic = [0u8; 4];
    f.read_exact(&mut magic).ok()?;
    if &magic != b"PCA1" {
        return None;
    }
    f.seek(SeekFrom::Start(4 + 8 * slot as u64)).ok()?;
    let mut row = [0u8; 8];
    f.read_exact(&mut row).ok()?;
    let offset = u32::from_le_bytes(row[..4].try_into().ok()?) as u64;
    let size = u32::from_le_bytes(row[4..].try_into().ok()?) as usize;
    if !(1..=77000).contains(&size) {
        return None;
    }
    f.seek(SeekFrom::Start(4 + 16 * HALF as u64 + offset))
        .ok()?;
    let mut src = vec![0; size];
    f.read_exact(&mut src).ok()?;
    type Inflate = unsafe extern "C" fn(*mut u8, *mut usize, *const u8, usize) -> i32;
    static INFLATE: OnceLock<Option<Inflate>> = OnceLock::new();
    // libz on the target uses 64-bit unsigned long, as does Rust usize here.
    let decode = INFLATE
        .get_or_init(|| unsafe { crate::Dyn::open(c"libz.so.1")?.get(c"uncompress") })
        .as_ref()?;
    let mut out = vec![0; FRAME];
    let mut size = out.len();
    // Both buffer bounds are explicit and the output must fill exactly one frame.
    let code = unsafe { decode(out.as_mut_ptr(), &mut size, src.as_ptr(), src.len()) };
    (code == 0 && size == FRAME).then_some(out)
}

// Resolve the background coverage from the day/night variants of the same
// sprite. Preserves the outline of pale faces and white fur over the forest.
const DAY: [u8; 3] = [238, 250, 248];
const NIGHT: [u8; 3] = [23, 62, 76];
fn matte(light: &[u8], dark: &[u8]) -> u32 {
    let diff = light[0].saturating_sub(dark[0]) as u32
        + light[1].saturating_sub(dark[1]) as u32
        + light[2].saturating_sub(dark[2]) as u32;
    (diff * 255 / 575).min(255)
}
fn thumbnail(skin: usize, pose: &str, size: usize) -> Option<Vec<u8>> {
    let step = match size {
        40 => 4,
        53 => 3,
        80 => 2,
        _ => return None,
    };
    let count = (step * step) as u32;
    let day = sprite(skin, false, pose)?;
    let night = sprite(skin, true, pose)?;
    let mut thumb = Vec::with_capacity(size * size * 4);
    for y in 0..size {
        for x in 0..size {
            let mut sum = [0u32; 4];
            for j in 0..step {
                for i in 0..step {
                    let k = ((step * y + j) * 160 + step * x + i) * 3;
                    let bg = matte(&day[k..], &night[k..]);
                    sum[3] += bg;
                    for a in 0..3 {
                        sum[a] += (day[k + a] as u32 * 255).saturating_sub(DAY[a] as u32 * bg);
                    }
                }
            }
            for a in &sum[..3] {
                thumb.push(((a + count * 255 / 2) / (count * 255)).min(255) as u8)
            }
            thumb.push(((sum[3] + count / 2) / count) as u8);
        }
    }
    Some(thumb)
}
fn avatar(c: &mut Canvas, x: i32, y: i32, skin: usize) {
    avatar_scaled(c, x, y, skin, 53)
}
fn avatar_scaled(c: &mut Canvas, x: i32, y: i32, skin: usize, size: usize) {
    paint_avatar(c, x, y, skin, size, false)
}
fn paint_avatar(c: &mut Canvas, x: i32, y: i32, skin: usize, size: usize, busy: bool) {
    // The picker needs all six. The chat badge and the larger settings
    // portrait each keep only one current species per pose. Total <104 KiB.
    static THUMBS: [OnceLock<Option<Vec<u8>>>; SKINS] = [const { OnceLock::new() }; SKINS];
    type Entry = Option<(usize, Vec<u8>)>;
    thread_local! {static CURRENT:std::cell::RefCell<[Entry;3]>=const{std::cell::RefCell::new([None,None,None])};}
    if skin >= SKINS
        || !matches!(size, 40 | 53 | 80)
        || x < 0
        || y < 0
        || x as usize + size > 640
        || y as usize + size > 480
    {
        return;
    }
    let mut blit = |pixels: Option<&Vec<u8>>| {
        let Some(t) = pixels else {
            mark(c, x + size as i32 / 2, y + size as i32 / 2);
            return;
        };
        for (i, p) in t.chunks_exact(4).enumerate() {
            if p[3] == 255 {
                continue;
            }
            let k = ((y as usize + i / size) * 640 + x as usize + i % size) * 3;
            for a in 0..3 {
                let bg = c.pixels[k + a] as u16 * p[3] as u16 / 255;
                c.pixels[k + a] = (p[a] as u16 + bg).min(255) as u8
            }
        }
    };
    if size == 53 {
        blit(
            THUMBS[skin]
                .get_or_init(|| thumbnail(skin, "idle", size))
                .as_ref(),
        );
        return;
    }
    CURRENT.with_borrow_mut(|cache| {
        let entry = &mut cache[if size == 80 { 2 } else { busy as usize }];
        if entry.as_ref().is_none_or(|(i, _)| *i != skin) {
            *entry = thumbnail(skin, if busy { "busy" } else { "idle" }, size)
                .map(|pixels| (skin, pixels));
        }
        blit(entry.as_ref().map(|(_, buf)| buf))
    })
}
fn tree(c: &mut Canvas, x: i32, y: i32, h: i32, night: bool) {
    let (green, shade) = if night {
        ("#305267", "#253C54")
    } else {
        ("#408B83", "#2C7067")
    };
    c.rect(x - 2, y, 4, h, 1, shade);
    for row in 0..3 {
        let t = y + row * h / 5;
        for i in 0..h / 6 {
            let width = i * (row + 4) / 3 + 1;
            c.rect(x - width, t + 3 * i, width + 1, 3, 0, green);
            c.rect(x, t + 3 * i, width, 3, 0, shade);
        }
    }
}
fn forest(c: &mut Canvas, night: bool) {
    let (sky, far, hill, meadow) = if night {
        ("#304475", "#486592", "#385974", "#377E79")
    } else {
        ("#B9E7F6", "#96CDD3", "#76B9AB", "#AED98C")
    };
    c.rect(14, 161, 221, 204, 18, sky);
    c.circle(43, 188, 13, "#FFE9A2");
    if night {
        c.circle(38, 182, 11, sky);
        for i in 1..36 {
            c.rect(18 + (i * 83) % 211, 171 + (i * 23) % 65, 2, 2, 1, "#CCDAEC")
        }
    } else {
        for (x, y) in [(172, 185), (67, 205)] {
            c.rect(x, y, 41, 6, 3, CARD);
            c.rect(x + 9, y - 5, 24, 9, 4, CARD);
        }
    }
    c.rect(14, 250, 221, 96, 0, far);
    for (x, y) in [(14, 226), (49, 236), (159, 220), (196, 231)] {
        let w = if x == 196 { 39 } else { 58 };
        c.rect(x, y, w, 65, 23, far)
    }
    c.rect(14, 266, 221, 84, 0, hill);
    c.rect(14, 250, 83, 61, 30, hill);
    c.rect(148, 242, 87, 67, 32, hill);
    for (x, y, h) in [(34, 234, 58), (63, 252, 42), (179, 248, 48), (213, 221, 66)] {
        tree(c, x, y, h, night)
    }
    c.rect(14, 311, 221, 54, 18, meadow);
    c.rect(14, 291, 221, 50, 0, meadow);
    for (x, y) in [(23, 315), (47, 305), (191, 311), (224, 303)] {
        c.rect(x - 1, y, 2, 9, 0, hill);
        c.circle(x, y, 3, "#FFF5AD");
        c.circle(x, y, 1, "#D9993C")
    }
}
fn companion(c: &mut Canvas, pixels: &[u8], night: bool) {
    if pixels.len() != FRAME {
        return;
    }
    let key = if night { NIGHT } else { DAY };
    for (i, p) in pixels.chunks_exact(3).enumerate() {
        if p == key {
            continue;
        }
        let k = ((162 + i / 160) * 640 + 44 + i % 160) * 3;
        c.pixels[k..k + 3].copy_from_slice(p);
    }
}

#[derive(Clone, Copy)]
struct Profile {
    skin: usize,
    night: bool,
    food: u8,
    energy: u8,
    xp: u8,
}
fn profile(s: &Screen) -> Option<Profile> {
    if s.refresh != "pet.home" {
        return None;
    }
    let mut parts = s.refresh_arg.split(':');
    if parts.next()? != "v1" {
        return None;
    }
    let skin = parts.next()?.parse().ok()?;
    let night = match parts.next()? {
        "0" => false,
        "1" => true,
        _ => return None,
    };
    let food = parts.next()?.parse().ok()?;
    let energy = parts.next()?.parse().ok()?;
    let xp = parts.next()?.parse().ok()?;
    if parts.next().is_some() || skin >= SKINS || food > 100 || energy > 100 || xp > 49 {
        return None;
    }
    Some(Profile {
        skin,
        night,
        food,
        energy,
        xp,
    })
}
fn meter(c: &mut Canvas, x: i32, label: &str, val: u8, cap: u8, ink: &str) {
    let amount = if cap == 50 {
        format!("{val}/50")
    } else {
        val.to_string()
    };
    c.text(x, 391, label, 16, MUTE, 42);
    c.rect(x + 43, 387, 92, 8, 4, "#DCE8E9");
    if val > 0 {
        c.rect(
            x + 43,
            387,
            (92 * val as i32 / cap as i32).max(3),
            8,
            4,
            ink,
        )
    }
    c.center(x + 164, 391, &amount, 16, TEXT, 57)
}
impl Ui {
    pub(super) fn pet_badge(&mut self, c: &mut Canvas) {
        c.rect(254, 11, 138, 50, 15, "#B7E6DA");
        c.rect(255, 12, 136, 48, 14, "#E5F8F2");
        if let Some(i) = self.data.skin.filter(|&i| i < SKINS) {
            paint_avatar(c, 260, 16, i, 40, self.active());
            c.center(335, 36, NAMES[i], 19, TEAL, 67);
        } else {
            c.center(316, 36, "宠物", 19, TEAL, 88)
        }
        next(c, 377, 36);
        self.keys.push(((254, 11, 138, 50), Key::Open("pet.home")));
    }
    pub(crate) fn apply_pet_profile(&mut self, s: &Screen) {
        if let Some(p) = profile(s) {
            self.data.skin = Some(p.skin)
        }
    }
    pub(crate) fn show_pet_pose(&mut self, pose: &str) -> bool {
        let s = &mut self.nav.view;
        let Some(state) = profile(s) else {
            return false;
        };
        if !s.rows.iter().any(|a| a.op == "pet.show" && a.arg == pose) {
            return false;
        }
        let Some(image) = sprite(state.skin, state.night, pose) else {
            return false;
        };
        s.image = image;
        for a in s.rows.iter_mut().filter(|a| a.op == "pet.show") {
            a.hint = if a.arg == pose {
                "当前表情".into()
            } else {
                String::new()
            };
        }
        true
    }

    pub(super) fn draw_pet(&mut self, c: &mut Canvas) -> bool {
        let s = &self.nav.view;
        let Some(p) = profile(s) else { return false };
        // Fallback to the standard view when a different service version
        // returns a partial list. No indexes from untrusted metadata are used.
        let index = |op: &str| s.rows.iter().position(|a| a.op == op);
        let (
            Some(touch),
            Some(lab),
            Some(settings),
            Some(feed),
            Some(rest),
            Some(focus),
            Some(game),
        ) = (
            index("pet.touch"),
            index("pet.lab"),
            index("pet.settings"),
            index("pet.feed"),
            index("pet.rest"),
            index("pet.focus"),
            index("pet.catch_hint").or_else(|| index("pet.catch")),
        )
        else {
            return false;
        };
        let mut skins = [0usize; SKINS];
        for (slot, target) in skins.iter_mut().enumerate() {
            let Some(i) = s
                .rows
                .iter()
                .position(|a| a.op == "pet.skin" && a.arg.parse() == Ok(slot))
            else {
                return false;
            };
            *target = i;
        }
        let poses = s
            .rows
            .iter()
            .enumerate()
            .filter(|(_, a)| a.op == "pet.show")
            .collect::<Vec<_>>();
        if poses.len() != 16 {
            return false;
        }
        self.keys.clear();
        self.max = 0;
        self.scroll = 0;
        c.rect(0, 0, 640, 73, 0, BG);
        arrow(c, 34, 32);
        self.keys.push(((7, 7, 54, 51), Key::Back));
        c.text(64, 31, "宠物", 24, TEXT, 62);
        let level = s.title.split_once(" · ").map(|(_, lv)| lv).unwrap_or("");
        c.rect(128, 15, 78, 33, 16, TINT);
        c.center(167, 31, level, 17, TEAL, 69);
        button(
            c,
            &mut self.keys,
            (322, 9, 101, 46),
            Key::Row(lab),
            "探索乐园",
            CARD,
            TEXT,
            18,
        );
        button(
            c,
            &mut self.keys,
            (430, 9, 125, 46),
            Key::Row(settings),
            "",
            TINT,
            TEAL,
            18,
        );
        for (a, b) in [(0, 8), (6, 6), (8, 0), (6, -6)] {
            c.line(451 - a, 32 - b, 451 + a, 32 + b, 3, TEAL)
        }
        c.circle(451, 32, 7, TEAL);
        c.circle(451, 32, 5, TINT);
        c.circle(451, 32, 3, TEAL);
        c.center(505, 32, "宠物设置", 18, TEAL, 85);
        button(
            c,
            &mut self.keys,
            (562, 9, 64, 46),
            Key::Home,
            "对话",
            CARD,
            TEXT,
            18,
        );
        for (skin, &idx) in skins.iter().enumerate() {
            let x = 14 + skin as i32 * 103;
            let on = p.skin == skin;
            c.rect(x, 64, 96, 89, 16, if on { MINT } else { CARD });
            avatar(c, x + 21, 68, skin);
            c.center(
                x + 48,
                136,
                &s.rows[idx].label,
                18,
                if on { CARD } else { TEXT },
                90,
            );
            if on {
                c.circle(x + 80, 79, 9, TINT);
                c.line(x + 76, 79, x + 79, 82, 2, TEAL);
                c.line(x + 79, 82, x + 85, 76, 2, TEAL)
            } else {
                self.keys.push(((x, 64, 96, 89), Key::Row(idx)))
            }
        }
        forest(c, p.night);
        companion(c, &s.image, p.night);
        let caption = if let Some((hint, _)) = &self.nav.pet_hint {
            hint.as_str()
        } else if s.image.len() != FRAME {
            "图集暂不可用"
        } else if let Some((_, a)) = poses.iter().find(|(_, a)| a.hint == "当前表情") {
            &a.label
        } else {
            s.body
                .lines()
                .nth(1)
                .and_then(|line| line.split_once(" · "))
                .map_or("摸摸我的头", |(_, text)| text)
        };
        c.rect(23, 326, 203, 32, 16, CARD);
        c.center(124, 342, &mono(caption, 11), 17, TEXT, 190);
        self.keys.push(((14, 161, 221, 204), Key::Row(touch)));
        for (i, (index, a)) in poses.into_iter().enumerate() {
            let x = 244 + (i % 4) as i32 * 97;
            let y = 161 + (i / 4) as i32 * 52;
            let on = a.hint == "当前表情";
            button(
                c,
                &mut self.keys,
                (x, y, 91, 47),
                Key::Row(index),
                &a.label,
                if on { MINT } else { CARD },
                if on { CARD } else { TEXT },
                18,
            )
        }
        meter(c, 18, "饱腹", p.food, 100, "#E39834");
        meter(c, 225, "活力", p.energy, 100, "#269F8B");
        meter(c, 432, "亲密", p.xp, 50, "#DE688A");
        for (i, index) in [feed, rest, game, focus].into_iter().enumerate() {
            let a = &s.rows[index];
            let (fill, ink) = if a.op == "pet.catch_hint" {
                ("#DCE4E8", "#536571")
            } else if i == 0 {
                (MINT, CARD)
            } else {
                (CARD, TEAL)
            };
            button(
                c,
                &mut self.keys,
                (14 + 155 * i as i32, 415, 147, 48),
                Key::Row(index),
                &a.label,
                fill,
                ink,
                18,
            );
        }
        true
    }
}

// Synthetic scenes for the offline renderer. Never touch a real pet profile.
pub(crate) fn demo_pet(a: &Action) -> Option<Screen> {
    let skin = match a.op.as_str() {
        "pet.home" => a
            .arg
            .parse::<usize>()
            .ok()
            .filter(|&i| i < SKINS)
            .unwrap_or(5),
        "pet.skin" => a.arg.parse::<usize>().ok().filter(|i| *i < SKINS)?,
        _ => return None,
    };
    let names = NAMES;
    let mut s = crate::features::menu(
        &format!("{} · Lv.3", names[skin]),
        "饱腹 73 · 活力 85\n亲密 3/50 · 摸摸我的头",
        &[
            ("pet.touch", "摸摸头", ""),
            (
                "pet.feed",
                match skin {
                    5 => "喂面包",
                    4 => "喂小鱼",
                    _ => "喂松子",
                },
                "",
            ),
            ("pet.rest", "休息", ""),
            ("pet.catch", "接松果", ""),
            ("pet.focus", "专注陪伴", ""),
            ("pet.settings", "宠物设置", ""),
            ("pet.lab", "探索乐园", ""),
        ],
    );
    for (i, label) in names.into_iter().enumerate() {
        s.rows.push(Action {
            label: label.into(),
            arg: i.to_string(),
            ..Action::new("pet.skin")
        });
    }
    for (pose, label) in [
        ("tilt", "歪头"),
        ("angry", "气鼓鼓"),
        ("wink", "眨单眼"),
        ("wave", "挥手"),
        ("heart", "比心"),
        ("dance", "跳舞"),
        ("stretch", "伸懒腰"),
        ("surprise", "惊喜"),
        ("shy", "害羞"),
        ("highfive", "击掌"),
        ("nod", "点头"),
        ("hug", "抱抱"),
        ("joy", "欢呼"),
        ("play", "玩耍"),
        ("nap", "打个盹"),
        ("eat", "开饭"),
    ] {
        let label = match (skin, pose) {
            (5, "heart") => "送花",
            (5, "wink") => "飞吻",
            (5, "joy") => "比耶",
            (5, "nap") => "侧躺",
            (5, "play") => "抱球",
            (5, "eat") => "吃面包",
            (4, "stretch") => "举爪",
            (4, "joy") => "吐舌",
            (4, "play") => "扑鱼",
            (4, "nap") => "趴平",
            (4, "eat") => "吃鱼",
            _ => label,
        };
        s.rows.push(Action {
            label: label.into(),
            arg: pose.into(),
            ..Action::new("pet.show")
        });
    }
    s.refresh = "pet.home".into();
    s.refresh_arg = format!("v1:{skin}:0:73:85:3");
    s.image = sprite(skin, false, "idle").unwrap_or_default();
    Some(s)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn catch_tile_stays_a_game_even_when_tired() {
        use crate::ui::Effect;
        use std::time::Instant;
        let mut u = Ui::new();
        let mut c = Canvas::new();
        assert!(crate::font::init().is_some());
        c.raster = Some(crate::font::raster);
        let save = |name: &str, c: &Canvas| {
            if let Some(dir) = std::env::var_os("GO69_PREVIEW") {
                std::fs::write(std::path::PathBuf::from(dir).join(name), &c.pixels).unwrap();
            }
        };
        let page = || {
            demo_pet(&Action {
                arg: "3".into(),
                ..Action::new("pet.skin")
            })
            .unwrap()
        };
        for (op, delay) in [
            ("pet.catch_hint", ""),
            ("pet.catch_hint", "23"),
            ("pet.rest", ""),
            ("pet.feed", ""),
            ("pet.home", ""),
        ] {
            let mut s = page();
            s.refresh_arg = "v1:3:1:94:7:33".into();
            s.image = sprite(3, true, "idle").unwrap_or_default();
            let tile = s.rows.iter_mut().find(|a| a.op == "pet.catch").unwrap();
            if op != "pet.catch_hint" {
                tile.label = "接松果 · 需要休息".into()
            }
            tile.op = op.into();
            tile.arg = delay.into();
            tile.hint = "有点累，歇会儿再玩吧".into();
            u.finish_view(s);
            u.draw(&mut c);
            let Some(Key::Row(idx)) = u.hit(398, 436) else {
                panic!("missing game")
            };
            assert_eq!(u.nav.view.rows[idx].label, "接松果");
            assert_eq!(u.nav.view.rows[idx].op, "pet.catch_hint");
            assert_eq!(u.nav.pet_wake.is_some(), !delay.is_empty());
            let Some(Key::Row(rest)) = u.hit(240, 436) else {
                panic!("missing rest")
            };
            assert_eq!(u.nav.view.rows[rest].op, "pet.rest");
            assert_ne!(idx, rest);
            let offset = 3 * (436 * 640 + 336);
            assert_eq!(c.pixels[offset..offset + 3], [220, 228, 232]);
            assert!(matches!(u.choose(idx), Effect::Draw));
            assert!(!u.nav.pet_hint.as_ref().unwrap().0.is_empty());
            u.draw(&mut c);
            if op == "pet.catch_hint" && delay.is_empty() {
                save("low.rgb", &c)
            }
            u.nav.pet_hint.as_mut().unwrap().1 = Instant::now();
            assert!(u.clear_notice() && u.nav.pet_hint.is_none());
        }
        u.finish_view(page());
        u.draw(&mut c);
        assert!(u.nav.pet_wake.is_none());
        let Some(Key::Row(idx)) = u.hit(398, 436) else {
            panic!("missing game")
        };
        assert_eq!(u.nav.view.rows[idx].label, "接松果");
        assert!(matches!(u.choose(idx),Effect::Play(k) if k=="catch"));
        let offset = 3 * (436 * 640 + 336);
        assert_eq!(c.pixels[offset..offset + 3], [255, 255, 255]);
        save("ready.rgb", &c);
    }

    #[test]
    fn every_skin_and_pose_share_one_back_step() {
        let mut u = Ui::new();
        let mut c = Canvas::new();
        u.open("tools");
        for skin in 0..SKINS {
            let a = Action {
                arg: skin.to_string(),
                ..Action::new("pet.skin")
            };
            u.finish_view(demo_pet(&a).unwrap());
            u.draw(&mut c);
            assert_eq!(u.max, 0);
            assert_eq!(u.scroll, 0);
            for i in 0..SKINS {
                let k = u.hit(60 + 103 * i as i32, 106);
                if i == skin {
                    assert!(k.is_none());
                    continue;
                }
                let Some(Key::Row(idx)) = k else {
                    panic!("missing avatar")
                };
                assert_eq!(u.nav.view.rows[idx].arg, i.to_string());
            }
            for i in 0..16 {
                let x = 289 + 97 * (i % 4);
                let y = 184 + 52 * (i / 4);
                let Some(Key::Row(idx)) = u.hit(x, y) else {
                    panic!("missing pose")
                };
                let a = u.nav.view.rows[idx].clone();
                assert_eq!(a.op, "pet.show");
                if !u.nav.view.image.is_empty() {
                    assert!(matches!(u.choose(idx), crate::ui::Effect::Draw));
                    assert_eq!(u.nav.view.rows[idx].hint, "当前表情");
                    assert_eq!(
                        u.nav
                            .view
                            .rows
                            .iter()
                            .filter(|a| a.hint == "当前表情")
                            .count(),
                        1
                    );
                    u.draw(&mut c);
                }
            }
            for (x, y, op) in [
                (126, 241, "pet.touch"),
                (95, 435, "pet.feed"),
                (248, 435, "pet.rest"),
                (403, 435, "pet.catch"),
                (553, 435, "pet.focus"),
                (351, 33, "pet.lab"),
                (484, 33, "pet.settings"),
            ] {
                let Some(Key::Row(idx)) = u.hit(x, y) else {
                    panic!("missing {op}")
                };
                assert_eq!(u.nav.view.rows[idx].op, op)
            }
            assert_eq!(u.hit(565, 31), Some(Key::Home));
        }
        u.pop_view();
        assert!(u.nav.view.tabs);
    }
    #[test]
    fn malformed_profile_does_not_intercept_other_views() {
        let mut u = Ui::new();
        let mut c = Canvas::new();
        u.finish_view(demo_pet(&Action::new("pet.home")).unwrap());
        let m = u.nav.view.refresh_arg.clone();
        for v in ["v1:8:0:1:2:3", "v1:0:0:101:1:2", "v0:0:0:1:2:3", "", ":"] {
            u.nav.view.refresh_arg = v.into();
            assert!(!u.draw_pet(&mut c));
        }
        u.nav.view.refresh_arg = m;
        u.nav.view.rows.pop();
        assert!(!u.draw_pet(&mut c));
    }
}
