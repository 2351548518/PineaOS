//! In-process app library, ARM64 Linux. The host retains ownership of touch,
//! Maix camera/IMU drivers, the display and all device permission checks.
pub use pinea_input::{hid_keys, ime};
pub use pinea_media::vision;
pub use pinea_ui::{Action, Canvas, Event, Raster, AMBER, BG, CARD, DIM, MINT, TEXT};

#[macro_export]
macro_rules! application {
    ($page:ty,$id:expr,$ctor:expr) => {
        pub struct PdSession {
            page: $page,
            canvas: Canvas,
            answer: Vec<u8>,
        }
        impl PdSession {
            fn new(name: &str) -> Option<Self> {
                if name != $id {
                    return None;
                }
                let page: $page = $ctor;
                Some(Self {
                    page,
                    canvas: Canvas::new(),
                    answer: Vec::with_capacity(256),
                })
            }
            fn dispatch(&mut self, e: &Event) -> Action {
                self.page.event(e)
            }
            fn draw(&mut self, f: Option<Raster>) {
                let c = &mut self.canvas;
                c.raster = f;
                c.clear();
                self.page.draw(c);
                c.rect(263, 471, 114, 5, 2, "#BBD2D9");
                c.raster = None;
            }
        }
        #[no_mangle]
        pub extern "C" fn pd_abi() -> u32 {
            16
        }

        unsafe fn string<'a>(data: *const u8, len: usize) -> Option<&'a str> {
            if len == 0 {
                return Some("");
            }
            if data.is_null() || len > 262144 {
                return None;
            }
            std::str::from_utf8(std::slice::from_raw_parts(data, len)).ok()
        }
        #[no_mangle]
        pub unsafe extern "C" fn pd_start(p: *const u8, n: usize) -> *mut PdSession {
            std::panic::catch_unwind(|| {
                string(p, n)
                    .and_then(PdSession::new)
                    .map(|s| Box::into_raw(Box::new(s)))
                    .unwrap_or(std::ptr::null_mut())
            })
            .unwrap_or(std::ptr::null_mut())
        }
        #[no_mangle]
        pub unsafe extern "C" fn pd_event(
            s: *mut PdSession,
            op: i32,
            x: i32,
            y: i32,
            dx: i32,
            dy: i32,
            t: u64,
            p: *const u8,
            n: usize,
            out: *mut *const u8,
        ) -> isize {
            if s.is_null() || out.is_null() {
                return -1;
            }
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                let s = &mut *s;
                let e = match op {
                    0 => Event::Tick(t),
                    1 => Event::Tap(x, y),
                    2 => Event::Hold(x, y),
                    3 => Event::Swipe(x, y, dx, dy),
                    4 => Event::Back,
                    5 => match string(p, n).and_then(|v| v.split_once('\n')) {
                        Some((key, val)) => Event::Data(key.to_owned(), val.to_owned()),
                        None => return -1,
                    },
                    _ => return -1,
                };
                let a = s.dispatch(&e);
                s.answer.clear();
                let mut put = |text: &str| s.answer.extend_from_slice(text.as_bytes());
                match a {
                    Action::None => {}
                    Action::Redraw => put("redraw"),
                    Action::Home => put("home"),
                    Action::Open(name) => {
                        put("open\n");
                        put(&name)
                    }
                    Action::Request(k, v) => {
                        put("request\n");
                        put(&k);
                        put("\n");
                        put(&v)
                    }
                }
                *out = s.answer.as_ptr();
                s.answer.len() as isize
            }))
            .unwrap_or(-1)
        }
        #[no_mangle]
        pub unsafe extern "C" fn pd_frame(s: *mut PdSession, f: Option<Raster>) -> *const u8 {
            if s.is_null() {
                return std::ptr::null();
            }
            std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                (*s).draw(f);
                (*s).canvas.pixels.as_ptr()
            }))
            .unwrap_or(std::ptr::null())
        }
        #[no_mangle]
        pub unsafe extern "C" fn pd_watch51(s: *mut PdSession, enabled: i32) {
            if !s.is_null() {
                (*s).canvas.watch(enabled == 1);
            }
        }
        // Borrowed until the next frame/watch/close, used only after presentation.
        #[no_mangle]
        pub unsafe extern "C" fn pd_tree51(s: *mut PdSession, out: *mut *const u8) -> usize {
            if s.is_null() || out.is_null() {
                return 0;
            }
            let text = (*s).canvas.snapshot();
            *out = text.as_ptr();
            text.len()
        }
        #[no_mangle]
        pub unsafe extern "C" fn pd_mask52(
            s: *const PdSession,
            bits: u64,
            dest: *mut u8,
            len: usize,
        ) -> i32 {
            if s.is_null() || dest.is_null() || len != 640 * 480 * 3 {
                return 0;
            }
            // Caller owns a disjoint RGB destination. No second draw or adapter call.
            (*s).canvas
                .masked(bits, std::slice::from_raw_parts_mut(dest, len)) as i32
        }
        #[no_mangle]
        pub unsafe extern "C" fn pd_close(s: *mut PdSession) {
            if !s.is_null() {
                drop(Box::from_raw(s));
            }
        }

        #[cfg(test)]
        mod identity {
            #[test]
            fn reject_wrong_application() {
                assert!(super::PdSession::new("../invalid").is_none());
            }
        }
    };
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn opt_in_tree() {
        let mut c = Canvas::new();
        c.header("性能测试", "历史");
        assert_eq!(c.snapshot(), "");
        c.watch(true);
        c.clear();
        c.header("性能测试", "历史");
        c.button(20, 400, 200, 60, "切换模式", true);
        c.text(0, 0, "secret", 18, TEXT, 500);
        assert!(c.snapshot().contains("button 120 430 1 切换模式"));
        assert!(!c.snapshot().contains("secret"));
        c.clear();
        assert_eq!(c.snapshot(), "");
        c.watch(false);
    }
    #[test]
    fn frame_guard() {
        let mut c = Canvas::new();
        c.clear();
        c.rect(-60, -20, 220, 160, 100, AMBER);
        c.circle(639, 479, 60, MINT);
        c.line(-1, 200, 777, 520, 5, MINT);
        assert_eq!(c.pixels.len(), 640 * 480 * 3);
    }
}
