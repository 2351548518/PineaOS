use core::ptr::copy_nonoverlapping as copy;

const W: usize = 640;
const H: usize = 480;
const ROW: usize = W * 3;
const SIZE: usize = ROW * H;
const HEADER: usize = ROW * 122;
const GRID_ROWS: usize = 387 - 122;
const ICONS: usize = W * GRID_ROWS * 4;
const WALL: usize = ROW * GRID_ROWS;
const CORNER: usize = 32;

#[cfg(all(target_arch = "aarch64", target_os = "linux", not(test)))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    // No unwinding over a C ABI. Invalid parameters return before any dereference.
    unsafe { core::arch::asm!("brk #0", options(noreturn)) }
}

#[no_mangle]
pub extern "C" fn pinea_blit_version() -> u32 {
    1
}

fn buffers(a: *const u8, b: *const u8, out: *mut u8, len: usize) -> bool {
    len == SIZE
        && !a.is_null()
        && !b.is_null()
        && !out.is_null()
        && (a as usize).abs_diff(out as usize) >= SIZE
        && (b as usize).abs_diff(out as usize) >= SIZE
}

/// # Safety
/// src points to len readable RGB888 bytes and out to len distinct writable bytes.
/// This is also the inverse operation. The compositor treats all channels equally,
/// so BGR animations can swap both inputs once, outside the per-frame loop.
#[no_mangle]
pub unsafe extern "C" fn pinea_rgb_to_bgr(src: *const u8, out: *mut u8, len: usize) -> i32 {
    if !buffers(src, src, out, len) {
        return -1;
    }
    // 307200 pixels is a multiple of 32. ld3 deinterleaves each RGB triplet
    // into three vectors. Reuse the blue vector as the first st3 register.
    // LLVM otherwise lowers vld3q_u8 to six TBL shuffles per 16 pixels here.
    #[cfg(target_arch = "aarch64")]
    {
        const _: () = assert!((W * H) % 32 == 0);
        core::arch::asm!(
            "2:",
            "ld3 {{v0.16b, v1.16b, v2.16b}}, [{src}], #48",
            "ld3 {{v16.16b, v17.16b, v18.16b}}, [{src}], #48",
            "subs {count}, {count}, #1",
            "mov v3.16b, v1.16b",
            "mov v4.16b, v0.16b",
            "mov v19.16b, v17.16b",
            "mov v20.16b, v16.16b",
            "st3 {{v2.16b, v3.16b, v4.16b}}, [{out}], #48",
            "st3 {{v18.16b, v19.16b, v20.16b}}, [{out}], #48",
            "b.ne 2b",
            src = inout(reg) src => _,
            out = inout(reg) out => _,
            count = inout(reg) (W * H / 32) => _,
            out("v0") _, out("v1") _, out("v2") _, out("v3") _, out("v4") _,
            out("v16") _, out("v17") _, out("v18") _, out("v19") _, out("v20") _,
            options(nostack),
        );
    }
    #[cfg(not(target_arch = "aarch64"))]
    for i in 0..W * H {
        let src = src.add(3 * i);
        let dst = out.add(3 * i);
        *dst = *src.add(2);
        *dst.add(1) = *src.add(1);
        *dst.add(2) = *src;
    }
    0
}

/// # Safety
/// src points to src_len readable packed RGBA8888 bytes; out to len separate
/// writable RGB888 bytes. Discard alpha without blending or premultiplying.
#[no_mangle]
pub unsafe extern "C" fn pinea_rgba_to_rgb(
    src: *const u8,
    out: *mut u8,
    len: usize,
    src_len: usize,
) -> i32 {
    let input = src as usize;
    let output = out as usize;
    if src_len != W * H * 4
        || !buffers(src, src, out, len)
        || (input < output && output - input < src_len)
    {
        return -1;
    }
    #[cfg(target_arch = "aarch64")]
    {
        const _: () = assert!((W * H) % 32 == 0);
        // Two independent groups of 16 pixels. The alpha registers never
        // reach memory again. No scalar cleanup or temporary planes needed.
        core::arch::asm!(
            "2:",
            "ld4 {{v0.16b, v1.16b, v2.16b, v3.16b}}, [{src}], #64",
            "ld4 {{v4.16b, v5.16b, v6.16b, v7.16b}}, [{src}], #64",
            "subs {count}, {count}, #1",
            "st3 {{v0.16b, v1.16b, v2.16b}}, [{out}], #48",
            "st3 {{v4.16b, v5.16b, v6.16b}}, [{out}], #48",
            "b.ne 2b",
            src = inout(reg) src => _,
            out = inout(reg) out => _,
            count = inout(reg) (W * H / 32) => _,
            out("v0") _, out("v1") _, out("v2") _, out("v3") _,
            out("v4") _, out("v5") _, out("v6") _, out("v7") _,
            options(nostack),
        );
    }
    #[cfg(not(target_arch = "aarch64"))]
    for i in 0..W * H {
        copy(src.add(4 * i), out.add(3 * i), 3);
    }
    0
}

