//! ABI 16 modules stay loaded until the last renderer and page reference are gone.
use crate::{ph_open, Handle, Methods, Window};
use std::ffi::{c_char, CStr, CString};
use std::path::Path;
use std::ptr::null_mut;

extern "C" {
    fn dlopen(path: *const c_char, flags: i32) -> Handle;
    fn dlsym(module: Handle, symbol: *const c_char) -> Handle;
    fn dlclose(module: Handle) -> i32;
}

pub(crate) struct Module(Handle);

impl Drop for Module {
    fn drop(&mut self) {
        unsafe {
            dlclose(self.0);
        }
    }
}

impl Module {
    unsafe fn symbol<T: Copy>(&self, key: &CStr) -> Option<T> {
        let ptr = dlsym(self.0, key.as_ptr());
        if ptr.is_null() || std::mem::size_of::<T>() != std::mem::size_of::<Handle>() {
            return None;
        }
        Some(std::mem::transmute_copy(&ptr))
    }

    unsafe fn methods(&self) -> Option<Methods> {
        let abi: unsafe extern "C" fn() -> u32 = self.symbol(c"pd_abi")?;
        if abi() != 16 {
            return None;
        }
        Some(Methods {
            start: self.symbol(c"pd_start")?,
            event: self.symbol(c"pd_event")?,
            frame: self.symbol(c"pd_frame")?,
            close: self.symbol(c"pd_close")?,
            label: self.symbol(c"pd_settings_label"),
            idle: self.symbol(c"pd_settings_idle"),
        })
    }
}

fn valid(id: &[u8]) -> bool {
    (1..=100).contains(&id.len())
        && id
            .iter()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'_')
}

/// The caller supplies a verified, immutable SDK release; all paths are local to it.
pub(crate) unsafe fn open(root: &Path, id: &[u8]) -> Option<Box<Window>> {
    if !valid(id) || !root.is_absolute() {
        return None;
    }
    let path = root.join(std::str::from_utf8(id).ok()?).join("libapp.so");
    let file = CString::new(path.as_os_str().as_encoded_bytes()).ok()?;
    let handle = dlopen(file.as_ptr(), 2); // RTLD_NOW | RTLD_LOCAL
    if handle.is_null() {
        return None;
    }
    let library = Module(handle);
    let methods = library.methods()?;
    let mut app = null_mut();
    let ptr = ph_open(&methods, id.as_ptr(), id.len(), &mut app);
    if ptr.is_null() {
        return None;
    }
    let mut window = Box::from_raw(ptr);
    window.library = Some(library);
    Some(window)
}

/// # Safety
/// The path is a valid NUL-terminated trusted release root, the ID has n bytes,
/// and out points to two writable, non-overlapping slots. Both returned handles
/// are borrowed. All consumers must finish before calling ph_close once.
#[no_mangle]
pub unsafe extern "C" fn ph_load(
    root: *const c_char,
    name: *const u8,
    n: usize,
    out: *mut [Handle; 2],
) -> *mut Window {
    let Some(out) = out.as_mut() else {
        return null_mut();
    };
    *out = [null_mut(); 2];
    if root.is_null() || name.is_null() || !(1..=100).contains(&n) {
        return null_mut();
    }
    let Ok(folder) = CStr::from_ptr(root).to_str() else {
        return null_mut();
    };
    let Some(window) = open(Path::new(folder), std::slice::from_raw_parts(name, n)) else {
        return null_mut();
    };
    *out = [window.app, window.library.as_ref().unwrap().0];
    Box::into_raw(window)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_one_component() {
        assert!(valid(b"map_omni_cam2"));
        for input in ["", "../../camera", "a/b", "/", "a\0b", "A", "观", "a.b"] {
            assert!(!valid(input.as_bytes()));
        }
        assert!(!valid(&[b'a'; 101]));
    }
    #[test]
    fn missing_module_clears_both_outputs() {
        let mut out = [1usize as Handle; 2];
        let w = unsafe { ph_load(c"/missing".as_ptr(), b"sdk".as_ptr(), 3, &mut out) };
        assert!(w.is_null());
        assert_eq!(out, [null_mut(); 2]);
    }
}
