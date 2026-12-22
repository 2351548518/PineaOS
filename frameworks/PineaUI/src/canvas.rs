//! CPU renderer. Coordinates are logical screen pixels. The callback only supplies
//! font masks or decoded media, and retains its bitmap until its next invocation.
use crate::{CARD, BG, MINT, TEXT};
pub const W: i32 = 640;
pub const H: i32 = 480;
#[repr(C)]
#[derive(Default)]
pub struct Bitmap {
    pub data: *const u8,
    pub len: usize,
    pub w: i32,
    pub h: i32,
}
pub type Raster = extern "C" fn(i32, *const u8, usize, i32, i32, *mut Bitmap) -> i32;

fn color(s: &str) -> [u8; 3] {
    let c = u32::from_str_radix(s.trim_start_matches('#'), 16).unwrap_or(0xffffff);
    [(c >> 16) as u8, (c >> 8) as u8, c as u8]
}

// A rectangle row is 3-byte RGB, not a 4-byte aligned integer format. Using
// groups of 16 keeps RGB order while enabling 128-bit stores, even for a
// clipped span whose left edge is not aligned to a word boundary.
#[inline]
fn fill_rgb(row: &mut [u8], c: [u8; 3]) {
    let tail = if row.len() >= 48 {
        let [r, g, b] = c;
        let block = [
            r, g, b, r, g, b, r, g, b, r, g, b, r, g, b, r, g, b, r, g, b, r, g, b, r, g, b, r, g,
            b, r, g, b, r, g, b, r, g, b, r, g, b, r, g, b, r, g, b,
        ];
        let mut chunks = row.chunks_exact_mut(48);
        for dest in &mut chunks {
            dest.copy_from_slice(&block);
        }
        chunks.into_remainder()
    } else {
        row
    };
    for pixel in tail.chunks_exact_mut(3) {
        pixel.copy_from_slice(&c);
    }
}

// Text alpha uses the same integer rounding in both paths. For x in
// 0..=255*255, (x+127)/255 == (x + ((x+128)>>8) + 128)>>8.
#[inline]
fn blend_scalar(dst: &mut [u8], masks: &[u8], fg: [u8; 3]) {
    for (px, &mask) in dst.chunks_exact_mut(3).zip(masks) {
        if mask == 0 {
            continue;
        }
        if mask == 255 {
            px.copy_from_slice(&fg);
            continue;
        }
        let a = mask as u16;
        for k in 0..3 {
            px[k] = ((fg[k] as u16 * a + px[k] as u16 * (255 - a) + 127) / 255) as u8;
        }
    }
}

#[inline]
fn blend_row(dst: &mut [u8], masks: &[u8], fg: [u8; 3]) {
    #[cfg(all(target_arch = "aarch64", target_feature = "neon"))]
    let (dst, masks) = {
        use core::arch::aarch64::*;
        #[inline]
        #[target_feature(enable = "neon")]
        fn mix(pixel: uint8x8_t, ink: uint8x8_t, a: uint8x8_t, inv: uint8x8_t) -> uint8x8_t {
            let sum = vmlal_u8(vmull_u8(ink, a), pixel, inv);
            vrshrn_n_u16::<8>(vrsraq_n_u16::<8>(sum, sum))
        }
        // SAFETY: This block is compiled only for ARM64 with NEON enabled.
        let [r, g, b] = fg.map(|v| unsafe { vdup_n_u8(v) });
        let mut pixels = dst.chunks_exact_mut(24);
        let mut coverage = masks.chunks_exact(8);
        for (rgb, mask) in pixels.by_ref().zip(coverage.by_ref()) {
            if mask == [0; 8] {
                continue;
            }
            // SAFETY: Each chunk has exactly 24 mutable RGB bytes and 8
            // independent mask bytes. The vld/vst byte forms allow unaligned
            // rows, and the truncated right edge uses the scalar path.
            unsafe {
                let a = vld1_u8(mask.as_ptr());
                let inv = vmvn_u8(a);
                let p = vld3_u8(rgb.as_ptr());
                let q = uint8x8x3_t(
                    mix(p.0, r, a, inv),
                    mix(p.1, g, a, inv),
                    mix(p.2, b, a, inv),
                );
                vst3_u8(rgb.as_mut_ptr(), q);
            }
        }
        (pixels.into_remainder(), coverage.remainder())
    };
    blend_scalar(dst, masks, fg);
}