#[inline(always)]
fn mix(a: u8, b: u8, alpha: f32) -> u8 {
    // Pillow blends in single precision and truncates towards zero.
    (a as f32 + alpha * (b as f32 - a as f32)) as u8
}

/// # Safety
/// a and b each point to len readable bytes, out to len distinct writable bytes.
/// corners points to 32 readable bytes outside out, one inset per corner scanline.
#[no_mangle]
pub unsafe extern "C" fn pinea_returning(
    a: *const u8,
    b: *const u8,
    out: *mut u8,
    len: usize,
    left: usize,
    top: usize,
    width: usize,
    height: usize,
    corners: *const u8,
    alpha: f32,
) -> i32 {
    if !buffers(a, b, out, len)
        || corners.is_null()
        || width == 0
        || width > W
        || height == 0
        || height > H
        || left > W - width
        || top > H - height
        || !(0.0..=1.0).contains(&alpha)
    {
        return -1;
    }
    if alpha == 1.0 {
        copy(b, out, SIZE);
        return 0;
    }
    // Pillow NEAREST steps from the first pixel centre using f64 addition.
    // Accumulation order matters at half-pixel ties.
    let mut columns = [0u16; W];
    let dx = W as f64 / width as f64;
    let dy = H as f64 / height as f64;
    let mut sx = dx * 0.5;
    for col in &mut columns[..width] {
        *col = (3 * sx as usize) as u16;
        sx += dx;
    }
    let mut sy = dy * 0.5;
    copy(b, out, top * ROW);
    for y in 0..height {
        let edge = y.min(height - 1 - y);
        let cut = if edge < CORNER {
            (*corners.add(edge) as usize).min(width / 2)
        } else {
            0
        };
        let row = (top + y) * ROW;
        let begin = (left + cut) * 3;
        let end = (left + width - cut) * 3;
        copy(b.add(row), out.add(row), begin);
        copy(b.add(row + end), out.add(row + end), ROW - end);
        let src = a.add(sy as usize * ROW);
        sy += dy;
        let mut dst = out.add(row + begin);
        let span = &columns[cut..width - cut];
        if alpha == 0.0 {
            for &offset in span {
                copy(src.add(offset as usize), dst, 3);
                dst = dst.add(3);
            }
        } else {
            let mut bg = b.add(row + begin);
            for &offset in span {
                let pixel = src.add(offset as usize);
                for k in 0..3 {
                    *dst.add(k) = mix(*pixel.add(k), *bg.add(k), alpha);
                }
                dst = dst.add(3);
                bg = bg.add(3);
            }
        }
    }
    let tail = (top + height) * ROW;
    copy(b.add(tail), out.add(tail), SIZE - tail);
    0
}

/// # Safety
/// a and b each point to len readable bytes, out to len distinct writable bytes.
#[no_mangle]
pub unsafe extern "C" fn pinea_paging(
    a: *const u8,
    b: *const u8,
    out: *mut u8,
    len: usize,
    shift: usize,
    next: u32,
    new_chrome: u32,
    alpha: f32,
) -> i32 {
    let header = if new_chrome != 0 { b } else { a };
    paging(a, b, out, len, shift, next, new_chrome, alpha, header)
}

/// # Safety
/// As for pinea_paging. header points to 122 complete rows of packed pixels
/// in display order. It may share a source frame but must never overlap out.
#[no_mangle]
pub unsafe extern "C" fn pinea_paging_header(
    a: *const u8,
    b: *const u8,
    out: *mut u8,
    len: usize,
    shift: usize,
    next: u32,
    new_chrome: u32,
    alpha: f32,
    header: *const u8,
    header_len: usize,
) -> i32 {
    let dst = out as usize;
    let src = header as usize;
    if header.is_null()
        || header_len != HEADER
        || (src <= dst && dst - src < HEADER)
        || (src > dst && src - dst < SIZE)
    {
        return -1;
    }
    paging(a, b, out, len, shift, next, new_chrome, alpha, header)
}

