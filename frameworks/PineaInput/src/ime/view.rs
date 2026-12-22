use super::{Canvas, Ime, Lang, Key};

pub(super) const COUNT: usize = 5;
const BG: &str = "#F0F5F7";
const CARD: &str = "#FFFFFF";
const TEXT: &str = "#132F3D";
const MUTE: &str = "#516C78";
const TEAL: &str = "#087E70";
const TINT: &str = "#D4F3EA";
const LINE: &str = "#DBE7E9";
type Rect = (i32, i32, i32, i32);

fn button(
    c: &mut Canvas,
    ime: &mut Ime,
    r: Rect,
    key: Key,
    label: &str,
    fill: &str,
    ink: &str,
    size: i32,
) {
    let (x, y, w, h) = r;
    c.rect(x, y, w, h, 14, fill);
    c.center(x + w / 2, y + h / 2, label, size, ink, w - 5);
    ime.keys.push((r, key));
}

fn advance(c: &Canvas, ch: char) -> i32 {
    if let Some(raster) = c.raster {
        let mut bytes = [0; 4];
        let s = ch.encode_utf8(&mut bytes);
        let mut glyph = Default::default();
        if raster(0, s.as_ptr(), s.len(), 48, 21, &mut glyph) == 1 && (1..=48).contains(&glyph.w) {
            return glyph.w;
        }
    }
    if ch.is_ascii() || ch == '•' {
        12
    } else {
        21
    }
}

fn field(c: &mut Canvas, ime: &mut Ime) {
    let toggle = ime.options.secret && ime.options.allow_reveal;
    let masked = ime.options.secret && !ime.revealed();
    let end = if toggle { 504 } else { 565 };
    c.rect(14, 80, 612, 59, 16, CARD);
    if toggle {
        button(
            c,
            ime,
            (573, 84, 50, 51),
            Key::ToggleVisibility,
            if masked { "显示" } else { "隐藏" },
            TINT,
            TEAL,
            17,
        )
    }
    if ime.text.is_empty() {
        c.text(30, 110, &ime.options.prompt, 20, MUTE, end - 18);
        return;
    }
    // Expand from the caret. Never rasterize a hidden password, even when
    // measuring advances; cost scales with visible characters only.
    let (left, right) = ime.sides();
    let mut before = left.chars().rev();
    let mut after = right.chars();
    let (mut l, mut r) = (Vec::new(), Vec::new());
    let (mut lw, mut rw) = (0, 0);
    let (mut more_l, mut more_r) = (true, true);
    let (mut hidden_l, mut hidden_r) = (false, false);
    let unit = if masked { advance(c, '•') } else { 0 };
    while more_l || more_r {
        let take_l = more_l && (!more_r || lw <= rw);
        let next = if take_l { before.next() } else { after.next() };
        if let Some(raw) = next {
            let ch = if masked {
                '•'
            } else if raw == '\n' {
                '↵'
            } else if raw.is_control() {
                ' '
            } else {
                raw
            };
            let w = if masked { unit } else { advance(c, ch) };
            if lw + rw + w <= end - 81 {
                if take_l {
                    l.push((ch, w));
                    lw += w
                } else {
                    r.push((ch, w));
                    rw += w
                }
                continue;
            }
            if take_l {
                hidden_l = true
            } else {
                hidden_r = true
            }
        }
        if take_l {
            more_l = false
        } else {
            more_r = false
        }
    }
    let mut stops = Vec::with_capacity(l.len() + r.len() + 1);
    let mut prefix = String::new();
    let mut suffix = String::new();
    let mut x = 75;
    for &(ch, w) in l.iter().rev() {
        stops.push(x);
        prefix.push(ch);
        x += w;
    }
    let caret = x + 3;
    stops.push(caret);
    x += 6;
    for (ch, w) in r {
        suffix.push(ch);
        x += w;
        stops.push(x);
    }
    c.text(75, 110, &prefix, 21, TEXT, end - 75);
    c.text(caret + 3, 110, &suffix, 21, TEXT, end - caret - 3);
    c.rect(caret - 1, 96, 3, 28, 1, TEAL);
    for (x, d, enabled, hidden) in [
        (42, -1, !left.is_empty(), hidden_l),
        (end + 33, 1, !right.is_empty(), hidden_r),
    ] {
        if hidden {
            c.rect(x - 21, 89, 42, 42, 13, TINT)
        }
        let color = if enabled { TEAL } else { LINE };
        c.line(x - d * 4, 102, x + d * 4, 110, 3, color);
        c.line(x + d * 4, 110, x - d * 4, 118, 3, color);
        if enabled {
            ime.keys.push(((x - 27, 80, 54, 59), Key::Cursor(d)))
        }
    }
    for (i, &x) in stops.iter().enumerate() {
        let a = if i == 0 { 69 } else { (stops[i - 1] + x) / 2 };
        let b = stops.get(i + 1).map_or(end + 6, |v| (v + x) / 2);
        ime.keys
            .push(((a, 80, b - a, 59), Key::Cursor(i as i32 - l.len() as i32)));
    }
}