pub struct Canvas {
    pub pixels: Vec<u8>,
    pub raster: Option<Raster>,
    nodes: Option<String>,
    projection: Option<Box<crate::projection::Projection>>,
}
impl Canvas {
    pub fn new() -> Self {
        Self {
            pixels: vec![0; (W * H * 3) as usize],
            raster: None,
            nodes: None,
            projection: None,
        }
    }
    pub fn masked(&self, bits: u64, dest: &mut [u8]) -> bool {
        self.projection
            .as_ref()
            .is_some_and(|p| p.masked(&self.pixels, bits, dest))
    }
    // Opt in per foreground session. Never collect media, arbitrary text,
    // input values or pixel data. Ordinary frames don't allocate a tree.
    pub fn watch(&mut self, yes: bool) {
        self.projection = yes.then(Box::default);
        self.nodes = if yes {
            Some(String::with_capacity(768))
        } else {
            None
        };
    }
    pub fn snapshot(&self) -> &str {
        self.nodes.as_deref().unwrap_or("")
    }
    pub fn node(&mut self, role: &str, x: i32, y: i32, title: &str, on: bool) {
        let Some(nodes) = self.nodes.as_mut() else {
            return;
        };
        if !(0..W).contains(&x)
            || !(0..H).contains(&y)
            || nodes.len() > 3400
            || title.is_empty()
            || title.len() > 96
            || title.chars().any(char::is_control)
        {
            return;
        }
        use std::fmt::Write;
        if let Some(p) = &mut self.projection {
            p.node(nodes.len(), role, x, y)
        }
        let _ = writeln!(nodes, "{} {} {} {} {}", role, x, y, u8::from(on), title);
    }
    pub fn clear(&mut self) {
        if let Some(p) = &mut self.projection {
            p.clear()
        }
        if let Some(nodes) = self.nodes.as_mut() {
            nodes.clear();
        }
        let a = color(BG);
        let b = [14u8, 36, 51];
        for y in 0..H {
            let mut rgb = a;
            for i in 0..3 {
                rgb[i] = ((a[i] as i32 * (H - y) + b[i] as i32 * y) / H) as u8;
            }
            self.span(0, W, y, rgb);
        }
    }
    #[inline]
    fn span(&mut self, x: i32, r: i32, y: i32, c: [u8; 3]) {
        if y < 0 || y >= H {
            return;
        }
        let x = x.max(0);
        let r = r.min(W);
        if r <= x {
            return;
        }
        let start = ((y * W + x) * 3) as usize;
        let dst = &mut self.pixels[start..start + ((r - x) * 3) as usize];
        fill_rgb(dst, c);
    }
    pub fn rect(&mut self, x: i32, y: i32, w: i32, h: i32, r: i32, col: &str) {
        if w <= 0 || h <= 0 || x > W || y > H || x < -8192 || y < -8192 || w > 8192 || h > 8192 {
            return;
        }
        let r = r.max(0).min(w / 2).min(h / 2);
        let rgb = color(col);
        for j in y.max(0)..(y + h).min(H) {
            let d = (j - y).min(y + h - 1 - j);
            let k = if d >= r {
                0
            } else {
                let v = (r - d) as f32 - 0.5;
                r - ((r * r) as f32 - v * v).sqrt().round() as i32
            };
            self.span(x + k, x + w - k, j, rgb);
        }
    }
    pub fn line(&mut self, mut x: i32, mut y: i32, x1: i32, y1: i32, width: i32, col: &str) {
        if [x, y, x1, y1].iter().any(|&n| !(-8192..=8192).contains(&n)) {
            return;
        }
        let dx = (x1 - x).abs();
        let dy = -(y1 - y).abs();
        let sx = if x < x1 { 1 } else { -1 };
        let sy = if y < y1 { 1 } else { -1 };
        let w = width.clamp(1, 32);
        let c = color(col);
        // A horizontal or vertical stroke is a union of overlapping squares.
        // Fill each row only once, with the same asymmetric even-width brush.
        if x == x1 || y == y1 {
            let left = x.min(x1) - w / 2;
            let right = x.max(x1) - w / 2 + w;
            for v in (y.min(y1) - w / 2).max(0)..(y.max(y1) - w / 2 + w).min(H) {
                self.span(left, right, v, c);
            }
            return;
        }
        let mut err = dx + dy;
        loop {
            for v in y - w / 2..y - w / 2 + w {
                self.span(x - w / 2, x - w / 2 + w, v, c);
            }
            if x == x1 && y == y1 {
                break;
            }
            let n = 2 * err;
            if n >= dy {
                err += dy;
                x += sx
            }
            if n <= dx {
                err += dx;
                y += sy
            }
        }
    }
    pub fn circle(&mut self, x: i32, y: i32, r: i32, s: &str) {
        if r < 1 || r > 1024 {
            return;
        }
        let rgb = color(s);
        for dy in -r..=r {
            let dx = ((r * r - dy * dy) as f32).sqrt() as i32;
            self.span(x - dx, x + dx + 1, y + dy, rgb);
        }
    }
    fn bitmap(
        &mut self,
        kind: i32,
        x: i32,
        y: i32,
        s: &str,
        w: i32,
        h: i32,
        col: &str,
        center: bool,
    ) {
        if s.is_empty() || w <= 0 || h <= 0 {
            return;
        }
        let Some(f) = self.raster else { return };
        let mut b = Bitmap::default();
        if f(kind, s.as_ptr(), s.len(), w, h, &mut b) != 1
            || b.data.is_null()
            || b.w < 1
            || b.h < 1
            || b.w > 1280
            || b.h > 960
        {
            return;
        }
        let channels = if kind == 0 { 1 } else { 3 };
        if b.len != (b.w * b.h * channels) as usize {
            return;
        }
        // Callback returns a pinned byte buffer valid until the next call. No nested calls here.
        let src = unsafe { std::slice::from_raw_parts(b.data, b.len) };
        let left = if kind == 0 {
            if center {
                x - b.w / 2
            } else {
                x
            }
        } else {
            x + (w - b.w) / 2
        };
        let top = if kind == 0 {
            y - b.h / 2
        } else {
            y + (h - b.h) / 2
        };
        if let (Some(p), Some(nodes)) = (&mut self.projection, &self.nodes) {
            p.bitmap(nodes, kind, s, [left, top, b.w, b.h])
        }
        let lo = 0.max(-left);
        let hi = b.w.min(W - left);
        if hi <= lo {
            return;
        }
        let fg = color(col);
        for row in 0.max(-top)..b.h.min(H - top) {
            let i = ((row + top) * W + left + lo) as usize * 3;
            let n = (hi - lo) as usize;
            let j = (row * b.w + lo) as usize;
            let dst = &mut self.pixels[i..i + 3 * n];
            if channels == 3 {
                dst.copy_from_slice(&src[3 * j..3 * (j + n)]);
            } else {
                blend_row(dst, &src[j..j + n], fg);
            }
        }
    }
    pub fn text(&mut self, x: i32, y: i32, s: &str, size: i32, col: &str, w: i32) {
        self.bitmap(0, x, y, s, w, size, col, false)
    }
    pub fn center(&mut self, x: i32, y: i32, s: &str, size: i32, col: &str, w: i32) {
        self.bitmap(0, x, y, s, w, size, col, true)
    }
    pub fn media(&mut self, x: i32, y: i32, w: i32, h: i32, path: &str, zoom: bool) {
        self.bitmap(if zoom { 2 } else { 1 }, x, y, path, w, h, BG, false)
    }
    pub fn card(&mut self, x: i32, y: i32, w: i32, h: i32) {
        self.rect(x, y, w, h, 22, CARD)
    }
    pub fn button(&mut self, x: i32, y: i32, w: i32, h: i32, s: &str, on: bool) {
        if self.nodes.is_some() {
            let before = self.snapshot().len();
            self.node("button", x + w / 2, y + h / 2, s, on);
            if self.snapshot().len() != before {
                if let Some(p) = &mut self.projection {
                    p.opaque_button(x, y, w, h)
                }
            }
        }
        self.rect(x, y, w, h, 22, if on { MINT } else { "#2A5263" });
        self.center(
            x + w / 2,
            y + h / 2,
            s,
            if h <= 45 { 16 } else { 18 },
            if on { "#12343B" } else { TEXT },
            w - 12,
        )
    }
    pub fn header(&mut self, title: &str, action: &str) {
        self.node("header", 46, 47, title, false);
        self.circle(46, 47, 29, CARD);
        self.line(51, 37, 41, 47, 3, TEXT);
        self.line(41, 47, 51, 57, 3, TEXT);
        self.text(
            94,
            48,
            title,
            26,
            TEXT,
            if action.is_empty() { 520 } else { 344 },
        );
        if !action.is_empty() {
            self.button(448, 19, 174, 57, action, false)
        }
    }
}
#[cfg(test)]
mod canvas_tests {
    use super::*;