unsafe fn paging(
    a: *const u8,
    b: *const u8,
    out: *mut u8,
    len: usize,
    shift: usize,
    next: u32,
    new_chrome: u32,
    alpha: f32,
    header: *const u8,
) -> i32 {
    if !buffers(a, b, out, len) || shift > W || !(0.0..=1.0).contains(&alpha) {
        return -1;
    }
    let chrome = if new_chrome != 0 { b } else { a };
    // The mascot, speech bubble and clock do not move with the app grid.
    // Write them straight into the output, even on the two endpoint frames.
    copy(header, out, HEADER);
    if (shift == 0 && new_chrome == 0 && alpha == 0.0)
        || (shift == W && new_chrome != 0 && alpha == 1.0)
    {
        copy(chrome.add(HEADER), out.add(HEADER), SIZE - HEADER);
        return 0;
    }
    let (left, right, offset) = if next != 0 {
        (a, b, shift * 3)
    } else {
        (b, a, (W - shift) * 3)
    };
    for y in 122..387 {
        let row = y * ROW;
        copy(left.add(row + offset), out.add(row), ROW - offset);
        copy(right.add(row), out.add(row + ROW - offset), offset);
    }
    dock(a, b, chrome, out, alpha);
    0
}

unsafe fn dock(a: *const u8, b: *const u8, chrome: *const u8, out: *mut u8, alpha: f32) {
    // Most of the dock is identical between pages. Copy it in one contiguous
    // run, then blend only the short spans containing arrows or position dots.
    // Compare the source bytes, not fixed UI coordinates, so themes and other
    // full-frame callers still produce the exact original blend.
    copy(chrome.add(387 * ROW), out.add(387 * ROW), SIZE - 387 * ROW);
    const BLOCK: usize = 128;
    const _: () = assert!(ROW % BLOCK == 0);
    for i in (397 * ROW..474 * ROW).step_by(BLOCK) {
        let x = core::slice::from_raw_parts(a.add(i), BLOCK);
        let y = core::slice::from_raw_parts(b.add(i), BLOCK);
        if x != y {
            for j in 0..BLOCK {
                *out.add(i + j) = mix(x[j], y[j], alpha);
            }
        }
    }
}

#[inline]
fn separate(src: *const u8, n: usize, out: *mut u8) -> bool {
    let src = src as usize;
    let dst = out as usize;
    src != 0
        && if src <= dst {
            dst - src >= n
        } else {
            src - dst >= SIZE
        }
}

#[cfg(target_arch = "aarch64")]
#[inline(always)]
unsafe fn over16(icons: *const u8, wall: *const u8, out: *mut u8) {
    use core::arch::aarch64::*;
    // Each vector holds one colour for 16 pixels. The multiply-accumulator
    // stays within 255². Two rounded shifts give the exact Pillow /255.
    let fg = vld4q_u8(icons);
    let alpha = fg.3;
    // Transparent gutters occupy most of a page. Don't unpack RGB or
    // multiply pixels where a whole vector belongs to just one layer.
    if vmaxvq_u8(alpha) == 0 {
        copy(wall, out, 48);
        return;
    }
    if vminvq_u8(alpha) == 255 {
        vst3q_u8(out, uint8x16x3_t(fg.0, fg.1, fg.2));
        return;
    }
    let bg = vld3q_u8(wall);
    let inverse = vmvnq_u8(alpha);
    let blend = |f, b| {
        let lo = vmull_u8(vget_low_u8(f), vget_low_u8(alpha));
        let hi = vmull_high_u8(f, alpha);
        let lo = vmlal_u8(lo, vget_low_u8(b), vget_low_u8(inverse));
        let hi = vmlal_high_u8(hi, b, inverse);
        let x = vraddhn_u16(lo, vrshrq_n_u16::<8>(lo));
        vraddhn_high_u16(x, hi, vrshrq_n_u16::<8>(hi))
    };
    vst3q_u8(
        out,
        uint8x16x3_t(blend(fg.0, bg.0), blend(fg.1, bg.1), blend(fg.2, bg.2)),
    );
}

