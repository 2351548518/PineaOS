//! Foreground plan validator and receipt cursor. No files, tasks, I/O or retries.
#![cfg_attr(not(test), no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

use core::{
    cell::UnsafeCell,
    ffi::c_void,
    ptr,
    sync::atomic::{AtomicBool, Ordering},
};

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    extern "C" {
        fn abort() -> !;
    }
    // The C boundary may not unwind. This is unreachable for malformed inputs.
    unsafe { abort() }
}

const MAX_STEPS: usize = 8;
const MAX_STEP: usize = b"brightness:100".len();
const MAX_BYTES: usize = MAX_STEPS * (MAX_STEP + 1) - 1;
const TIMEOUT: u64 = 35_000;

const CAMERA: u8 = 1;
const SNAP: u8 = 2;
const PHOTOS: u8 = 3;
const VIEW: u8 = 4;
const SETTINGS: u8 = 5;
const HOME: u8 = 6;
const PET: u8 = 7;
const READ: u8 = 8;
const BENCHMARK: u8 = 9;
const MODE: u8 = 101;
// 10..=100 stores the exact brightness requested.
const fn token(raw: &[u8]) -> u8 {
    match raw {
        b"camera" => CAMERA,
        b"snap" => SNAP,
        b"photos" => PHOTOS,
        b"view" => VIEW,
        b"settings" => SETTINGS,
        b"home" => HOME,
        b"pet" => PET,
        b"read" => READ,
        b"benchmark" => BENCHMARK,
        b"mode" => MODE,
        b"brightness:100" => 100,
        [b'b', b'r', b'i', b'g', b'h', b't', b'n', b'e', b's', b's', b':', a @ b'1'..=b'9', b @ b'0'..=b'9'] => {
            (*a - b'0') * 10 + (*b - b'0')
        }
        _ => 0,
    }
}

const ACTIVE: i32 = 0;
const DONE: i32 = 1;
const INVALID: i32 = -1;
const TIME: i32 = -2;
const ORDER: i32 = -3;
const REPEAT: i32 = -4;
const CANCEL: i32 = -5;
const CLOSED: i32 = -6;

#[derive(Copy, Clone)]
struct Plan {
    start: u64,
    last: u64,
    steps: [u8; MAX_STEPS],
    state: i32,
    count: u8,
    pos: u8,
    pending: bool,
}

impl Plan {
    const EMPTY: Self = Self {
        start: 0,
        last: 0,
        steps: [0; MAX_STEPS],
        state: ACTIVE,
        count: 0,
        pos: 0,
        pending: false,
    };

    const fn parse(raw: &[u8], now: u64) -> Option<Self> {
        if raw.len() > MAX_BYTES {
            return None;
        }
        let mut rest = raw;
        let mut out = Self {
            start: now,
            last: now,
            ..Self::EMPTY
        };
        let (mut shot, mut gallery, mut prev) = (false, false, 0);
        loop {
            if out.count as usize == MAX_STEPS {
                return None;
            }
            let mut n = 0;
            while n < rest.len() && rest[n] != b',' {
                n += 1;
            }
            let (part, tail) = rest.split_at(n);
            let step = token(part);
            if step == 0 || step == prev || (prev == PHOTOS && step != VIEW) {
                return None;
            }
            match step {
                SNAP => {
                    if shot || prev != CAMERA {
                        return None;
                    }
                    shot = true;
                }
                PHOTOS => {
                    if !shot || gallery {
                        return None;
                    }
                    gallery = true;
                }
                VIEW if prev != PHOTOS => return None,
                PET if prev != HOME => return None,
                READ if !matches!(prev, SETTINGS | CAMERA | HOME) => return None,
                MODE if prev != BENCHMARK => return None,
                10..=100 if prev != SETTINGS => return None,
                _ => (),
            }
            out.steps[out.count as usize] = step;
            out.count += 1;
            prev = step;
            if tail.is_empty() {
                break;
            }
            rest = tail.split_at(1).1;
        }
        if out.count < 2 || prev == PHOTOS {
            None
        } else {
            Some(out)
        }
    }

    const fn current(&self, offset: u32) -> i32 {
        if self.state != ACTIVE || offset >= (self.count - self.pos) as u32 {
            INVALID
        } else {
            self.pos as i32 + offset as i32
        }
    }

    const fn tick(&mut self, now: u64) -> i32 {
        if self.state == ACTIVE {
            if now < self.last || now - self.start > TIMEOUT {
                self.state = TIME;
            }
            self.last = now;
        }
        self.state
    }

    const fn begin(&mut self, now: u64) -> i32 {
        if self.tick(now) == DONE {
            return CLOSED;
        }
        if self.state != ACTIVE {
            return self.state;
        }
        if self.pending {
            self.state = REPEAT;
            return self.state;
        }
        self.pending = true;
        self.pos as i32
    }

