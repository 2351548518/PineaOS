//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "tof_camera";
const TITLE: &str = "深度测距";
include!("../../thermal_camera/src/scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
