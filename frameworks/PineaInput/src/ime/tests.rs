use super::*;

fn type_in(ime: &mut Ime, s: &str) {
    for ch in s.chars() {
        assert_eq!(ime.key(Key::Char(ch)), Event::Changed)
    }
}

#[test]
fn t9_phrases_and_common_single_characters() {
    for (code, word) in [
        ("96", "我"),
        ("64", "你"),
        ("426", "好"),
        ("64426", "你好"),
        ("96636", "我们"),
        ("94664486", "中国"),
        ("94664936", "中文"),
        ("325249426454", "打开相机"),
        ("746854", "手机"),
    ] {
        let mut ime = Ime::default();
        type_in(&mut ime, code);
        assert!(ime.pending());
        assert_eq!(ime.key(Key::Submit), Event::Pending);
        assert_eq!(ime.key(Key::Enter), Event::Changed);
        assert_eq!(ime.text, word, "{code}");
        assert!(!ime.pending());
        assert_eq!(ime.key(Key::Enter), Event::Submit);
    }
}

#[test]
fn full_pinyin_candidates_and_spelling() {
    let mut ime = Ime::default();
    type_in(&mut ime, "64");
    ime.key(Key::NextSpelling);
    ime.key(Key::NextSpelling);
    assert_eq!(ime.picks[0].roman, "mi");
    ime.key(Key::Cancel);
    ime.key(Key::Switch(Lang::Pinyin26));
    type_in(&mut ime, "nihao ");
    type_in(&mut ime, "shijie ");
    assert_eq!(ime.text, "你好世界");
    type_in(&mut ime, "shi");
    assert_eq!(ime.key(Key::PageDown), Event::Changed);
    assert!(ime.page > 0);
    ime.key(Key::PageUp);
    ime.key(Key::Char(' '));
    assert_eq!(ime.text, "你好世界是");
    ime.clear();
    assert_eq!(ime.lang, Lang::Pinyin26);
}

#[test]
fn physical_keys_and_unicode_caret() {
    let mut ime = Ime::default();
    ime.set_text("A猫\n🌱B".into());
    ime.move_by(-2);
    assert_eq!(ime.sides(), ("A猫\n", "🌱B"));
    ime.key(Key::Backspace);
    ime.key(Key::Delete);
    type_in(&mut ime, "wo ");
    assert_eq!(ime.sides(), ("A猫我", "B"));
    let mut saved = std::mem::take(&mut ime);
    saved.move_by(i32::MIN);
    saved.key(Key::Backspace);
    saved.move_by(i32::MAX);
    saved.key(Key::Char('！'));
    assert_eq!(saved.text, "A猫我B！");
    saved.move_by(-2);
    saved.text = "另一条".into();
    saved.key(Key::Char('。'));
    assert_eq!(saved.text, "另一条。");
}

#[test]
fn limits_preserve_composition_and_multiline() {
    let mut c = Canvas::new();
    let mut ime = Ime::default();
    let mut opts = Options {
        multiline: true,
        max_bytes: 5,
        ..Default::default()
    };
    ime.draw(&mut c, &opts);
    type_in(&mut ime, "nihao");
    assert_eq!(ime.key(Key::Enter), Event::Limit);
    assert!(ime.pending() && ime.text.is_empty());
    opts.max_bytes = 7;
    ime.draw(&mut c, &opts);
    ime.key(Key::Enter);
    ime.key(Key::Enter);
    assert_eq!(ime.text, "你好\n");
    assert_eq!(ime.key(Key::Char('!')), Event::Limit);
    assert_eq!(ime.key(Key::Submit), Event::Submit);
    ime.clear();
    opts.max_bytes = 128;
    opts.max_chars = 2;
    ime.draw(&mut c, &opts);
    type_in(&mut ime, "64426");
    assert_eq!(ime.key(Key::Pick(usize::MAX)), Event::Ignored);
    assert_eq!(ime.key(Key::Pick(0)), Event::Changed);
    assert_eq!(ime.text, "你好");
    assert!(!ime.pending());
    assert_eq!(ime.key(Key::Char('!')), Event::Limit);
}

#[test]
fn protected_fields_preserve_literal_input() {
    let mut c = Canvas::new();
    let mut ime = Ime::default();
    let mut opts = Options {
        secret: true,
        ..Default::default()
    };
    ime.draw(&mut c, &opts);
    assert_eq!(ime.lang, Lang::English);
    assert_eq!(ime.key(Key::Switch(Lang::Pinyin9)), Event::Ignored);
    assert_eq!(ime.key(Key::ToggleVisibility), Event::Ignored);
    type_in(&mut ime, " Ab 42 ");
    assert_eq!(ime.text, " Ab 42 ");
    assert!(!ime.pending());
    opts.allow_reveal = true;
    ime.draw(&mut c, &opts);
    ime.tap(596, 111);
    assert!(ime.revealed());
    ime.clear();
    assert!(!ime.revealed());
}

#[test]
fn native_touch_and_frame_boundaries() {
    let mut c = Canvas::new();
    let mut ime = Ime::default();
    c.pixels.fill(0xEA);
    let opts = Options::default();
    for (x, y) in [(398, 361), (398, 294), (282, 431)] {
        ime.draw(&mut c, &opts);
        assert!(ime.same_key(x, y, x + 1, y + 1));
        assert_eq!(ime.tap(x, y), Event::Changed);
    }
    assert_eq!(ime.text, "我");
    assert!(c.pixels[..76 * 640 * 3].iter().all(|&v| v == 0xea));
    assert!(c.pixels[470 * 640 * 3..].iter().all(|&v| v == 0xea));
    ime.draw(&mut c, &opts);
    assert_eq!(ime.tap(50, 431), Event::Changed);
    assert_eq!(ime.lang, Lang::Pinyin26);
    ime.draw(&mut c, &opts);
    assert_eq!(ime.tap(145, 431), Event::Changed);
    ime.draw(&mut c, &opts);
    assert_eq!(ime.tap(145, 431), Event::Changed);
    ime.draw(&mut c, &opts);
    ime.tap(67, 291);
    assert_eq!(ime.text, "我A");
    ime.set_text("文".repeat(1000));
    ime.move_by(-500);
    ime.draw(&mut c, &opts);
    assert!(ime.keys.len() < 128);
    assert_eq!(ime.hit(42, 110), Some(Key::Cursor(-1)));
    assert_eq!(ime.hit(598, 110), Some(Key::Cursor(1)));
}
