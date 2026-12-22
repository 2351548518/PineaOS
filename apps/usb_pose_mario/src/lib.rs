//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "usb_pose_mario";
const TITLE: &str = "体感按键";
include!("../../face_tracking/src/scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
