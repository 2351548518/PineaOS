//! Modal choices keep the pet page and its navigation entry alive.
//! No background tap may fall through to a preference.
use super::*;
use crate::ui::Effect;

fn variants(op: &str) -> Option<[&'static str; 3]> {
    match op {
        "pet.theme" => Some(["随时间", "日间", "夜间"]),
        "pet.size" => Some(["小", "标准", "大"]),
        _ => None,
    }
}

impl Ui {
    pub(crate) fn pick_pet_option(&mut self, n: usize) -> Effect {
        if self.page != Page::Feature
            || self.nav.view.refresh != "pet.settings"
            || self.nav.review.is_some()
            || self.nav.loading
        {
            return Effect::Draw;
        }
        let Some(i) = self.nav.pet_choice.take() else {
            return Effect::Draw;
        };
        let Some(mut a) = self.nav.view.rows.get(i).cloned() else {
            return Effect::Draw;
        };
        let Some(labels) = variants(&a.op) else {
            return Effect::Draw;
        };
        if n >= labels.len()
            || a.hint == labels[n]
            || !a.confirm.is_empty()
            || a.danger
            || !a.input.is_empty()
        {
            return Effect::Draw;
        }
        a.arg = n.to_string();
        self.dispatch(a, String::new(), false)
    }

