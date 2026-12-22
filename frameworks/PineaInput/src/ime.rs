//! Touch and hardware IME for the 640×480 Pinea SDK.
//! The caller owns the title bar and keeps one Ime per independent draft.
//! A layout pass configures field restrictions for all following key events.
use crate::Canvas;
#[path = "ime/clip.rs"]
mod clip;
#[path = "ime/pinyin.rs"]
mod pinyin;
#[path = "ime/view.rs"]
mod view;
#[cfg(test)]
#[path = "ime/tests.rs"]
mod tests;

#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub enum Lang {
    #[default]
    Pinyin9,
    Pinyin26,
    English,
    Symbols,
}

#[derive(Clone, PartialEq)]
pub struct Options {
    pub secret: bool,
    pub bluetooth_paste: bool,
    pub allow_reveal: bool,
    pub multiline: bool,
    pub max_bytes: usize,
    pub max_chars: usize,
    pub prompt: String,
    pub submit: String,
}
impl Default for Options {
    fn default() -> Self {
        Self {
            secret: false,
            bluetooth_paste: true,
            allow_reveal: false,
            multiline: false,
            max_bytes: 11500,
            max_chars: usize::MAX,
            prompt: "请输入内容".into(),
            submit: "完成".into(),
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Key {
    Char(char),
    Backspace,
    Delete,
    Left,
    Right,
    Home,
    End,
    Enter,
    Submit,
    Cancel,
    PageUp,
    PageDown,
    Shift,
    Switch(Lang),
    ToggleVisibility,
    Pick(usize),
    Cursor(i32),
    NextSpelling,
    PasteBluetooth(u64),
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Event {
    Ignored,
    Changed,
    Submit,
    Cancel,
    Limit,
    Pending,
}

#[derive(Default)]
pub struct Ime {
    pub text: String,
    pub lang: Lang,
    pub phonetic: String,
    preferred: Lang,
    uppercase: bool,
    symbols_alt: bool,
    reveal: bool,
    options: Options,
    // An interior byte boundary stays valid across mem::take. External
    // replacement of text defaults to the end of the new buffer.
    anchor: Option<(usize, usize, usize)>,
    picks: Vec<pinyin::Choice>,
    page: usize,
    spelling: usize,
    keys: Vec<((i32, i32, i32, i32), Key)>,
}

impl Ime {
    pub fn set_text(&mut self, text: String) {
        self.clear();
        self.text = text;
    }
    pub fn clear(&mut self) {
        self.anchor = None;
        self.text.clear();
        self.end_composition();
        self.keys.clear();
        self.reveal = false;
    }
    pub fn reset(&mut self) {
        self.clear()
    }
    pub fn init(&mut self) {
        pinyin::init()
    }
    pub fn pending(&self) -> bool {
        !self.phonetic.is_empty()
    }
    pub fn revealed(&self) -> bool {
        self.reveal && self.options.secret && self.options.allow_reveal
    }
    pub fn show_password(&mut self, on: bool) {
        self.reveal = on
    }
    pub fn sides(&self) -> (&str, &str) {
        let at = match self.anchor {
            Some((at, p, n))
                if self.text.as_ptr() as usize == p
                    && self.text.len() == n
                    && self.text.is_char_boundary(at) =>
            {
                at
            }
            _ => self.text.len(),
        };
        self.text.split_at(at)
    }
    fn position(&mut self, at: usize) {
        self.anchor =
            (at < self.text.len()).then_some((at, self.text.as_ptr() as usize, self.text.len()))
    }
    pub fn move_by(&mut self, n: i32) {
        if n == 0 {
            return;
        }
        let (left, right) = self.sides();
        let at = if n < 0 {
            left.char_indices()
                .rev()
                .nth(n.unsigned_abs() as usize - 1)
                .map_or(0, |(i, _)| i)
        } else {
            right
                .char_indices()
                .nth(n as usize)
                .map_or(self.text.len(), |(i, _)| left.len() + i)
        };
        self.position(at)
    }
    fn insert(&mut self, s: &str) -> Event {
        if self.text.len().saturating_add(s.len()) > self.options.max_bytes {
            return Event::Limit;
        }
        if self.options.max_chars != usize::MAX
            && self.text.chars().count().saturating_add(s.chars().count()) > self.options.max_chars
        {
            return Event::Limit;
        }
        let i = self.sides().0.len();
        self.text.insert_str(i, s);
        self.position(i + s.len());
        Event::Changed
    }
    fn end_composition(&mut self) {
        self.phonetic.clear();
        self.picks.clear();
        self.page = 0;
        self.spelling = 0;
    }
    fn suggest(&mut self, cycle: bool) {
        self.page = 0;
        if !cycle {
            self.spelling = 0
        }
        pinyin::suggest(&self.phonetic, &mut self.spelling, &mut self.picks);
    }
    pub fn choices(&self) -> Vec<char> {
        self.picks
            .iter()
            .filter_map(|p| p.word.chars().next())
            .collect()
    }
    fn commit(&mut self, index: usize, extra: Option<char>) -> Event {
        let Some(pick) = self.picks.get(index).copied() else {
            return Event::Pending;
        };
        let mut value = pick.word.to_owned();
        if let Some(c) = extra {
            if pick.used != self.phonetic.len() {
                return Event::Pending;
            }
            value.push(c);
        }
        let event = self.insert(&value);
        if event == Event::Changed {
            self.phonetic.drain(..pick.used);
            self.suggest(false);
        }
        event
    }
    pub fn edit(&mut self, c: char) {
        self.key(Key::Char(c));
    }
    pub fn pick(&mut self, i: usize) {
        self.key(Key::Pick(i));
    }
    pub fn backspace(&mut self) {
        self.key(Key::Backspace);
    }
    fn character(&mut self, c: char) -> Event {
        if c == '\n' || c == '\r' {
            return self.key(Key::Enter);
        }
        if c.is_control() {
            return Event::Ignored;
        }
        if !self.options.secret && matches!(self.lang, Lang::Pinyin9 | Lang::Pinyin26) {
            let digit = self.lang == Lang::Pinyin9 && ('2'..='9').contains(&c);
            if digit || c.is_ascii_alphabetic() {
                if self.phonetic.len() >= 32 {
                    return Event::Limit;
                }
                if let Some(first) = self.phonetic.as_bytes().first() {
                    if digit != first.is_ascii_digit() {
                        return Event::Pending;
                    }
                }
                self.phonetic.push(c.to_ascii_lowercase());
                self.suggest(false);
                return Event::Changed;
            }
        }
        if self.pending() {
            return self.commit(self.page * view::COUNT, (c != ' ').then_some(c));
        }
        self.insert(c.encode_utf8(&mut [0; 4]))
    }
    pub fn key(&mut self, key: Key) -> Event {
        match key {
            Key::Char(c) => return self.character(c),
            Key::PasteBluetooth(id) => {
                if self.options.secret || !self.options.bluetooth_paste || self.pending() {
                    return Event::Ignored;
                }
                let Some(text) = clip::load(id) else {
                    return Event::Ignored;
                };
                return self.insert(&text);
            }
            Key::Backspace if self.pending() => {
                self.phonetic.pop();
                self.suggest(false);
            }
            Key::Backspace => {
                let Some((i, _)) = self.sides().0.char_indices().next_back() else {
                    return Event::Ignored;
                };
                self.text.remove(i);
                self.position(i);
            }
            Key::Delete => {
                let (l, r) = self.sides();
                if r.is_empty() {
                    return Event::Ignored;
                }
                let at = l.len();
                self.text.remove(at);
                self.position(at);
            }
            Key::Home => self.position(0),
            Key::End => self.anchor = None,
            Key::Left => self.move_by(-1),
            Key::Right => self.move_by(1),
            Key::Cursor(n) => self.move_by(n),
            Key::Enter if self.pending() => return self.commit(self.page * view::COUNT, None),
            Key::Enter if self.options.multiline && !self.options.secret => {
                return self.insert("\n")
            }
            Key::Enter | Key::Submit => {
                return if self.pending() {
                    Event::Pending
                } else {
                    Event::Submit
                }
            }
            Key::Cancel if self.pending() => self.end_composition(),
            Key::Cancel => return Event::Cancel,
            Key::Pick(i) if i >= view::COUNT => return Event::Ignored,
            Key::Pick(i) => return self.commit(self.page * view::COUNT + i, None),
            Key::PageUp | Key::PageDown => {
                let pages = self.picks.len().div_ceil(view::COUNT);
                if pages < 2 {
                    return Event::Ignored;
                }
                self.page = (self.page + if key == Key::PageUp { pages - 1 } else { 1 }) % pages;
            }
            Key::NextSpelling => {
                if !self.pending() {
                    return Event::Ignored;
                }
                self.spelling += 1;
                self.suggest(true);
            }
            Key::Shift => match self.lang {
                Lang::English => self.uppercase = !self.uppercase,
                Lang::Symbols => self.symbols_alt = !self.symbols_alt,
                _ => return Event::Ignored,
            },
            Key::Switch(to) => {
                if self.pending() {
                    return Event::Pending;
                }
                if matches!(to, Lang::Pinyin9 | Lang::Pinyin26) {
                    if self.options.secret {
                        return Event::Ignored;
                    }
                    self.preferred = to;
                }
                self.lang = to;
                if to == Lang::Symbols {
                    self.symbols_alt = false
                }
            }
            Key::ToggleVisibility => {
                if !self.options.secret || !self.options.allow_reveal {
                    return Event::Ignored;
                }
                self.reveal = !self.reveal;
            }
        }
        Event::Changed
    }
    pub fn draw(&mut self, c: &mut Canvas, opts: &Options) {
        if self.options != *opts {
            if self.options.secret != opts.secret {
                self.end_composition()
            }
            if !opts.secret || !opts.allow_reveal {
                self.reveal = false
            }
            self.options.clone_from(opts);
        }
        if opts.secret && matches!(self.lang, Lang::Pinyin9 | Lang::Pinyin26) {
            self.lang = Lang::English
        }
        self.keys.clear();
        view::draw(self, c);
    }
    pub fn hit(&self, x: i32, y: i32) -> Option<Key> {
        self.keys.iter().rev().find_map(|&((l, t, w, h), k)| {
            ((l..l + w).contains(&x) && (t..t + h).contains(&y)).then_some(k)
        })
    }
    pub fn same_key(&self, x: i32, y: i32, x2: i32, y2: i32) -> bool {
        let a = self.hit(x, y);
        a.is_some() && a == self.hit(x2, y2)
    }
    pub fn tap(&mut self, x: i32, y: i32) -> Event {
        self.hit(x, y).map_or(Event::Ignored, |k| self.key(k))
    }
}