fn suggestions(c: &mut Canvas, ime: &mut Ime) {
    if !ime.pending() {
        let chinese = matches!(ime.lang, Lang::Pinyin9 | Lang::Pinyin26);
        let name = match ime.lang {
            Lang::Pinyin9 => "九键拼音",
            Lang::Pinyin26 => "全键拼音",
            Lang::English if ime.uppercase => "英文大写",
            Lang::English => "英文小写",
            Lang::Symbols if ime.symbols_alt => "符号 2/2",
            Lang::Symbols => "数字 1/2",
        };
        if let Some(id) = (!ime.options.secret && ime.options.bluetooth_paste)
            .then(super::clip::token)
            .flatten()
        {
            button(
                c,
                ime,
                (8, 144, 117, 48),
                Key::PasteBluetooth(id),
                "蓝牙粘贴",
                TINT,
                TEAL,
                18,
            )
        } else {
            c.center(67, 168, name, 18, TEAL, 118);
        }
        let marks = if chinese {
            "，。？！：、"
        } else {
            "@./-_,"
        };
        for (n, ch) in marks.chars().enumerate() {
            button(
                c,
                ime,
                (131 + n as i32 * 62, 144, 56, 48),
                Key::Char(ch),
                &ch.to_string(),
                LINE,
                TEXT,
                21,
            );
        }
        if ime.options.multiline && !ime.options.secret {
            button(
                c,
                ime,
                (506, 144, 126, 48),
                Key::Enter,
                "换行",
                TINT,
                TEAL,
                18,
            )
        } else {
            button(
                c,
                ime,
                (506, 144, 126, 48),
                Key::Delete,
                "向后删除",
                LINE,
                TEXT,
                17,
            )
        }
        return;
    }
    let first = ime.page * COUNT;
    let current = ime.picks.get(first);
    let roman = current.map_or("重输", |v| v.roman);
    c.rect(8, 142, 114, 52, 12, TINT);
    let code: String = ime
        .phonetic
        .chars()
        .rev()
        .take(12)
        .collect::<Vec<_>>()
        .into_iter()
        .rev()
        .collect();
    c.center(65, 155, &code, 14, TEAL, 110);
    c.center(65, 178, roman, 16, TEXT, 108);
    ime.keys.push(((8, 142, 114, 52), Key::NextSpelling));
    if ime.picks.is_empty() {
        c.text(153, 168, "暂无匹配，退格修改或取消", 17, MUTE, 300);
        button(
            c,
            ime,
            (507, 144, 125, 48),
            Key::Cancel,
            "取消拼音",
            CARD,
            TEAL,
            18,
        );
        return;
    }
    for n in 0..COUNT {
        let Some(choice) = ime.picks.get(first + n).copied() else {
            break;
        };
        let size = match choice.word.chars().count() {
            1 => 25,
            2 => 21,
            3 => 19,
            _ => 16,
        };
        button(
            c,
            ime,
            (128 + n as i32 * 76, 144, 71, 48),
            Key::Pick(n),
            choice.word,
            if n == 0 { TINT } else { CARD },
            if n == 0 { TEAL } else { TEXT },
            size,
        );
    }
    if ime.picks.len() > COUNT {
        for (x, k, d) in [(510, Key::PageUp, -1), (573, Key::PageDown, 1)] {
            button(c, ime, (x, 144, 59, 48), k, "", LINE, TEAL, 19);
            c.line(x + 29 - d * 4, 160, x + 29 + d * 4, 168, 3, TEAL);
            c.line(x + 29 + d * 4, 168, x + 29 - d * 4, 176, 3, TEAL);
        }
    } else {
        button(
            c,
            ime,
            (509, 144, 123, 48),
            Key::Cancel,
            "取消拼音",
            LINE,
            TEAL,
            17,
        );
    }
}

