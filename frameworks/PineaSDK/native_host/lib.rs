//! ARM64 shared window host for existing PineaSDK 16 page libraries.
//!
//! The loader owns the dynamic libraries and calls on a single UI thread.
//! Each handle is exclusive. The SDK's control tree may borrow the raw app
//! handle between calls. No frame, reply or callback may outlive the page.
mod input;
mod loader;
#[cfg(studio_client)]
mod studio;
#[cfg(studio_client)]
fn main() -> std::io::Result<()> {
    studio::run()
}
mod renderer;
mod font;
#[path = "../../../desktop/PineaDesk/native/shell_gestures.rs"]
mod shell;

use std::ffi::c_void;
use std::ptr::{null, null_mut};
use renderer::{Bitmap, Renderer};
type Handle = *mut c_void;
type Start = unsafe extern "C" fn(*const u8, usize) -> Handle;
type Event = unsafe extern "C" fn(
    Handle,
    i32,
    i32,
    i32,
    i32,
    i32,
    u64,
    *const u8,
    usize,
    *mut *const u8,
) -> isize;
type Raster = unsafe extern "C" fn(i32, *const u8, usize, i32, i32, *mut Bitmap) -> i32;
type Frame = unsafe extern "C" fn(Handle, Raster) -> *const u8;
type Close = unsafe extern "C" fn(Handle);
type Label = unsafe extern "C" fn(*const u8, usize, i32, i32, *mut Bitmap, *mut u8, usize) -> i32;
type Idle = unsafe extern "C" fn(Handle) -> u32;

#[derive(Clone, Copy)]
#[repr(C)]
pub struct Methods {
    start: Start,
    event: Event,
    frame: Frame,
    close: Close,
    label: Option<Label>,
    idle: Option<Idle>,
}
pub struct Window {
    app: Handle,
    methods: Methods,
    render: Renderer,
    pointer: input::Pointer,
    drag: bool,
    settings: bool,
    camera: bool,
    photos: bool,
    imu: bool,
    library: Option<loader::Module>,
}
impl Drop for Window {
    fn drop(&mut self) {
        unsafe {
            (self.methods.close)(self.app);
        }
    }
}
#[no_mangle]
pub extern "C" fn ph_abi() -> u32 {
    59
}

#[no_mangle]
pub unsafe extern "C" fn ph_open(
    m: *const Methods,
    name: *const u8,
    n: usize,
    out: *mut Handle,
) -> *mut Window {
    if m.is_null() || name.is_null() || n == 0 || n > 100 || out.is_null() {
        return null_mut();
    }
    let Ok(s) = std::str::from_utf8(std::slice::from_raw_parts(name, n)) else {
        return null_mut();
    };
    let methods = *m;
    let app = (methods.start)(name, n);
    if app.is_null() {
        return null_mut();
    }
    out.write(app);
    Box::into_raw(Box::new(Window {
        app,
        methods,
        pointer: Default::default(),
        render: Renderer::new(methods.label, matches!(s, "ocr" | "scan_qrcode")),
        settings: s == "settings",
        camera: s == "camera",
        photos: s == "photos",
        imu: s == "imu_ahrs",
        library: None,
        drag: matches!(s, "mouse" | "self_learn_tracker"),
    }))
}

#[no_mangle]
pub unsafe extern "C" fn ph_close(w: *mut Window) {
    if !w.is_null() {
        drop(Box::from_raw(w));
    }
}

#[no_mangle]
pub unsafe extern "C" fn ph_frame(
    w: *mut Window,
    fallback: Raster,
    trace: i32,
    stats: *mut [u64; 4],
) -> *const u8 {
    let Some(w) = w.as_mut() else { return null() };
    let p = renderer::draw(&mut w.render, w.app, w.methods.frame, fallback, trace != 0);
    if !stats.is_null() {
        stats.write(w.render.counts);
    }
    p
}

// Flags are intentionally additive. A periodic read cannot clear a frame
// requested earlier in the same turn. Only device requests cross to Python.
const DRAW: i32 = 1;
const HOME: i32 = 2;
const PHOTOS: i32 = 4;
const DEVICE: i32 = 8;
const RESET_LIGHT: i32 = 16;
#[repr(C)]
pub struct Reply {
    data: *const u8,
    len: usize,
}

#[no_mangle]
pub unsafe extern "C" fn ph_event(
    w: *mut Window,
    op: i32,
    x: i32,
    y: i32,
    dx: i32,
    dy: i32,
    ms: u64,
    data: *const u8,
    n: usize,
    out: *mut Reply,
) -> i32 {
    let Some(w) = w.as_mut() else { return -1 };
    if out.is_null() || n > 262144 || (n > 0 && data.is_null()) {
        return -1;
    }
    let mut p = null();
    let size = (w.methods.event)(w.app, op, x, y, dx, dy, ms, data, n, &mut p);
    if size == 0 {
        return 0;
    }
    if size < 0 || size > 262144 || p.is_null() {
        return -1;
    }
    let bytes = std::slice::from_raw_parts(p, size as usize);
    match bytes {
        b"redraw" => {
            DRAW | if w.settings && matches!(op, 1 | 4) {
                RESET_LIGHT
            } else {
                0
            }
        }
        b"home" => DRAW | HOME,
        b"open\nphotos" if w.camera => DRAW | PHOTOS,
        _ => {
            let Some(rest) = bytes.strip_prefix(b"request\n") else {
                return -1;
            };
            if !rest.contains(&b'\n') {
                return -1;
            }
            out.write(Reply {
                data: rest.as_ptr(),
                len: rest.len(),
            });
            DEVICE
                | if w.settings && op == 0 && rest.starts_with(b"settings\n") {
                    0
                } else {
                    DRAW
                }
        }
    }
}

#[no_mangle]
pub unsafe extern "C" fn ph_contact(
    w: *mut Window,
    x: i32,
    y: i32,
    state: i32,
    edge: i32,
    us: u64,
    out: *mut [i32; 4],
) -> i32 {
    let (Some(w), Some(out)) = (w.as_mut(), out.as_mut()) else {
        return -1;
    };
    w.pointer.update((x, y), state, edge, w.drag, us, out)
}

// Shared deadlines in milliseconds. Keep the compositor's fd wakeup
// contract and don't apply deep idle to camera, HID, or modal paths.
#[no_mangle]
pub unsafe extern "C" fn ph_wait(w: *mut Window, flags: u32) -> i32 {
    let Some(w) = w.as_ref() else { return 14 };
    let down = flags & 1 != 0;
    if flags & 2 != 0 {
        // managed / independent SDK client
        if w.imu {
            5
        } else if flags & 4 != 0 {
            0
        } else if down || flags & 8 != 0 {
            6
        } else {
            15
        }
    } else if down || w.photos {
        14
    } else if w.settings && flags & 16 != 0 && w.methods.idle.is_some_and(|f| f(w.app) == 1) {
        90
    } else {
        70
    }
}
