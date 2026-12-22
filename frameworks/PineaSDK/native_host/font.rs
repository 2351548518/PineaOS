//! Session-local FreeType rasterizer for PineaSDK's horizontal BASIC labels.
//! dlopen keeps SDK 16 usable on firmware without FreeType. No device input,
//! per-user font selection, thread sharing or process-global string caches.
use std::{
    collections::HashMap,
    ffi::{c_char, c_void, CStr},
    ptr,
    rc::Rc,
};

const PATH: &CStr = c"/maixapp/share/font/SourceHanSansCN-Regular.otf";
const NUMERIC: &str = "0123456789.-+:° ℃ms%/";
const MAX_GLYPHS: usize = 384;
const MAX_BYTES: usize = 192 * 1024;
type Ptr = *mut c_void;

// Only the public LP64 prefixes of FT_FaceRec and FT_GlyphSlotRec are read.
#[repr(C)]
struct Face {
    info: [i64; 5],
    names: [Ptr; 2],
    fixed: i32,
    sizes: Ptr,
    maps: i32,
    charmaps: Ptr,
    generic: [Ptr; 2],
    bbox: [i64; 4],
    metrics: [i16; 8],
    glyph: *mut Slot,
}
#[repr(C)]
struct Slot {
    lib: Ptr,
    face: Ptr,
    next: Ptr,
    index: u32,
    generic: [Ptr; 2],
    metrics: [i64; 8],
    advance: [i64; 4],
    format: u32,
    bitmap: Mask,
    left: i32,
    top: i32,
}
#[repr(C)]
struct Mask {
    rows: u32,
    width: u32,
    pitch: i32,
    data: *const u8,
    levels: u16,
    mode: u8,
    pal_mode: u8,
    palette: Ptr,
}

extern "C" {
    fn dlopen(name: *const c_char, flags: i32) -> Ptr;
    fn dlsym(lib: Ptr, name: *const c_char) -> Ptr;
    fn dlclose(lib: Ptr) -> i32;
}
struct Library(Ptr);
impl Library {
    unsafe fn get<T: Copy>(&self, name: &CStr) -> Option<T> {
        let p = dlsym(self.0, name.as_ptr());
        if p.is_null() || std::mem::size_of::<T>() != std::mem::size_of::<Ptr>() {
            return None;
        }
        Some(std::mem::transmute_copy(&p))
    }
}
impl Drop for Library {
    fn drop(&mut self) {
        unsafe {
            dlclose(self.0);
        }
    }
}

struct Glyph {
    advance: i32,
    left: i32,
    top: i32,
    w: i32,
    h: i32,
    bbox: [i32; 4],
    bytes: Box<[u8]>,
}

pub struct Font {
    _lib: Library,
    ft: Ptr,
    face: *mut Face,
    done_face: unsafe extern "C" fn(*mut Face) -> i32,
    done_ft: unsafe extern "C" fn(Ptr) -> i32,
    set_size: unsafe extern "C" fn(*mut Face, u32, u32) -> i32,
    load: unsafe extern "C" fn(*mut Face, u64, i32) -> i32,
    get_glyph: unsafe extern "C" fn(*mut Slot, *mut Ptr) -> i32,
    bbox: unsafe extern "C" fn(Ptr, u32, *mut i64),
    free_glyph: unsafe extern "C" fn(Ptr),
    render: unsafe extern "C" fn(*mut Slot, u32) -> i32,
    active: i32,
    // Glyph coverage only. The label itself lives in the requesting page.
    cache: HashMap<(char, i32), (Rc<Glyph>, u64)>,
    used: usize,
    tick: u64,
    atlas: HashMap<i32, (i32, i32)>,
}
impl Drop for Font {
    fn drop(&mut self) {
        unsafe {
            if !self.face.is_null() {
                (self.done_face)(self.face);
            }
            if !self.ft.is_null() {
                (self.done_ft)(self.ft);
            }
        }
    }
}

