//! Optional SDK 16 extension. The desktop borrows immutable, file-backed
//! masks; unrecognised or dynamic text uses the normal per-session renderer.
#[path = "menu_masks.rs"]
mod atlas;

#[repr(C)]
pub struct Label {
    data: *const u8,
    len: usize,
    w: i32,
    h: i32,
}

// Assemble short numeric labels in a caller-owned per-page buffer. No
// measured value or address is stored in the library or cached globally.
fn number(text: &str, width: i32, size: i32) -> Option<(i32, i32, Vec<(i32, i32, &'static [u8])>)> {
    let (kind, part, unit) = match (width, size) {
        (184, 16) => (16, text.strip_suffix(" MiB 可用")?, " MiB 可用"),
        (256, 19) if text.starts_with('-') => (-19, text.strip_suffix(" dBm")?, " dBm"),
        (256, 19) if text.contains('.') => (19, text, ""),
        (136, 26) | (117, 22) => (size, text.strip_suffix('%')?, "%"),
        _ => return None,
    };
    if !part.is_ascii() || part.is_empty() || part.len() > 15 {
        return None;
    }
    let mut parts = Vec::with_capacity(part.len() + 1);
    for (i, c) in part.bytes().enumerate() {
        if !(c.is_ascii_digit()
            || (kind == 19 && c == b'.')
            || (kind == -19 && i == 0 && c == b'-'))
        {
            return None;
        }
        parts.push(atlas::lookup(&part[i..i + 1], -1, kind)?);
    }
    if !unit.is_empty() {
        parts.push(atlas::lookup(unit, -1, kind)?);
    }
    let w: i32 = parts.iter().map(|part| part.0).sum();
    let h = parts[0].1;
    (w <= width && parts.iter().all(|p| p.1 == h)).then_some((w, h, parts))
}

/// # Safety
/// The SDK passes a valid byte slice and writable, aligned output descriptor.
/// If supplied, scratch is disjoint and writable for capacity bytes.
/// Return 1 borrows library data, 2 borrows the caller's initialized buffer,
/// 0 requests the regular font renderer.
#[no_mangle]
pub unsafe extern "C" fn pd_settings_label(
    data: *const u8,
    n: usize,
    width: i32,
    size: i32,
    out: *mut Label,
    scratch: *mut u8,
    capacity: usize,
) -> i32 {
    if data.is_null() || out.is_null() || n == 0 || n > 96 || width <= 0 {
        return 0;
    }
    let Ok(text) = std::str::from_utf8(std::slice::from_raw_parts(data, n)) else {
        return 0;
    };
    if let Some((w, h, bytes)) = atlas::lookup(text, width, size) {
        out.write(Label {
            data: bytes.as_ptr(),
            len: bytes.len(),
            w,
            h,
        });
        return 1;
    }
    if scratch.is_null() {
        return 0;
    }
    let Some((w, h, parts)) = number(text, width, size) else {
        return 0;
    };
    let len = (w * h) as usize;
    if len > capacity {
        return 0;
    }
    let dst = std::slice::from_raw_parts_mut(scratch, len);
    let mut x = 0;
    for (pw, _, src) in parts {
        let pw = pw as usize;
        for (d, s) in dst.chunks_exact_mut(w as usize).zip(src.chunks_exact(pw)) {
            d[x..x + pw].copy_from_slice(s);
        }
        x += pw;
    }
    out.write(Label {
        data: scratch,
        len,
        w,
        h,
    });
    2
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_menu_label_and_dimensions_only() {
        let mut label = Label {
            data: std::ptr::null(),
            len: 0,
            w: 0,
            h: 0,
        };
        let mut find = |s: &[u8], width, height| unsafe {
            pd_settings_label(
                s.as_ptr(),
                s.len(),
                width,
                height,
                &mut label,
                std::ptr::null_mut(),
                0,
            )
        };
        assert_eq!(find(&[0xff], 184, 23), 0);
        assert_eq!(find("私有文本".as_bytes(), 184, 23), 0);
        assert_eq!(find("网络".as_bytes(), 184, 26), 0);
        assert_eq!(find("网络".as_bytes(), 160, 23), 0);
        assert_eq!(find("网络".as_bytes(), 184, 23), 1);
        assert_eq!(label.len, (label.w * label.h) as usize);
        assert!(!label.data.is_null());
    }

    #[test]
    fn meter_cannot_overrun_or_reuse_scratch() {
        let mut label = Label {
            data: std::ptr::null(),
            len: 0,
            w: 0,
            h: 0,
        };
        let mut buf = [255u8; 4096];
        let s = "234 MiB 可用";
        for (capacity, expected) in [(4, 0), (4096, 2)] {
            assert_eq!(
                unsafe {
                    pd_settings_label(
                        s.as_ptr(),
                        s.len(),
                        184,
                        16,
                        &mut label,
                        buf.as_mut_ptr(),
                        capacity,
                    )
                },
                expected
            );
            assert!(buf[label.len..].iter().all(|&v| v == 255));
        }
        assert_eq!(label.len, 95 * 16);
        assert!(number("-1 dBm", 256, 19).is_some());
        assert!(number("100%", 136, 26).is_some());
        assert!(number("127.0.0.1", 256, 19).is_some());
        assert!(number("abc%", 117, 22).is_none());
    }
}
