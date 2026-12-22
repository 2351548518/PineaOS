//! Bind the system IME to the same send, navigation and approval paths
//! used by the rest of the client. No key produces a tool operation directly.
pub use crate::ime::{Ime as Editor, Lang};
use crate::{
    ime,
    ui::{Effect, Key, Page, Ui},
};

impl Ui {
    pub fn accepts_hardware_keys(&self) -> bool {
        self.page == Page::Input
            && ((!self.busy && !self.sending) || self.sending && self.outbox.is_some())
            && !self.nav.loading
    }

    pub fn tap_target(&self, x: i32, y: i32, end_x: i32, end_y: i32) -> Option<Key> {
        if self.page == Page::Input && y >= 76 {
            return (end_y >= 76 && self.draft.same_key(x, y, end_x, end_y))
                .then_some(Key::ImeTap(x, y));
        }
        self.hit(x, y)
            .filter(|k| Some(k) == self.hit(end_x, end_y).as_ref())
    }

    pub fn ime_key(&mut self, key: ime::Key) -> Effect {
        if self.page != Page::Input || self.nav.loading {
            return Effect::Draw;
        }
        self.notice.clear();
        let event = self.draft.key(key);
        self.ime_event(event)
    }

    pub fn ime_tap(&mut self, x: i32, y: i32) -> Effect {
        if self.page != Page::Input || self.nav.loading {
            return Effect::Draw;
        }
        let event = self.draft.tap(x, y);
        self.ime_event(event)
    }

    fn ime_event(&mut self, event: ime::Event) -> Effect {
        match event {
            ime::Event::Submit => self.press(Key::Send, false),
            ime::Event::Cancel => self.press(Key::Back, false),
            ime::Event::Limit => self.warn("已达输入上限，请精简内容"),
            ime::Event::Pending => self.warn("请先选择候选字词或退格"),
            ime::Event::Ignored | ime::Event::Changed => Effect::Draw,
        }
    }
}