impl Font {
    pub fn new() -> Option<Self> {
        if std::mem::size_of::<Ptr>() != 8 {
            return None;
        }
        // Resolve every symbol before acquiring any resources besides lib.
        unsafe {
            let so = dlopen(c"libfreetype.so.6".as_ptr(), 2);
            if so.is_null() {
                return None;
            }
            let lib = Library(so);
            let init: unsafe extern "C" fn(*mut Ptr) -> i32 = lib.get(c"FT_Init_FreeType")?;
            let open: unsafe extern "C" fn(Ptr, *const c_char, i64, *mut *mut Face) -> i32 =
                lib.get(c"FT_New_Face")?;
            let mut f = Self {
                done_face: lib.get(c"FT_Done_Face")?,
                done_ft: lib.get(c"FT_Done_FreeType")?,
                set_size: lib.get(c"FT_Set_Pixel_Sizes")?,
                load: lib.get(c"FT_Load_Char")?,
                get_glyph: lib.get(c"FT_Get_Glyph")?,
                bbox: lib.get(c"FT_Glyph_Get_CBox")?,
                free_glyph: lib.get(c"FT_Done_Glyph")?,
                render: lib.get(c"FT_Render_Glyph")?,
                _lib: lib,
                face: ptr::null_mut(),
                ft: ptr::null_mut(),
                active: 0,
                cache: HashMap::new(),
                used: 0,
                tick: 0,
                atlas: HashMap::new(),
            };
            let mut ft = ptr::null_mut();
            if init(&mut ft) != 0 || ft.is_null() {
                return None;
            }
            f.ft = ft;
            let mut face = ptr::null_mut();
            if open(ft, PATH.as_ptr(), 0, &mut face) != 0 || face.is_null() {
                return None;
            }
            f.face = face;
            // The stock CID font has no legacy 'kern' table. If replaced by
            // a font with pair kerning, delegate layout to the compatibility path.
            if (*face).glyph.is_null() || (*face).info[2] & (1 << 6) != 0 {
                return None;
            }
            Some(f)
        }
    }

    pub fn clear(&mut self) {
        self.cache.clear();
        self.used = 0;
        self.atlas.clear();
    }

    fn raster(&mut self, ch: char, size: i32) -> Option<Glyph> {
        unsafe {
            if self.active != size {
                self.active = 0;
                if (self.set_size)(self.face, 0, size as u32) != 0 {
                    return None;
                }
                self.active = size;
            }
            if (self.load)(self.face, ch as u64, 0) != 0 {
                return None;
            }
            let slot = (*self.face).glyph;
            let mut outline = ptr::null_mut();
            if (self.get_glyph)(slot, &mut outline) != 0 || outline.is_null() {
                return None;
            }
            let mut bounds = [0_i64; 4];
            (self.bbox)(outline, 3, bounds.as_mut_ptr()); // FT_GLYPH_BBOX_PIXELS
            (self.free_glyph)(outline);
            if (self.render)(slot, 0) != 0 {
                return None;
            } // FT_RENDER_MODE_NORMAL
            let slot = &*slot;
            let m = &slot.bitmap;
            if !(0..=16384).contains(&slot.metrics[4])
                || !(-256..=256).contains(&slot.left)
                || !(-256..=256).contains(&slot.top)
                || bounds.iter().any(|n| !(-256..=256).contains(n))
                || m.rows > 192
                || m.width > 192
                || !(0..=512).contains(&m.pitch)
                || (m.rows * m.width != 0
                    && (m.data.is_null() || m.mode != 2 || m.pitch < m.width as i32))
            {
                return None;
            }
            let mut bytes = Vec::with_capacity((m.rows * m.width) as usize);
            if m.width > 0 {
                for y in 0..m.rows as usize {
                    let row = m.data.add(y * m.pitch as usize);
                    bytes.extend_from_slice(std::slice::from_raw_parts(row, m.width as usize));
                }
            }
            Some(Glyph {
                left: slot.left,
                top: slot.top,
                w: m.width as i32,
                h: m.rows as i32,
                advance: ((slot.metrics[4] + 32) >> 6) as i32,
                bbox: bounds.map(|n| n as i32),
                bytes: bytes.into_boxed_slice(),
            })
        }
    }