#[inline]
unsafe fn over(mut icons: *const u8, mut wall: *const u8, mut out: *mut u8, mut count: usize) {
    #[cfg(target_arch = "aarch64")]
    if count >= 16 {
        while count > 16 {
            over16(icons, wall, out);
            icons = icons.add(64);
            wall = wall.add(48);
            out = out.add(48);
            count -= 16;
        }
        // Align the last vector to the end of the span. Its first lanes can
        // safely repeat earlier pixels because all inputs remain immutable.
        let back = 16 - count;
        over16(icons.sub(back * 4), wall.sub(back * 3), out.sub(back * 3));
        return;
    }
    while count > 0 {
        let alpha = *icons.add(3) as u16;
        for channel in 0..3 {
            let f = *icons.add(channel) as u16;
            let b = *wall.add(channel) as u16;
            let n = f * alpha + b * (255 - alpha) + 128;
            *out.add(channel) = ((n + (n >> 8)) >> 8) as u8;
        }
        icons = icons.add(4);
        wall = wall.add(3);
        out = out.add(3);
        count -= 1;
    }
}

/// # Safety
/// a, b point to complete opaque desktop pages. header is null with length
/// zero or 122 RGB rows. old_grid, new_grid are straight-alpha RGBA grids
/// in old/new order, and wall is a fixed RGB grid. All input buffers must
/// remain readable for their declared lengths, disjoint from writable out.
#[no_mangle]
pub unsafe extern "C" fn pinea_paging_layers(
    a: *const u8,
    b: *const u8,
    out: *mut u8,
    len: usize,
    shift: usize,
    next: u32,
    new_chrome: u32,
    alpha: f32,
    header: *const u8,
    header_len: usize,
    old_grid: *const u8,
    new_grid: *const u8,
    grid_len: usize,
    wall: *const u8,
    wall_len: usize,
) -> i32 {
    if !buffers(a, b, out, len)
        || shift > W
        || !(0.0..=1.0).contains(&alpha)
        || grid_len != ICONS
        || wall_len != WALL
        || !separate(wall, WALL, out)
        || !separate(old_grid, ICONS, out)
        || !separate(new_grid, ICONS, out)
    {
        return -1;
    }
    let chrome = if new_chrome != 0 { b } else { a };
    if header.is_null() && header_len == 0 {
        copy(chrome, out, HEADER);
    } else if header_len == HEADER && separate(header, HEADER, out) {
        copy(header, out, HEADER);
    } else {
        return -1;
    }
    if (shift == 0 && new_chrome == 0 && alpha == 0.0)
        || (shift == W && new_chrome != 0 && alpha == 1.0)
    {
        copy(chrome.add(HEADER), out.add(HEADER), SIZE - HEADER);
        return 0;
    }
    // Shift only the foreground read positions. Each wallpaper pixel keeps
    // its original panel coordinate even when the icon span crosses a seam.
    let (left, right, offset) = if next != 0 {
        (old_grid, new_grid, shift)
    } else {
        (new_grid, old_grid, W - shift)
    };
    let cut = (W - offset) * 3;
    for row in 0..GRID_ROWS {
        let src = row * W * 4;
        let bg = wall.add(row * ROW);
        let dst = out.add(HEADER + row * ROW);
        over(left.add(src + offset * 4), bg, dst, W - offset);
        over(right.add(src), bg.add(cut), dst.add(cut), offset);
    }
    dock(a, b, chrome, out, alpha);
    0
}

/// Pixel geometry from motion.opening. Signed positions allow partially visible cards.
#[repr(C)]
pub struct Opening {
    x: i32,
    y: i32,
    cx: i32,
    cy: i32,
    hw: i32,
    hh: i32,
    side: i32,
    icon_y: i32,
    dy: i32,
    flags: u32,
    tint: f64,
    dots: f32,
    reveal: f32,
}

impl Opening {
    fn valid(&self) -> bool {
        (0..640).contains(&self.x)
            && (0..480).contains(&self.y)
            && (0..640).contains(&self.cx)
            && (0..496).contains(&self.cy)
            && (71..=300).contains(&self.hw)
            && (62..=139).contains(&self.hh)
            && (64..=92).contains(&self.side)
            && (-83..496).contains(&self.icon_y)
            && (0..=10).contains(&self.dy)
            && self.flags <= 3
            && (0.0..=1.0).contains(&self.tint)
            && (0.0..=1.0).contains(&self.dots)
            && (0.0..=1.0).contains(&self.reveal)
    }
}

