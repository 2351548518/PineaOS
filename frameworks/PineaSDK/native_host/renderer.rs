//! The ABI 16 raster callback has no user data. Bind a synchronous paint
//! context for this thread and restore it even if the renderer unwinds.
use crate::{font::Font, Frame, Label, Raster, Handle};
use std::cell::Cell;
use std::collections::VecDeque;
use std::ptr::null_mut;

#[repr(C)]
#[derive(Default, Clone, Copy)]
pub struct Bitmap {
    pub data: *const u8,
    pub len: usize,
    pub w: i32,
    pub h: i32,
}
struct Entry {
    key: String,
    width: i32,
    size: i32,
    desc: Bitmap,
    // Byte ownership follows descriptor movement. Read-only baked labels
    // point into the loaded Rust app library instead.
    owner: Vec<u8>,
}
struct Cache {
    bytes: usize,
    entries: VecDeque<Entry>,
}
impl Cache {
    fn find(&mut self, s: &str, w: i32, h: i32) -> Option<Bitmap> {
        let i = self
            .entries
            .iter()
            .position(|e| e.width == w && e.size == h && e.key == s)?;
        let entry = self.entries.remove(i)?;
        let b = entry.desc;
        self.entries.push_front(entry);
        Some(b)
    }
    fn add(&mut self, entry: Entry) {
        self.bytes += entry.owner.capacity();
        self.entries.push_front(entry);
        while self.entries.len() > 96 || (self.bytes > 256 * 1024 && self.entries.len() > 1) {
            let e = self.entries.pop_back().unwrap();
            self.bytes -= e.owner.capacity();
        }
    }
}
pub struct Renderer {
    label: Option<Label>,
    font: Option<Font>,
    tried: bool,
    sensitive: bool,
    cache: Cache,
    hold: Vec<u8>,
    pub counts: [u64; 4],
}
impl Renderer {
    pub fn new(label: Option<Label>, sensitive: bool) -> Self {
        Self {
            label,
            font: None,
            tried: false,
            sensitive,
            cache: Cache {
                bytes: 0,
                entries: VecDeque::new(),
            },
            hold: Vec::new(),
            counts: [0; 4],
        }
    }
    fn glyphs(&mut self, text: &str, w: i32, h: i32) -> Option<Bitmap> {
        let cache = !self.sensitive && text.len() <= 512;
        if cache {
            if let Some(b) = self.cache.find(text, w, h) {
                self.counts[0] += 1;
                return Some(b);
            }
        }
        let mut owner = Vec::new();
        let mut out = Bitmap::default();
        if let Some(f) = self.label {
            if matches!((w, h), (184, 16) | (256, 19) | (136, 26) | (117, 22))
                && matches!(text.as_bytes().first(), Some(b'-' | b'0'..=b'9'))
            {
                owner.resize((w * h) as usize, 0);
            }
            let scratch = if owner.is_empty() {
                null_mut()
            } else {
                owner.as_mut_ptr()
            };
            let result = unsafe {
                f(
                    text.as_ptr(),
                    text.len(),
                    w,
                    h,
                    &mut out,
                    scratch,
                    owner.len(),
                )
            };
            if result == 1 || (result == 2 && out.data == scratch && out.len <= owner.len()) {
                self.counts[1] += 1;
            } else {
                out = Bitmap::default();
            }
        }
        if out.data.is_null() {
            if !self.tried {
                self.tried = true;
                self.font = Font::new();
            }
            let (width, height, raw) = self.font.as_mut()?.label(text, w, h)?;
            owner = raw;
            out = Bitmap {
                data: owner.as_ptr(),
                len: owner.len(),
                w: width,
                h: height,
            };
            self.counts[2] += 1;
        }
        if cache {
            self.cache.add(Entry {
                key: text.into(),
                width: w,
                size: h,
                desc: out,
                owner,
            });
        } else {
            self.hold = owner;
        }
        Some(out)
    }
}
struct Context {
    renderer: *mut Renderer,
    fallback: Raster,
    trace: bool,
}
thread_local! {static ACTIVE: Cell<*mut Context> = const {Cell::new(null_mut())};}
struct Reset(*mut Context);
impl Drop for Reset {
    fn drop(&mut self) {
        ACTIVE.with(|c| c.set(self.0));
    }
}

unsafe extern "C" fn raster(
    kind: i32,
    ptr: *const u8,
    n: usize,
    w: i32,
    h: i32,
    out: *mut Bitmap,
) -> i32 {
    let ctx = ACTIVE.with(Cell::get);
    if ctx.is_null() || ptr.is_null() || out.is_null() || n > 262144 {
        return 0;
    }
    // Python receives media, explicitly traced benchmark labels and any
    // unsupported glyphs. A device operation is never retried here.
    if kind == 0 && !(*ctx).trace {
        if let Ok(s) = std::str::from_utf8(std::slice::from_raw_parts(ptr, n)) {
            let b = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                (*(*ctx).renderer).glyphs(s, w, h)
            }));
            if let Ok(Some(b)) = b {
                out.write(b);
                return 1;
            }
        }
        (*(*ctx).renderer).counts[3] += 1;
    }
    ((*ctx).fallback)(kind, ptr, n, w, h, out)
}

pub unsafe fn draw(
    renderer: &mut Renderer,
    app: Handle,
    frame: Frame,
    fallback: Raster,
    trace: bool,
) -> *const u8 {
    let mut ctx = Context {
        renderer,
        fallback,
        trace,
    };
    let _reset = Reset(ACTIVE.with(|v| v.replace(&mut ctx)));
    let pixels = frame(app, raster);
    if renderer.sensitive {
        if let Some(f) = renderer.font.as_mut() {
            f.clear();
        }
        renderer.hold.clear();
    }
    pixels
}
