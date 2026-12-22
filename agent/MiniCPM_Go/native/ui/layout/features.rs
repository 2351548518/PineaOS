use super::*;
impl Ui {
    fn card_row(&mut self, c: &mut Canvas, index: usize, x: i32, y: i32, w: i32) {
        let row = &self.nav.view.rows[index];
        let has_hint = !row.hint.is_empty();
        let accent = if row.danger { "#AD3442" } else { TEAL };
        c.rect(x, y, w, 70, 16, CARD);
        c.rect(
            x + 12,
            y + 21,
            4,
            28,
            2,
            if row.danger {
                "#DA5667"
            } else if row.secret {
                GOLD
            } else {
                "#7ACABB"
            },
        );
        c.text(
            x + 29,
            y + if has_hint { 23 } else { 35 },
            &mono(&row.label, if w < 300 { 12 } else { 26 }),
            19,
            if row.danger { accent } else { TEXT },
            w - 54,
        );
        if has_hint {
            c.text(
                x + 29,
                y + 49,
                &mono(&row.hint, if w < 300 { 15 } else { 33 }),
                15,
                MUTE,
                w - 51,
            )
        }
        next(c, x + w - 20, y + 35);
        self.keys.push(((x, y, w, 70), Key::Row(index)));
    }
    pub(super) fn feature(&mut self, c: &mut Canvas) {
        if self.nav.pad.is_some() {
            c.rect(0, 0, 640, 480, 0, BG);
            c.center(320, 39, "在网格内点按或滑动  ·  点此取消", 20, TEXT, 602);
            c.rect(64, 74, 512, 384, 12, DEEP);
            for x in (128..576).step_by(64) {
                c.line(x, 74, x, 457, 1, "#407573")
            }
            for y in (138..457).step_by(64) {
                c.line(64, y, 575, y, 1, "#407573")
            }
            return;
        }
        if let Some((a, text, _)) = &self.nav.review {
            let note = if a.secret || text.is_empty() {
                String::new()
            } else {
                format!("\n{text}")
            };
            let content = format!("{}\n{}{}", a.label, a.confirm, note);
            let words = lines(&content, 24);
            self.max = words.len().saturating_sub(1) / 9;
            self.scroll = self.scroll.min(self.max);
            c.rect(17, 85, 606, 305, 18, CARD);
            for (i, row) in words.iter().skip(self.scroll * 9).take(9).enumerate() {
                c.text(
                    36,
                    113 + i as i32 * 31,
                    row,
                    19,
                    if i == 0 { TEAL } else { TEXT },
                    565,
                )
            }
            let danger = a.danger;
            self.button(
                c,
                (18, 405, 183, 56),
                Key::Back,
                if !a.secret && !a.input.is_empty() {
                    "返回修改"
                } else {
                    "取消"
                },
                CARD,
                TEXT,
                19,
            );
            if self.max > 0 {
                c.center(
                    314,
                    434,
                    &format!("{} / {}", self.scroll + 1, self.max + 1),
                    17,
                    MUTE,
                    167,
                )
            }
            if self.scroll < self.max {
                self.button(
                    c,
                    (423, 405, 199, 56),
                    Key::Older,
                    "继续阅读",
                    MINT,
                    CARD,
                    20,
                )
            } else {
                self.button(
                    c,
                    (423, 405, 199, 56),
                    Key::Approve,
                    "确认操作",
                    if danger { "#AD3442" } else { MINT },
                    CARD,
                    19,
                )
            }
            return;
        }
        if self.draw_media(c) {
            return;
        }
        let view = &self.nav.view;
        let pet = view.image.len() == 76800;
        let image = view.image.len() == 320 * 240 * 3;
        let words = if view.body.is_empty() {
            Vec::new()
        } else {
            lines(&view.body, 28)
        };
        let count = view.rows.len();
        if image && (1..=4).contains(&count) && lines(&view.body, 16).len() <= 4 {
            self.scroll = 0;
            self.max = 0;
            for (j, line) in view.image.chunks_exact(960).enumerate() {
                let k = ((93 + j) * 640 + 18) * 3;
                c.pixels[k..k + 960].copy_from_slice(line)
            }
            for (i, s) in lines(&view.body, 16).iter().enumerate() {
                c.text(22, 354 + i as i32 * 27, s, 18, MUTE, 311)
            }
            for i in 0..count {
                self.card_row(c, i, 350, 94 + i as i32 * 84, 274)
            }
            return;
        }
        let wide = view
            .rows
            .iter()
            .any(|a| a.label.chars().count() > 12 || a.hint.chars().count() > 16);
        let columns = if wide { 1 } else { 2 };
        let detail_pages = if pet {
            0
        } else if image {
            1
        } else if words.len() > 4 || count == 0 {
            words.len().div_ceil(10)
        } else {
            0
        };
        let lead = if pet {
            2
        } else if detail_pages == 0 && !words.is_empty() {
            words.len().div_ceil(2)
        } else {
            0
        };
        let first = (4 - lead) * columns;
        let pages = if count > 0 {
            1 + count.saturating_sub(first).div_ceil(columns * 4)
        } else {
            0
        };
        self.max = (detail_pages + pages).saturating_sub(1);
        self.scroll = self.scroll.min(self.max);
        if pet && self.scroll == 0 {
            c.rect(17, 81, 606, 157, 21, CARD);
            for (j, line) in view.image.chunks_exact(480).enumerate() {
                let k = ((78 + j) * 640 + 26) * 3;
                c.pixels[k..k + 480].copy_from_slice(line)
            }
            for (i, s) in lines(&view.body, 20).iter().take(5).enumerate() {
                c.text(202, 105 + i as i32 * 28, s, 18, TEXT, 410)
            }
        } else if image && self.scroll == 0 {
            for (j, line) in view.image.chunks_exact(960).enumerate() {
                let k = ((117 + j) * 640 + 21) * 3;
                c.pixels[k..k + 960].copy_from_slice(line)
            }
            for (i, s) in lines(&view.body, 13).iter().take(9).enumerate() {
                c.text(357, 105 + i as i32 * 32, s, 18, TEXT, 260)
            }
        } else if self.scroll < detail_pages || lead > 0 && self.scroll == 0 {
            let h = if detail_pages > 0 {
                305
            } else {
                (lead * 79 - 9) as i32
            };
            c.rect(17, 85, 606, h, 17, CARD);
            for (i, s) in words.iter().skip(self.scroll * 10).take(10).enumerate() {
                c.text(34, 106 + i as i32 * 29, s, 19, TEXT, 570);
            }
        } else if count == 0 {
            c.center(320, 236, "暂无内容", 21, MUTE, 540)
        }
        if self.scroll >= detail_pages {
            let page = self.scroll - detail_pages;
            let offset = if page == 0 {
                0
            } else {
                first + (page - 1) * columns * 4
            };
            let padding = if page == 0 { lead } else { 0 };
            for i in offset..count.min(offset + columns * (4 - padding)) {
                let x = 17 + ((i - offset) % columns) as i32 * 308;
                let y = 85 + (padding + (i - offset) / columns) as i32 * 79;
                self.card_row(c, i, x, y, if columns == 1 { 606 } else { 298 });
            }
        }
        if self.max > 0 {
            self.pager(c, self.scroll, self.max);
            if detail_pages > 0 && count != 0 {
                if self.scroll + 1 == detail_pages {
                    self.button(
                        c,
                        (441, 405, 181, 56),
                        Key::Older,
                        "可用操作",
                        MINT,
                        CARD,
                        19,
                    )
                } else if self.scroll < detail_pages {
                    self.button(
                        c,
                        (213, 405, 214, 56),
                        Key::Jump(detail_pages),
                        &format!("{}/{} · 跳到操作", self.scroll + 1, detail_pages),
                        TINT,
                        TEAL,
                        17,
                    );
                } else if detail_pages > 1 {
                    self.button(
                        c,
                        (213, 405, 214, 56),
                        Key::Jump(0),
                        "回到开头",
                        TINT,
                        TEAL,
                        18,
                    )
                }
            }
        }
    }
}
