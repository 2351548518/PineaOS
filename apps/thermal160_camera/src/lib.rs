//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "thermal160_camera";
const TITLE: &str = "热成像 160";
include!("../../thermal_camera/src/scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