    fn glyph(&mut self, ch: char, size: i32) -> Option<Rc<Glyph>> {
        self.tick = self.tick.wrapping_add(1);
        if let Some((glyph, tick)) = self.cache.get_mut(&(ch, size)) {
            *tick = self.tick;
            return Some(Rc::clone(glyph));
        }
        let glyph = Rc::new(self.raster(ch, size)?);
        while self.cache.len() >= MAX_GLYPHS || self.used + glyph.bytes.len() > MAX_BYTES {
            let oldest = *self.cache.iter().min_by_key(|(_, (_, stamp))| *stamp)?.0;
            self.used -= self.cache.remove(&oldest)?.0.bytes.len();
        }
        self.used += glyph.bytes.len();
        self.cache
            .insert((ch, size), (Rc::clone(&glyph), self.tick));
        Some(glyph)
    }

    fn number_bounds(&mut self, size: i32) -> Option<(i32, i32)> {
        if let Some(&b) = self.atlas.get(&size) {
            return Some(b);
        }
        let (mut top, mut bottom) = (0, 0);
        for ch in NUMERIC.chars() {
            let g = self.glyph(ch, size)?;
            top = top.max(g.bbox[3]);
            bottom = bottom.min(g.bbox[1]);
        }
        self.atlas.insert(size, (top, bottom));
        Some((top, bottom))
    }

    /// Return an owned 8-bit alpha mask. Unsupported dimensions and font
    /// errors leave the host free to delegate this one label to the SDK.
    pub fn label(&mut self, text: &str, width: i32, size: i32) -> Option<(i32, i32, Vec<u8>)> {
        if !(1..=1280).contains(&width) || !(6..=96).contains(&size) {
            return None;
        }
        let mut run = Vec::with_capacity(text.len().min(144));
        let mut numeric = matches!(text.as_bytes().first(), Some(b'0'..=b'9' | b'-' | b'+'));
        let mut pen = 0;
        for (i, ch) in text.chars().take(144).enumerate() {
            numeric &= i < 20 && NUMERIC.contains(ch);
            let g = self.glyph(ch, size)?;
            pen += g.advance;
            run.push(g);
            // Non-negative advances make further glyphs irrelevant to clipping.
            if pen > width {
                break;
            }
        }
        if numeric && pen <= width {
            let (top, bottom) = self.number_bounds(size)?;
            return compose(&run, Some((top, bottom)));
        }
        if pen > width || bounds(&run).0 > width {
            let dots = self.glyph('…', size)?;
            while !run.is_empty() && pen + dots.advance > width {
                pen -= run.pop()?.advance;
            }
            run.push(dots);
        }
        compose(&run, None)
    }
}

// The logical box includes the pen's advance, even for trailing blanks.
// The bitmap origin can differ from the outline control box by a pixel.
fn bounds(run: &[Rc<Glyph>]) -> (i32, i32, i32, i32) {
    let (mut pen, mut left, mut right, mut top, mut bottom) = (0, 0, 0, 0, 0);
    let (mut ink_left, mut ink_top) = (0, 0);
    for g in run {
        left = left.min(pen + g.bbox[0]);
        right = right.max(pen + g.bbox[2]);
        top = top.max(g.bbox[3]);
        bottom = bottom.min(g.bbox[1]);
        ink_left = ink_left.min(pen + g.left);
        ink_top = ink_top.max(g.top);
        pen += g.advance;
        right = right.max(pen);
    }
    (right - left, top - bottom, -ink_left, ink_top)
}

