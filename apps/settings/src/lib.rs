use pinea_sdk::*;
mod menu_labels;
mod network_watch;
mod preferences;
mod settings;
pinea_sdk::application!(settings::Settings, "settings", settings::Settings::new());

/// Allow the host to pace a still screen without delaying interactive input.
///
/// # Safety
/// A non-null pointer must be a live settings session from pd_start, queried
/// on its owner thread between calls to pd_event / pd_frame and before pd_close.
#[no_mangle]
pub unsafe extern "C" fn pd_settings_idle(session: *const PdSession) -> u32 {
    unsafe { session.as_ref() }.is_some_and(|s| s.page.can_idle()) as u32
}

#[cfg(test)]
mod idle_abi {
    use super::*;

    #[test]
    fn null_or_interactive_sessions_are_not_idle() {
        let mut s = PdSession::new("settings").unwrap();
        assert_eq!(unsafe { pd_settings_idle(std::ptr::null()) }, 0);
        assert_eq!(unsafe { pd_settings_idle(&s) }, 1);
        s.dispatch(&Event::Tap(166, 207)); // Bluetooth
        assert_eq!(unsafe { pd_settings_idle(&s) }, 0);
    }
}
