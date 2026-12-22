//! A privacy mask for the last presented Rust frame. No pixel buffers or
//! strings are retained here. The host selects trusted node indices only.
const W: i32 = 640;
const H: i32 = 480;
type Rect = [i32; 4];
#[derive(Default)]
pub struct Projection {
    nodes: Vec<(usize, Rect)>,
    exclusions: Vec<Rect>,
    overflow: bool,
}
impl Projection {
    pub fn clear(&mut self) {
        self.nodes.clear();
        self.exclusions.clear();
        self.overflow = false;
    }
    pub fn node(&mut self, start: usize, role: &str, x: i32, y: i32) {
        let area = match role {
            "header" => [88, 18, 342, 58],
            "tile" => [x - 88, y - 25, 176, 32],
            "option" => [30, y - 25, 576, 50],
            "index" => [233, y - 20, 174, 40],
            _ => [0; 4],
        };
        self.nodes.push((start, area));
    }
    pub fn opaque_button(&mut self, x: i32, y: i32, w: i32, h: i32) {
        if let Some(last) = self.nodes.last_mut() {
            // Rounded corners may show underlying media.
            last.1 = [x + 8, y + 8, w - 16, h - 16];
        }
    }
    pub fn bitmap(&mut self, data: &str, kind: i32, label: &str, area: Rect) {
        if self.overflow {
            return;
        }
        if kind == 0
            && self.nodes.last().is_some_and(|(offset, _)| {
                data[*offset..].trim_end_matches('\n').splitn(5, ' ').nth(4) == Some(label)
            })
        {
            return;
        }
        if self.exclusions.len() == 192 {
            self.overflow = true;
            return;
        }
        self.exclusions.push(area);
    }
    pub fn masked(&self, source: &[u8], allowed: u64, dest: &mut [u8]) -> bool {
        if dest.len() != source.len() || source.len() != (W * H * 3) as usize {
            return false;
        }
        dest.fill(31);
        if self.overflow {
            return false;
        }
        let mut copied = false;
        let mut rect = |[x, y, w, h]: Rect, reveal: bool| {
            let x0 = x.clamp(0, W);
            let x1 = x.saturating_add(w).clamp(0, W);
            if x0 >= x1 {
                return;
            }
            for row in y.clamp(0, H)..y.saturating_add(h).clamp(0, H) {
                let range = ((row * W + x0) * 3) as usize..((row * W + x1) * 3) as usize;
                if reveal {
                    dest[range.clone()].copy_from_slice(&source[range]);
                    copied = true;
                } else {
                    dest[range].fill(31)
                }
            }
        };
        for (i, (_, area)) in self.nodes.iter().take(64).enumerate() {
            if (allowed >> i) & 1 == 1 {
                rect(*area, true)
            }
        }
        // A private raster wins even if it is painted over a public widget.
        for r in &self.exclusions {
            rect(*r, false)
        }
        copied
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn masks_media_and_private_text_on_top_of_public_buttons() {
        let mut p = Projection::default();
        let src = vec![200; (W * H * 3) as usize];
        let mut dst = src.clone();
        p.node(0, "button", 40, 40);
        p.opaque_button(10, 10, 60, 60);
        p.bitmap("button 40 40 0 Safe\n", 0, "secret", [21, 21, 5, 4]);
        p.bitmap("", 1, "@camera", [30, 30, 5, 5]);
        assert!(p.masked(&src, 1, &mut dst));
        for (n, v) in [(0, 31), (10, 31), (22, 31), (31, 31), (40, 200), (70, 31)] {
            assert_eq!(dst[(n * 641 * 3) as usize], v);
        }
        assert!(!p.masked(&src, 0, &mut dst));
        assert!(dst.iter().all(|p| *p == 31));
        p.clear();
        assert!(!p.masked(&src, 1, &mut dst));
    }
}