fn t9(c: &mut Canvas, ime: &mut Ime) {
    let groups = ["", "ABC", "DEF", "GHI", "JKL", "MNO", "PQRS", "TUV", "WXYZ"];
    for (i, group) in groups.iter().enumerate() {
        let (x, y) = (8 + (i % 3) as i32 * 156, 199 + (i / 3) as i32 * 67);
        let digit = (b'1' + i as u8) as char;
        if i == 0 && ime.pending() {
            button(
                c,
                ime,
                (x, y, 150, 59),
                Key::NextSpelling,
                "换拼音",
                TINT,
                TEAL,
                19,
            );
            continue;
        }
        c.rect(x, y, 150, 59, 14, CARD);
        if i == 0 {
            c.center(x + 75, y + 29, "1", 23, TEXT, 96)
        } else {
            c.center(x + 33, y + 29, &digit.to_string(), 21, TEAL, 34);
            c.center(x + 95, y + 29, group, 23, TEXT, 96);
        }
        ime.keys.push(((x, y, 150, 59), Key::Char(digit)));
    }
    button(
        c,
        ime,
        (476, 199, 156, 59),
        Key::Char('，'),
        "，",
        LINE,
        TEXT,
        23,
    );
    button(
        c,
        ime,
        (476, 266, 156, 59),
        Key::Char('。'),
        "。",
        LINE,
        TEXT,
        23,
    );
    button(
        c,
        ime,
        (476, 333, 156, 59),
        Key::Backspace,
        "退格",
        LINE,
        TEXT,
        20,
    );
}

fn full(c: &mut Canvas, ime: &mut Ime) {
    let rows = match ime.lang {
        Lang::Symbols if ime.symbols_alt => ["|*;<>$%~^!", "'\"\\`{}()+", "&:?#=@/"],
        Lang::Symbols => ["1234567890", "-_/.:?!@+", "()#[]=&"],
        Lang::English if ime.uppercase => ["QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"],
        _ => ["qwertyuiop", "asdfghjkl", "zxcvbnm"],
    };
    for (i, row) in rows.iter().enumerate() {
        for (j, ch) in row.chars().enumerate() {
            let x = 8 + 31 * i as i32 + 63 * j as i32;
            button(
                c,
                ime,
                (x, 199 + 67 * i as i32, 57, 59),
                Key::Char(ch),
                &ch.to_string(),
                CARD,
                TEXT,
                23,
            );
        }
    }
    button(
        c,
        ime,
        (513, 333, 113, 59),
        Key::Backspace,
        "退格",
        LINE,
        TEXT,
        19,
    );
}

pub(super) fn draw(ime: &mut Ime, c: &mut Canvas) {
    c.rect(0, 76, 640, 394, 0, BG);
    field(c, ime);
    suggestions(c, ime);
    if ime.lang == Lang::Pinyin9 {
        t9(c, ime)
    } else {
        full(c, ime)
    }
    let (a, left) = match ime.lang {
        Lang::Pinyin9 => (Key::Switch(Lang::Pinyin26), "26键"),
        Lang::Pinyin26 => (Key::Switch(Lang::Pinyin9), "9键"),
        Lang::English if ime.options.secret => (Key::Switch(Lang::Symbols), "123"),
        Lang::Symbols if ime.options.secret => (Key::Switch(Lang::English), "ABC"),
        _ => (Key::Switch(ime.preferred), "中文"),
    };
    let (b, next) = if ime.lang == Lang::English {
        (Key::Shift, if ime.uppercase { "小写" } else { "大写" })
    } else {
        (Key::Switch(Lang::English), "ABC")
    };
    let (d, symbol) = if ime.lang == Lang::Symbols {
        (Key::Shift, if ime.symbols_alt { "数字" } else { "符号" })
    } else {
        (Key::Switch(Lang::Symbols), "123")
    };
    button(c, ime, (8, 401, 88, 63), a, left, LINE, TEXT, 18);
    button(c, ime, (103, 401, 84, 63), b, next, LINE, TEXT, 18);
    button(
        c,
        ime,
        (194, 401, 182, 63),
        Key::Char(' '),
        if ime.pending() { "选首字" } else { "空格" },
        CARD,
        TEXT,
        19,
    );
    button(c, ime, (383, 401, 72, 63), d, symbol, LINE, TEXT, 18);
    let label = if ime.pending() {
        "选词".into()
    } else {
        ime.options.submit.clone()
    };
    button(
        c,
        ime,
        (462, 401, 170, 63),
        if ime.pending() {
            Key::Enter
        } else {
            Key::Submit
        },
        &label,
        TEAL,
        CARD,
        21,
    );
}
