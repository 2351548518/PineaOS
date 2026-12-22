//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "face_tracking";
const TITLE: &str = "人脸跟踪";
include!("scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