#[inline]
unsafe fn fill(row: *mut u8, x0: i32, x1: i32, rgb: [u8; 3]) {
    let left = x0.max(0);
    let right = x1.min(W as i32);
    if left >= right {
        return;
    }
    let start = row.add(left as usize * 3);
    let count = (right - left) as usize;
    if rgb == [255; 3] {
        core::ptr::write_bytes(start, 255, count * 3);
    } else {
        for i in 0..count {
            copy(rgb.as_ptr(), start.add(i * 3), 3);
        }
    }
}

unsafe fn opening_background(a: *const u8, b: *const u8, out: *mut u8, g: &Opening) {
    if g.tint >= 1.0 {
        copy(b, out, SIZE);
        return;
    }
    let base = b.add(370 * ROW + 318 * 3);
    let color = [*base, *base.add(1), *base.add(2)];
    if g.tint <= 0.0 {
        copy(a, out, SIZE);
    } else {
        copy(a, out, 122 * ROW);
        // Crossfade only the greeting and clock. Sample row 67 to extend the
        // sky where the stationary loading card would otherwise bleed through.
        for (l, t, r, bottom) in [(0, 10, 236, 104), (551, 17, 622, 86)] {
            for y in t..bottom {
                let source = b.add(y.min(67) * ROW);
                for i in l * 3..r * 3 {
                    let idx = y * ROW + i;
                    *out.add(idx) = mix(*a.add(idx), *source.add(i), g.tint as f32);
                }
            }
        }
        // Match Python's round-to-even in the three 256-entry fade tables.
        let mut lut = [[0u8; 256]; 3];
        for (channel, table) in lut.iter_mut().enumerate() {
            for (i, entry) in table.iter_mut().enumerate() {
                let value = i as f64 + (color[channel] as f64 - i as f64) * g.tint;
                let floor = value as u8;
                let frac = value - floor as f64;
                *entry = floor + u8::from(frac > 0.5 || (frac == 0.5 && floor & 1 != 0));
            }
        }
        // The opaque centre of the opening card is painted immediately
        // below. Avoid reading or tinting it. Leave its rounded edge and
        // the loading-indicator rows fully initialized for compositing.
        let span = |start: usize, end: usize| {
            for pixel in start..end {
                let i = pixel * 3;
                *out.add(i) = lut[0][*a.add(i) as usize];
                *out.add(i + 1) = lut[1][*a.add(i + 1) as usize];
                *out.add(i + 2) = lut[2][*a.add(i + 2) as usize];
            }
        };
        let (left, right, top, end) = if g.flags & 2 != 0 {
            (40, 600, 122, 324)
        } else {
            (
                (g.cx - g.hw + 24).max(0) as usize,
                (g.cx + g.hw - 24).min(W as i32) as usize,
                (g.cy - g.hh).clamp(122, 389) as usize,
                (g.cy + g.hh + 1).clamp(122, 389) as usize,
            )
        };
        let mut start = HEADER / 3;
        for y in top..end {
            span(start, y * W + left);
            start = y * W + right;
        }
        span(start, SIZE / 3);
        if g.dots > 0.0 {
            for y in 389..430 {
                for i in y * ROW + 273 * 3..y * ROW + 367 * 3 {
                    *out.add(i) = mix(*out.add(i), *b.add(i), g.dots);
                }
            }
        }
    }
    if g.flags & 1 != 0 {
        for y in (g.y - 46).max(0)..(g.y + 82).min(H as i32) {
            fill(out.add(y as usize * ROW), g.x - 71, g.x + 72, color);
        }
    }
}

