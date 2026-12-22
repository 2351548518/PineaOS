// Immutable app content -> optional header -> pet -> status capsule.
// A patch is a stream of (LE byte offset, LE byte count, opaque bytes).
// Coordinates are frame-relative except for the pet's movable origin.
use super::{copy, HEADER, SIZE};
const RGBA: usize = 640 * 480 * 4;
const MAX_PATCH: usize = 65536;

#[inline]
fn disjoint(input: *const u8, n: usize, out: *mut u8, len: usize) -> bool {
    if n == 0 {
        return true;
    }
    if input.is_null() {
        return false;
    }
    let (src, dst) = (input as usize, out as usize);
    if src <= dst {
        dst - src >= n
    } else {
        src - dst >= len
    }
}

#[inline]
unsafe fn apply(mut p: *const u8, mut n: usize, out: *mut u8, len: usize) -> bool {
    // The caller publishes only a successful frame. Truncated records and
    // out-of-range offsets can never write past the private output buffer.
    while n >= 8 {
        let i = u32::from_le((p as *const u32).read_unaligned()) as usize;
        let run = u32::from_le((p.add(4) as *const u32).read_unaligned()) as usize;
        if i > len || run == 0 || run > n - 8 || run > len - i {
            return false;
        }
        copy(p.add(8), out.add(i), run);
        p = p.add(8 + run);
        n -= 8 + run;
    }
    n == 0
}

/// # Safety
/// `src` and `out` are distinct len-byte RGB888 or RGBA8888 surfaces.
/// Any non-empty layer points to its declared readable bytes, disjoint
/// from `out`. On error the caller must discard the uncommitted frame.
#[no_mangle]
pub unsafe extern "C" fn pinea_compose_ui(
    src: *const u8,
    out: *mut u8,
    len: usize,
    header: *const u8,
    header_len: usize,
    pet: *const u8,
    pet_len: usize,
    origin: usize,
    bar: *const u8,
    bar_len: usize,
) -> i32 {
    if out.is_null()
        || (len != SIZE && len != RGBA)
        || origin > len
        || !(header_len == 0 || (len == SIZE && header_len == HEADER))
        || pet_len > MAX_PATCH
        || bar_len > MAX_PATCH
        || !disjoint(src, len, out, len)
        || !disjoint(header, header_len, out, len)
        || !disjoint(pet, pet_len, out, len)
        || !disjoint(bar, bar_len, out, len)
    {
        return -1;
    }
    if header_len != 0 {
        copy(header, out, header_len)
    }
    copy(src.add(header_len), out.add(header_len), len - header_len);
    if !apply(pet, pet_len, out.add(origin), len - origin) || !apply(bar, bar_len, out, len) {
        return -2;
    }
    0
}

#[cfg(test)]
mod test {
    use super::*;
    fn patch(at: u32, b: &[u8]) -> Vec<u8> {
        let mut p = at.to_le_bytes().to_vec();
        p.extend_from_slice(&(b.len() as u32).to_le_bytes());
        p.extend_from_slice(b);
        p
    }

    #[test]
    fn compositing_respects_layer_order() {
        for len in [SIZE, RGBA] {
            let src = vec![7; len];
            let mut out = vec![0; len];
            let head = vec![12; if len == SIZE { HEADER } else { 0 }];
            let mut pet = patch(3, &[1, 2, 3]);
            pet.extend(patch((len - 13) as u32, &[4, 5, 6]));
            let bar = patch(14, &[9, 8]);
            assert_eq!(
                unsafe {
                    pinea_compose_ui(
                        src.as_ptr(),
                        out.as_mut_ptr(),
                        len,
                        head.as_ptr(),
                        head.len(),
                        pet.as_ptr(),
                        pet.len(),
                        10,
                        bar.as_ptr(),
                        bar.len(),
                    )
                },
                0
            );
            let mut expected = src.clone();
            expected[..head.len()].copy_from_slice(&head);
            expected[13..16].copy_from_slice(&[1, 9, 8]);
            expected[len - 3..].copy_from_slice(&[4, 5, 6]);
            assert_eq!(expected, out);
            assert!(src.iter().all(|v| *v == 7));
        }
    }

    #[test]
    fn malformed_runs_and_aliases_rejected() {
        let src = vec![1; SIZE];
        let mut dst = vec![42; SIZE + 2];
        let out = unsafe { dst.as_mut_ptr().add(1) };
        let null = core::ptr::null();
        for p in [
            vec![0; 7],
            patch(0, &[]),
            patch(u32::MAX, &[1]),
            patch(4, &[0, 1]),
            patch(0, &[1, 2, 3, 4])[..9].to_vec(),
        ] {
            assert_eq!(
                unsafe {
                    pinea_compose_ui(
                        src.as_ptr(),
                        out,
                        SIZE,
                        null,
                        0,
                        p.as_ptr(),
                        p.len(),
                        SIZE - 5,
                        null,
                        0,
                    )
                },
                -2
            );
        }
        assert_eq!(
            unsafe { pinea_compose_ui(out, out, SIZE, null, 0, null, 0, 0, null, 0) },
            -1
        );
        assert_eq!(
            unsafe { pinea_compose_ui(src.as_ptr(), out, SIZE, null, HEADER, null, 0, 0, null, 0) },
            -1
        );
        assert_eq!(
            unsafe { pinea_compose_ui(src.as_ptr(), out, SIZE, null, 0, null, 0, 0, out, 1) },
            -1
        );
        assert_eq!(
            unsafe {
                pinea_compose_ui(
                    src.as_ptr(),
                    out,
                    SIZE,
                    null,
                    0,
                    null,
                    0,
                    usize::MAX,
                    null,
                    0,
                )
            },
            -1
        );
        assert_eq!((dst[0], dst[SIZE + 1]), (42, 42));
    }
}
