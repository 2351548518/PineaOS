//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "usb_hand_ctrl";
const TITLE: &str = "手势触控";
include!("../../face_tracking/src/scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