unsafe fn opening_card(out: *mut u8, g: &Opening) {
    if g.flags & 2 != 0 {
        for y in 83..324 {
            core::ptr::write_bytes(out.add(y * ROW + 40 * 3), 255, 560 * 3);
        }
        return;
    }
    // Scanline insets for a Pillow radius-25 shadow and a radius-24 card
    // with a one-pixel outline. The two dark spans merge at the bottom.
    const SHADOW: [i32; 25] = [
        21, 17, 15, 13, 11, 10, 9, 8, 7, 6, 5, 4, 4, 3, 3, 2, 2, 1, 1, 1, 1, 0, 0, 0, 0,
    ];
    const OUTER: [i32; 25] = [
        20, 16, 14, 12, 11, 9, 8, 7, 6, 5, 5, 4, 3, 3, 2, 2, 1, 1, 1, 1, 0, 0, 0, 0, 0,
    ];
    const INNER: [i32; 25] = [
        0, 20, 16, 14, 12, 11, 9, 8, 7, 6, 6, 5, 4, 4, 3, 3, 2, 2, 2, 2, 1, 1, 1, 1, 1,
    ];
    const BORDER: [u8; 3] = [203, 220, 224];
    let (l, r) = (g.cx - g.hw, g.cx + g.hw + 1);
    let (top, bottom) = (g.cy - g.hh, g.cy + g.hh);
    for y in top.max(0)..(bottom + 4).min(H as i32) {
        let row = out.add(y as usize * ROW);
        let edge = (y - top).min(bottom - y).min(24);
        let shadow = (y - top - 3).min(bottom + 3 - y).min(24);
        let outer = if edge < 0 { 26 } else { OUTER[edge as usize] };
        let shade = if shadow < 0 {
            26
        } else {
            SHADOW[shadow as usize]
        };
        let cut = outer.min(shade);
        if edge <= 0 {
            fill(row, l + cut, r - cut, BORDER);
        } else {
            let inner = INNER[edge as usize];
            fill(row, l + cut, l + inner, BORDER);
            fill(row, l + inner, r - inner, [255; 3]);
            fill(row, r - inner, r - cut, BORDER);
        }
    }
}

unsafe fn opening_contents(b: *const u8, out: *mut u8, g: &Opening) {
    let left = g.cx - g.side / 2;
    let top = g.icon_y - g.side / 2;
    let step = 76.0 / g.side as f64;
    let mut sample = step * 0.5;
    let mut offsets = [0usize; 92];
    for i in &mut offsets[..g.side as usize] {
        *i = sample as usize;
        sample += step;
    }
    let x0 = (-left).max(0) as usize;
    let x1 = g.side.min(W as i32 - left) as usize;
    for (y, &sy) in offsets[..g.side as usize].iter().enumerate() {
        let row = top + y as i32;
        if !(0..480).contains(&row) {
            continue;
        }
        let src = b.add((88 + sy) * ROW + 282 * 3);
        let mut dst = out.add(row as usize * ROW + (left + x0 as i32) as usize * 3);
        for &sx in &offsets[x0..x1] {
            copy(src.add(sx * 3), dst, 3);
            dst = dst.add(3);
        }
    }
    if g.reveal <= 0.0 {
        return;
    }
    let lo = (g.cx - g.hw + 24).max(40);
    let hi = (g.cx + g.hw - 24).min(600);
    let start = (g.icon_y + g.side / 2 + 2 - g.dy).max(179);
    let end = (g.cy + g.hh - 16 - g.dy).min(323);
    if hi <= lo || end <= start {
        return;
    }
    let mut words = [0u8; 256];
    if g.reveal < 1.0 {
        for (k, v) in words.iter_mut().enumerate() {
            *v = mix(255, k as u8, g.reveal);
        }
    }
    let bytes = (hi - lo) as usize * 3;
    for y in start..end {
        let src = b.add(y as usize * ROW + lo as usize * 3);
        let dst = out.add((y + g.dy) as usize * ROW + lo as usize * 3);
        if g.reveal >= 1.0 {
            copy(src, dst, bytes);
        } else {
            for i in 0..bytes {
                *dst.add(i) = words[*src.add(i) as usize];
            }
        }
    }
}

/// # Safety
/// a and b point to len readable bytes, out to len distinct writable bytes.
/// geometry points to one aligned, readable Opening outside the output buffer.
#[no_mangle]
pub unsafe extern "C" fn pinea_opening(
    a: *const u8,
    b: *const u8,
    out: *mut u8,
    len: usize,
    geometry: *const Opening,
) -> i32 {
    if !buffers(a, b, out, len) || geometry.is_null() || !(*geometry).valid() {
        return -1;
    }
    opening_background(a, b, out, &*geometry);
    opening_card(out, &*geometry);
    opening_contents(b, out, &*geometry);
    0
}
