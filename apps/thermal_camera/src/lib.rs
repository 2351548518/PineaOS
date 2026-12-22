//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "thermal_camera";
const TITLE: &str = "热成像 32";
include!("scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
