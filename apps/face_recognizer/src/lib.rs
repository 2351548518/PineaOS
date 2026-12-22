//! Standalone Rust UI. The host resolves only this application's private bridge.
use pinea_sdk::*;
const ID: &str = "face_recognizer";
const TITLE: &str = "人脸识别";
include!("../../face_tracking/src/scope.rs");
pinea_sdk::application!(Page, ID, Page::new());
