//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "thermal256_night_vision";
const TITLE: &str = "夜视融合";
include!("../../thermal_camera/src/scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
