//! Executed by rustc's const evaluator even when only the ARM sysroot exists.
use super::*;

const fn plan(raw: &[u8]) -> Plan {
    match Plan::parse(raw, 100) {
        Some(p) => p,
        None => panic!("valid plan rejected"),
    }
}

const fn run() {
    assert!(Plan::parse(b"", 0).is_none());
    assert!(Plan::parse(b"home", 0).is_none());
    assert!(Plan::parse(b"home,", 0).is_none());
    assert!(Plan::parse(b",camera", 0).is_none());
    assert!(Plan::parse(b"home,,camera", 0).is_none());
    assert!(Plan::parse(b"home,home", 0).is_none());
    assert!(Plan::parse(b"home,pet,home,pet,home,pet,home,pet,home", 0).is_none());
    assert!(Plan::parse(b"home,pet\0", 0).is_none());
    assert!(Plan::parse(b"home,PET", 0).is_none());
    assert!(Plan::parse(b"home,\xff", 0).is_none());
    assert!(Plan::parse(b"home, pet", 0).is_none());
    assert!(Plan::parse(b"camera,snap,photos", 0).is_none());
    assert!(Plan::parse(b"camera,snap,photos,home", 0).is_none());
    assert!(Plan::parse(b"camera,snap,photos,view,photos,view", 0).is_none());
    assert!(Plan::parse(b"camera,photos,view", 0).is_none());
    assert!(Plan::parse(b"camera,snap,view", 0).is_none());
    assert!(Plan::parse(b"home,snap", 0).is_none());
    assert!(Plan::parse(b"camera,snap,camera,snap", 0).is_none());
    assert!(Plan::parse(b"settings,pet", 0).is_none());
    assert!(Plan::parse(b"read,settings", 0).is_none());
    assert!(Plan::parse(b"settings,read,read", 0).is_none());
    assert!(Plan::parse(b"camera,snap,read", 0).is_none());
    assert!(Plan::parse(b"camera,read,snap", 0).is_none());
    assert!(Plan::parse(b"camera,snap,photos,read", 0).is_none());
    assert!(Plan::parse(b"camera,snap,photos,view,read", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:51,read", 0).is_none());
    assert!(Plan::parse(b"home,pet,read", 0).is_none());
    assert!(Plan::parse(b"mode,home", 0).is_none());
    assert!(Plan::parse(b"settings,mode", 0).is_none());
    assert!(Plan::parse(b"benchmark,home,mode", 0).is_none());
    assert!(Plan::parse(b"benchmark,mode,mode", 0).is_none());
    assert!(Plan::parse(b"benchmark,run", 0).is_none());
    assert!(Plan::parse(b"benchmark,read", 0).is_none());
    assert!(Plan::parse(b"benchmark,brightness:70", 0).is_none());
    assert!(Plan::parse(b"settings,read,home,benchmark,mode,home,pet,home,read", 0).is_none());
    let mut r = plan(b"settings,read,home,benchmark,mode,home,pet");
    assert!(r.ack(SETTINGS, 101) == 1 && r.ack(READ, 110) == 2);
    assert!(r.ack(HOME, 118) == 3 && r.ack(BENCHMARK, 121) == 4);
    assert!(r.begin(126) == 4 && r.ack(MODE, 133) == 5);
    assert!(r.ack(HOME, 144) == 6 && r.begin(145) == 6 && r.ack(PET, 158) == 7);
    assert!(r.tick(159) == DONE);
    let mut r = plan(b"benchmark,mode");
    assert!(r.ack(BENCHMARK, 100) == 1 && r.begin(110) == 1);
    assert!(r.begin(111) == REPEAT && r.ack(MODE, 112) == REPEAT);
    let mut r = plan(b"settings,read,camera,read,home,read");
    assert!(r.ack(SETTINGS, 101) == 1 && r.ack(READ, 110) == 2);
    assert!(r.ack(CAMERA, 117) == 3 && r.ack(READ, 119) == 4);
    assert!(r.ack(HOME, 120) == 5 && r.ack(READ, 122) == 6);
    assert!(r.tick(123) == DONE);
    let mut r = plan(b"camera,read");
    assert!(r.ack(CAMERA, 100) == 1 && r.begin(100) == 1);
    assert!(r.begin(101) == REPEAT && r.ack(READ, 102) == REPEAT);
    assert!(Plan::parse(b"home,brightness:40", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:09", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:010", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:9", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:101", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:1a", 0).is_none());
    assert!(Plan::parse(b"settings,brightness:100\n", 0).is_none());
    assert!(Plan::parse(&[b'a'; MAX_BYTES + 1], 0).is_none());
    assert!(plan(b"settings,brightness:10").steps[1] == 10);
    assert!(plan(b"settings,brightness:99").steps[1] == 99);
    assert!(plan(b"settings,brightness:100").steps[1] == 100);
    let mut digit = 10;
    while digit < 100 {
        let mut raw = *b"settings,brightness:10";
        raw[20] = b'0' + digit / 10;
        raw[21] = b'0' + digit % 10;
        assert!(plan(&raw).steps[1] == digit);
        digit += 1;
    }

    let mut p = plan(b"camera,snap,photos,view,settings,brightness:58,home,pet");
    assert!(p.current(0) == 0 && p.current(7) == 7);
    assert!(p.current(8) == INVALID && p.current(u32::MAX) == INVALID);
    let sequence = [CAMERA, SNAP, PHOTOS, VIEW, SETTINGS, 58, HOME, PET];
    let mut i = 0;
    while i < MAX_STEPS {
        assert!(p.begin(100 + i as u64) == i as i32);
        assert!(p.current(0) == i as i32);
        assert!(p.ack(sequence[i], 101 + i as u64) == (i + 1) as i32);
        i += 1;
    }
    assert!(p.current(0) == INVALID);
    assert!(p.tick(200) == DONE && p.begin(200) == CLOSED);
    assert!(p.ack(PET, 200) == CLOSED);
    p.cancel();
    assert!(p.tick(u64::MAX) == DONE);

    let mut p = plan(b"camera,snap");
    assert!(p.ack(CAMERA, 100) == 1);
    assert!(p.begin(101) == 1);
    assert!(p.begin(101) == REPEAT);
    assert!(p.ack(SNAP, 102) == REPEAT);
    assert!(p.current(0) == INVALID);
    let mut p = plan(b"camera,snap");
    assert!(p.ack(SNAP, 100) == ORDER);
    assert!(p.ack(CAMERA, 101) == ORDER);
    let mut p = plan(b"settings,brightness:100");
    assert!(p.ack(SETTINGS, 100) == 1);
    assert!(p.ack(99, 200) == ORDER && p.ack(100, 210) == ORDER);
    let mut p = plan(b"camera,snap");
    assert!(p.ack(CAMERA, 100) == 1);
    assert!(p.ack(CAMERA, 100) == ORDER);
    let mut p = plan(b"camera,snap");
    assert!(p.ack(CAMERA, 100) == 1);
    assert!(p.begin(200) == 1);
    assert!(p.tick(35_100) == ACTIVE);
    assert!(p.ack(SNAP, 35_101) == TIME);
    assert!(p.begin(35_102) == TIME);
    p.cancel();
    assert!(p.tick(35_103) == TIME);
    let mut p = plan(b"home,pet");
    assert!(p.tick(99) == TIME);
    let mut p = plan(b"camera,snap");
    assert!(p.begin(100) == 0);
    p.cancel();
    assert!(p.ack(CAMERA, 101) == CANCEL && p.begin(102) == CANCEL);
}

const _: () = run();

#[cfg(test)]
#[test]
fn grammar_and_cursor() {
    run();
}

#[cfg(test)]
#[test]
fn foreign_boundary_and_handle_reuse() {
    let bytes = b"camera,snap";
    unsafe {
        assert_eq!(gh_abi(), 1);
        assert!(gh_new(ptr::null(), 1, 0).is_null());
        assert!(gh_new(bytes.as_ptr(), usize::MAX, 0).is_null());
        assert_eq!(gh_status(ptr::null_mut(), 0), INVALID);
        gh_cancel(ptr::null_mut());
        gh_free(ptr::null_mut());
        let mut slots = [ptr::null_mut(); SLOTS];
        for slot in &mut slots {
            *slot = gh_new(bytes.as_ptr(), bytes.len(), 20);
            assert!(!slot.is_null());
            assert_eq!(gh_current(*slot, 0), 0);
            assert_eq!(gh_begin(*slot, 20), 0);
            assert_eq!(gh_ack(*slot, bytes.as_ptr(), 6, 20), 1);
            assert_eq!(gh_status(*slot, 21), ACTIVE);
        }
        assert!(gh_new(bytes.as_ptr(), bytes.len(), 20).is_null());
        gh_free(slots[0]);
        let fresh = gh_new(bytes.as_ptr(), bytes.len(), 30);
        assert!(!fresh.is_null() && fresh != slots[0]);
        for h in slots {
            gh_free(h);
            gh_free(h);
        }
        assert_eq!(gh_status(slots[0], 31), INVALID);
        assert_eq!(gh_status(fresh, 31), ACTIVE);
        assert_eq!(gh_ack(fresh, ptr::null(), 1, 31), ORDER);
        assert_eq!(gh_status(fresh, 31), ORDER);
        gh_free(fresh);
    }
}
