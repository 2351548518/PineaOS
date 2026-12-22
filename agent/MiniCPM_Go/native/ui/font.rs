//! FreeType's public LP64 ABI. No Python callbacks or glyph atlas on disk.
use std::{cell::RefCell, collections::HashMap, ffi::c_void};
use crate::{canvas::Bitmap, Dyn};
type Ptr = *mut c_void;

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
struct Glyph {
    left: i32,
    top: i32,
    w: i32,
    h: i32,
    advance: i32,
    bytes: Vec<u8>,
}
struct Font {
    face: *mut Face,
    size: unsafe extern "C" fn(*mut Face, u32, u32) -> i32,
    load: unsafe extern "C" fn(*mut Face, u64, i32) -> i32,
    cache: HashMap<(char, i32), Glyph>,
    mask: Vec<u8>,
}
thread_local! {static FONT:RefCell<Option<Font>>=const{RefCell::new(None)};}

pub fn init() -> Option<()> {
    // These process-lifetime handles belong to the UI thread alone. exec()
    // replaces the process for compatibility pages, so no face crosses it.
    unsafe {
        let api = Dyn::open(c"libfreetype.so.6")?;
        let init: unsafe extern "C" fn(*mut Ptr) -> i32 = api.get(c"FT_Init_FreeType")?;
        let new: unsafe extern "C" fn(Ptr, *const i8, i64, *mut *mut Face) -> i32 =
            api.get(c"FT_New_Face")?;
        let mut ft = std::ptr::null_mut();
        let mut face = std::ptr::null_mut();
        if init(&mut ft) != 0
            || new(
                ft,
                c"/maixapp/share/font/SourceHanSansCN-Regular.otf"
                    .as_ptr()
                    .cast(),
                0,
                &mut face,
            ) != 0
            || face.is_null()
            || (*face).glyph.is_null()
        {
            return None;
        }
        let mut f = Font {
            face,
            size: api.get(c"FT_Set_Pixel_Sizes")?,
            load: api.get(c"FT_Load_Char")?,
            cache: HashMap::new(),
            mask: Vec::new(),
        };
        f.glyph('松', 20)?;
        FONT.with(|cell| *cell.borrow_mut() = Some(f));
        Some(())
    }
}
impl Font {
    fn glyph(&mut self, ch: char, size: i32) -> Option<&Glyph> {
        let key = (ch, size);
        if !self.cache.contains_key(&key) {
            let glyph = unsafe {
                if (self.size)(self.face, 0, size as u32) != 0
                    || (self.load)(self.face, ch as u64, 4) != 0
                {
                    return None;
                }
                let slot = &*(*self.face).glyph;
                let m = &slot.bitmap;
                if m.rows > 80
                    || m.width > 80
                    || !(0..=160).contains(&m.pitch)
                    || (m.rows * m.width > 0
                        && (m.data.is_null() || m.mode != 2 || m.pitch < m.width as i32))
                {
                    return None;
                }
                let mut bytes = Vec::with_capacity((m.rows * m.width) as usize);
                if m.width > 0 {
                    for y in 0..m.rows as usize {
                        bytes.extend_from_slice(std::slice::from_raw_parts(
                            m.data.add(y * m.pitch as usize),
                            m.width as usize,
                        ));
                    }
                }
                Glyph {
                    left: slot.left,
                    top: slot.top,
                    w: m.width as i32,
                    h: m.rows as i32,
                    advance: ((slot.advance[2] + 32) >> 6).clamp(1, 80) as i32,
                    bytes,
                }
            };
            if self.cache.len() >= 384 {
                self.cache.clear()
            }
            self.cache.insert(key, glyph);
        }
        self.cache.get(&key)
    }
    fn draw(&mut self, s: &str, w: i32, size: i32) -> Option<Bitmap> {
        let h = size + 10;
        let mut x = 0;
        let mut buf = std::mem::take(&mut self.mask);
        buf.resize((w * h) as usize, 0);
        buf.fill(0);
        for ch in s.chars().take(640) {
            let Some(g) = self.glyph(if ch.is_control() { ' ' } else { ch }, size) else {
                continue;
            };
            if x + g.advance > w {
                break;
            }
            let left = x + g.left;
            let top = (h + size * 3 / 4) / 2 - g.top;
            for y in 0.max(-top)..g.h.min(h - top) {
                let lo = 0.max(-left);
                let hi = g.w.min(w - left);
                if hi <= lo {
                    continue;
                }
                let a = ((y + top) * w + left + lo) as usize;
                let b = (y * g.w + lo) as usize;
                let n = (hi - lo) as usize;
                buf[a..a + n].copy_from_slice(&g.bytes[b..b + n]);
            }
            x += g.advance;
        }
        for row in 1..h as usize {
            let from = row * w as usize;
            buf.copy_within(from..from + x as usize, row * x as usize);
        }
        self.mask = buf;
        Some(Bitmap {
            data: self.mask.as_ptr(),
            len: (x * h) as usize,
            w: x,
            h,
        })
    }
}
pub extern "C" fn raster(
    kind: i32,
    ptr: *const u8,
    len: usize,
    w: i32,
    h: i32,
    out: *mut Bitmap,
) -> i32 {
    if kind != 0
        || ptr.is_null()
        || out.is_null()
        || !(1..=640).contains(&w)
        || !(8..=48).contains(&h)
    {
        return 0;
    }
    let Ok(text) = std::str::from_utf8(unsafe { std::slice::from_raw_parts(ptr, len) }) else {
        return 0;
    };
    FONT.with(|slot| {
        if let Some(b) = slot.borrow_mut().as_mut().and_then(|f| f.draw(text, w, h)) {
            unsafe { *out = b };
            1
        } else {
            0
        }
    })
}