    pub(in crate::layout) fn pet_panel(&mut self, c: &mut Canvas) -> bool {
        if self.nav.view.refresh != "pet.settings" {
            return false;
        }
        let exclusive = self
            .nav
            .review
            .as_ref()
            .is_some_and(|(a, _, _)| a.op == "pet.exclusive" && !a.danger);
        if self.nav.review.is_some() && !exclusive {
            return false;
        }
        if !self.draw_pet_settings(c) {
            return false;
        }
        if !exclusive && self.nav.pet_choice.is_none() {
            return true;
        }
        self.keys.clear();
        let top = if exclusive { 254 } else { 320 };
        for b in &mut c.pixels[..(top as usize + 22) * 640 * 3] {
            *b = ((*b as u16 * 11 + 120) / 16) as u8;
        }
        self.keys.push(((0, 0, 640, top), Key::Back));
        c.rect(0, top, 640, 480 - top, 22, CARD);
        c.rect(0, top + 40, 640, 440 - top, 0, CARD);
        c.rect(289, top + 9, 62, 4, 2, LINE);
        if exclusive {
            let a = &self.nav.review.as_ref().unwrap().0;
            let act = if a.hint == "开" { "关闭" } else { "开启" };
            c.text(24, top + 43, &format!("{act}独占应用悬浮？"), 23, TEXT, 586);
            c.text(
                24,
                top + 85,
                "仅在支持的独占应用中显示宠物。",
                19,
                MUTE,
                588,
            );
            c.text(
                24,
                top + 116,
                "点击宠物所在的位置时，触摸会传给下方应用。",
                19,
                MUTE,
                588,
            );
            self.button(c, (23, 400, 292, 56), Key::Back, "取消", BG, TEXT, 19);
            self.button(c, (325, 400, 292, 56), Key::Approve, act, MINT, CARD, 19);
        } else if let Some(a) = self.nav.pet_choice.and_then(|i| self.nav.view.rows.get(i)) {
            if let Some(labels) = variants(&a.op) {
                c.text(24, top + 42, &a.label, 22, TEXT, 550);
                for (n, label) in labels.iter().enumerate() {
                    let selected = a.hint == *label;
                    let x = 23 + n as i32 * 202;
                    button(
                        c,
                        &mut self.keys,
                        (x, 399, 190, 57),
                        Key::PetOption(n),
                        label,
                        if selected { MINT } else { BG },
                        if selected { CARD } else { TEXT },
                        20,
                    );
                    if selected {
                        c.line(x + 150, 428, x + 155, 433, 2, CARD);
                        c.line(x + 155, 433, x + 165, 421, 2, CARD);
                    }
                }
            }
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::service::Request;
    fn fixture() -> Ui {
        let mut ui = Ui::new();
        ui.data.sid = "1".into();
        ui.finish_view(demo_pet_settings(4));
        ui
    }
    fn press(ui: &mut Ui, x: i32, y: i32) -> Effect {
        ui.draw(&mut Canvas::new());
        let k = ui.tap_target(x, y, x, y).unwrap();
        ui.press(k, false)
    }
    #[test]
    fn picker_outside_cancel_and_explicit_choice() {
        let mut ui = fixture();
        for (y, op) in [(210, "pet.theme"), (282, "pet.size")] {
            press(&mut ui, 500, y);
            assert!(ui.nav.pet_choice.is_some());
            assert!(matches!(press(&mut ui, 234, 207), Effect::Draw));
            assert!(ui.nav.pet_choice.is_none());
            assert_eq!(ui.nav.view.refresh, "pet.settings");
            press(&mut ui, 500, y);
            let Effect::Request(Request::Tool(call)) = press(&mut ui, 519, 430) else {
                panic!("no option request")
            };
            assert_eq!(call.action.op, op);
            assert_eq!(call.action.arg, "2");
            assert!(!call.confirmed);
        }
    }
    #[test]
    fn exclusive_needs_real_confirmation_and_cancel_does_not_apply() {
        let mut ui = fixture();
        for _ in 0..2 {
            assert!(matches!(press(&mut ui, 274, 350), Effect::Draw));
            assert!(ui.nav.review.is_some());
            assert!(matches!(press(&mut ui, 100, 425), Effect::Draw));
            assert!(ui.nav.review.is_none());
        }
        press(&mut ui, 274, 350);
        let Effect::Request(Request::Tool(c)) = press(&mut ui, 477, 425) else {
            panic!("confirmation missing")
        };
        assert!(c.confirmed);
        assert_eq!(c.action.op, "pet.exclusive");
    }
    #[test]
    fn editor_keeps_chat_draft_on_rejection_and_save() {
        let mut ui = fixture();
        ui.draft.set_text("保留输入".into());
        press(&mut ui, 564, 430);
        assert_eq!(ui.page, Page::Input);
        ui.draft.set_text("字".repeat(97));
        assert!(matches!(ui.submit_form(), Effect::Draw));
        assert_eq!(ui.page, Page::Input);
        ui.draft.set_text("字".repeat(96));
        let Effect::Request(Request::Tool(c)) = ui.submit_form() else {
            panic!("lost editor")
        };
        assert_eq!(c.action.op, "pet.question");
        assert_eq!(ui.draft.text, "保留输入");
    }
    #[test]
    fn chat_badge_keeps_draft_and_uses_selected_pet() {
        let mut u = Ui::new();
        u.data.sid = "7".into();
        u.media.demo = true;
        u.draft.set_text("草稿".into());
        let Effect::Request(Request::Tool(req)) = press(&mut u, 280, 36) else {
            panic!("badge")
        };
        assert_eq!(req.action.op, "pet.home");
        for i in 0..6 {
            let s = demo_pet(&Action {
                arg: i.to_string(),
                ..Action::new("pet.skin")
            })
            .unwrap();
            u.finish_view(s);
            u.finish_view(demo_pet_settings(i));
            let mut changed = demo_pet_settings(i);
            changed.refresh_arg = format!("v2:{i}:4:6:8:9:3");
            u.finish_view(changed);
            u.pop_view();
            assert_eq!(u.nav.view.refresh, "pet.home");
            assert_eq!(u.data.skin, Some(i));
        }
        u.pop_view();
        assert_eq!(u.page, Page::Home);
        assert_eq!(u.draft.text, "草稿");
        u.data.name = "任务".repeat(100);
        u.draw(&mut Canvas::new());
        for (x, k) in [
            (170, Key::Open("ws.sessions")),
            (328, Key::Open("pet.home")),
            (440, Key::TaskList),
            (518, Key::Open("tools")),
            (600, Key::Exit),
        ] {
            assert_eq!(u.hit(x, 34), Some(k))
        }
    }
}