    const fn ack(&mut self, step: u8, now: u64) -> i32 {
        if self.tick(now) == DONE {
            return CLOSED;
        }
        if self.state != ACTIVE {
            return self.state;
        }
        if step == 0 || self.steps[self.pos as usize] != step {
            self.state = ORDER;
            return self.state;
        }
        self.pos += 1;
        self.pending = false;
        if self.pos == self.count {
            self.state = DONE;
        }
        self.pos as i32
    }

    const fn cancel(&mut self) {
        if self.state == ACTIVE {
            self.state = CANCEL;
        }
    }
}

// Opaque numeric tickets. They are never dereferenced. A stale close cannot
// affect a later plan reusing that slot. No heap, no caller data kept alive.
const SLOTS: usize = 16;
struct Table {
    next: usize,
    entries: [(usize, Plan); SLOTS],
}
struct Shared(UnsafeCell<Table>);
// SAFETY: all reads and writes take LOCK. No foreign callbacks under the lock.
unsafe impl Sync for Shared {}
static PLANS: Shared = Shared(UnsafeCell::new(Table {
    next: 1,
    entries: [(0, Plan::EMPTY); SLOTS],
}));
static LOCK: AtomicBool = AtomicBool::new(false);

fn with_table<T>(f: impl FnOnce(&mut Table) -> T) -> T {
    while LOCK
        .compare_exchange_weak(false, true, Ordering::Acquire, Ordering::Relaxed)
        .is_err()
    {
        core::hint::spin_loop();
    }
    struct Guard;
    impl Drop for Guard {
        fn drop(&mut self) {
            LOCK.store(false, Ordering::Release);
        }
    }
    let _guard = Guard;
    // SAFETY: the guard enforces exclusive access until f returns.
    f(unsafe { &mut *PLANS.0.get() })
}

type Handle = *mut c_void;

fn with_plan(h: Handle, f: impl FnOnce(&mut Plan) -> i32) -> i32 {
    if h.is_null() {
        return INVALID;
    }
    with_table(|table| {
        for (ticket, p) in &mut table.entries {
            if *ticket == h as usize {
                return f(p);
            }
        }
        INVALID
    })
}

#[no_mangle]
pub extern "C" fn gh_abi() -> u32 {
    1
}

/// # Safety
/// For lengths 1..=119 a non-null pointer must be readable for len bytes
/// and the buffer must not be modified concurrently during this call.
#[no_mangle]
pub unsafe extern "C" fn gh_new(data: *const u8, len: usize, now: u64) -> Handle {
    if data.is_null() || len == 0 || len > MAX_BYTES {
        return ptr::null_mut();
    }
    // SAFETY: covered by the caller's bounded input contract.
    let Some(plan) = Plan::parse(unsafe { core::slice::from_raw_parts(data, len) }, now) else {
        return ptr::null_mut();
    };
    with_table(|table| {
        if table.next == 0 {
            return ptr::null_mut();
        }
        for entry in &mut table.entries {
            if entry.0 == 0 {
                *entry = (table.next, plan);
                table.next = table.next.wrapping_add(1);
                return entry.0 as Handle;
            }
        }
        ptr::null_mut()
    })
}

#[no_mangle]
pub extern "C" fn gh_current(h: Handle, offset: u32) -> i32 {
    with_plan(h, |p| p.current(offset))
}

#[no_mangle]
pub extern "C" fn gh_status(h: Handle, now: u64) -> i32 {
    with_plan(h, |p| p.tick(now))
}

#[no_mangle]
pub extern "C" fn gh_begin(h: Handle, now: u64) -> i32 {
    with_plan(h, |p| p.begin(now))
}

/// # Safety
/// For lengths 1..=14 a non-null pointer must be readable for len bytes
/// and the buffer must not be modified concurrently during this call.
#[no_mangle]
pub unsafe extern "C" fn gh_ack(h: Handle, data: *const u8, len: usize, now: u64) -> i32 {
    let step = if data.is_null() || len == 0 || len > MAX_STEP {
        0
    }
    // SAFETY: as in gh_new; an invalid name permanently stops this plan.
    else {
        token(unsafe { core::slice::from_raw_parts(data, len) })
    };
    with_plan(h, |p| p.ack(step, now))
}

#[no_mangle]
pub extern "C" fn gh_cancel(h: Handle) {
    with_plan(h, |p| {
        p.cancel();
        p.state
    });
}

#[no_mangle]
pub extern "C" fn gh_free(h: Handle) {
    if h.is_null() {
        return;
    }
    with_table(|table| {
        for entry in &mut table.entries {
            if entry.0 == h as usize {
                *entry = (0, Plan::EMPTY);
                break;
            }
        }
    })
}

#[cfg(any(test, harness_checks))]
mod checks;