fn compose(run: &[Rc<Glyph>], numeric: Option<(i32, i32)>) -> Option<(i32, i32, Vec<u8>)> {
    let (w, h, mut pen, baseline) = if let Some((top, bottom)) = numeric {
        (run.iter().map(|g| g.advance).sum(), top - bottom, 0, top)
    } else {
        bounds(run)
    };
    if !(0..=1280).contains(&w) || !(0..=256).contains(&h) {
        return None;
    }
    let mut image = vec![0u8; (w * h) as usize];
    for g in run {
        let x = pen + g.left;
        let y = baseline - g.top;
        let (lo, hi) = if numeric.is_some() {
            (0.max(-g.left), g.w.min(g.advance - g.left))
        } else {
            (0.max(-x), g.w.min(w - x))
        };
        pen += g.advance;
        if lo >= hi {
            continue;
        }
        for row in 0.max(-y)..g.h.min(h - y) {
            let a = ((y + row) * w + x + lo) as usize;
            let b = (row * g.w + lo) as usize;
            let n = (hi - lo) as usize;
            let dst = &mut image[a..a + n];
            for (d, s) in dst.iter_mut().zip(&g.bytes[b..b + n]) {
                // Alpha-over with the same 8-bit rounding as a grayscale mask.
                *d = (u32::from(*s) + (u32::from(*d) * (255 - u32::from(*s)) + 127) / 255) as u8;
            }
        }
    }
    Some((w, h, image))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn lp64_public_freetype_fields() {
        assert_eq!(std::mem::offset_of!(Face, glyph), 152);
        assert_eq!(std::mem::offset_of!(Slot, bitmap), 152);
        assert_eq!(std::mem::offset_of!(Slot, left), 192);
        assert_eq!(std::mem::size_of::<Mask>(), 40);
    }

    #[test]
    fn bounded_font_and_fallback() {
        let mut font = Font::new().expect("paired board font");
        for size in [0, -1, 5, 97, i32::MAX] {
            assert!(font.label("字号", 64, size).is_none());
        }
        for width in [0, -1, 1281, i32::MAX] {
            assert!(font.label("宽度", width, 24).is_none());
        }
        assert_eq!(font.label("", 100, 16), Some((0, 0, vec![])));
        assert_eq!(font.label(" ", 100, 16), Some((4, 0, vec![])));
        assert_eq!(font.label("网络连接", 5, 19), font.label("…", 90, 19));
        assert_eq!(font.label("123456789.0", 40, 19), font.label("1…", 40, 19));
    }

    #[test]
    fn stable_numeric_baseline() {
        let mut font = Font::new().expect("paired board font");
        for s in ["0", "9", "3", "4", "7"] {
            let (w, h, raw) = font.label(s, 20, 16).unwrap();
            assert_eq!((w, h), (9, 16));
            assert_eq!(raw.len(), 144);
            assert!(raw.iter().any(|&v| v > 0));
        }
        let (w, h, _) = font.label("192.0.2.1", 256, 19).unwrap();
        assert_eq!((w, h), (81, 19));
        let (w, h, _) = font.label("123 MiB 可用", 184, 16).unwrap();
        assert_eq!((w, h), (95, 16));
    }

    #[test]
    fn bounded_cache_and_page_reset() {
        let mut f = Font::new().expect("paired board font");
        let reference = f.label("测试 T9 · 结束", 300, 22).unwrap();
        for ch in (0x4e00..0x5120).filter_map(char::from_u32) {
            let _ = f.glyph(ch, 36).unwrap();
            assert!(f.used <= MAX_BYTES);
            assert!(f.cache.len() <= MAX_GLYPHS);
        }
        assert_eq!(reference, f.label("测试 T9 · 结束", 300, 22).unwrap());
        f.clear();
        assert_eq!(f.used, 0);
        assert!(f.cache.is_empty() && f.atlas.is_empty());
        assert_eq!(reference, f.label("测试 T9 · 结束", 300, 22).unwrap());
    }

    #[test]
    fn independent_faces_survive_repeated_open_close() {
        let s = "松果 CAM · 状态";
        let mut retained = Font::new().unwrap();
        let previous = retained.label(s, 220, 22).unwrap();
        for i in 0..40 {
            let mut child = Font::new().unwrap();
            assert_ne!(child.ft, retained.ft);
            assert_ne!(child.face, retained.face);
            assert!(child.label(s, 328, 14 + i % 19).is_some());
            drop(child);
            retained.clear();
            assert_eq!(previous, retained.label(s, 220, 22).unwrap());
        }
    }
}