    #[test]
    fn span_preserves_alignment_and_outside_pixels() {
        for shift in 0..16 {
            for n in [1, 2, 7, 15, 16, 17, 31, 32, 47, 48, 49, 96, 639, 640] {
                let mut pixels = vec![0xA5; shift + 3 * n + 16];
                let mut expected = pixels.clone();
                for k in 0..3 * n {
                    expected[shift + k] = [239, 111, 7][k % 3];
                }
                fill_rgb(&mut pixels[shift..shift + n * 3], [239, 111, 7]);
                assert_eq!(pixels, expected);
            }
        }
    }
    #[test]
    fn clipped_square_brush_both_directions() {
        let mut a = Canvas::new();
        let mut b = Canvas::new();
        let rgb = [239, 111, 7];
        for w in [1, 2, 3, 6, 15, 32] {
            for (x, y, u, v) in [
                (-12, 5, 222, 5),
                (333, 476, 405, 476),
                (630, -20, 630, 490),
                (209, 474, 209, 88),
                (666, 8, -19, 8),
                (27, 133, 27, 133),
            ] {
                a.pixels.fill(0);
                b.pixels.fill(0);
                a.line(x, y, u, v, w, "#EF6F07");
                for px in x.min(u)..=x.max(u) {
                    for py in y.min(v)..=y.max(v) {
                        for j in py - w / 2..py - w / 2 + w {
                            b.span(px - w / 2, px - w / 2 + w, j, rgb);
                        }
                    }
                }
                assert!(a.pixels == b.pixels);
            }
        }
    }

    #[test]
    fn mask_vector_and_tail_are_exact() {
        for &n in &[1, 7, 8, 9, 15, 16, 24, 31, 32, 63, 64, 96, 256, 639, 640] {
            let src: Vec<_> = (0..n).map(|i| (i * 67) as u8).collect();
            for v in 0..=255 {
                let mut row: Vec<_> = (0..3 * n + 1).map(|i| (i * 31) as u8).collect();
                let mut expected = row.clone();
                let fg = [v, 255 - v, 73];
                blend_scalar(&mut expected[1..], &src, fg);
                blend_row(&mut row[1..], &src, fg);
                assert_eq!(row, expected);
            }
        }
    }
}
