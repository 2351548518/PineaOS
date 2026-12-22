//! Logical canvas, input events and drawing protocol for 640×480 panels.
mod canvas;
mod projection;
pub use canvas::{Bitmap, Canvas, Raster, H, W};
pub const BG: &str = "#103442";
pub const CARD: &str = "#204557";
pub const MINT: &str = "#AEF4DB";
pub const TEXT: &str = "#F7FCFF";
pub const DIM: &str = "#B6D1DB";
pub const AMBER: &str = "#FFCD91";

#[derive(Debug, Clone, PartialEq)]
pub enum Event {
    Tap(i32, i32),
    Hold(i32, i32),
    Swipe(i32, i32, i32, i32),
    Back,
    Tick(u64),
    Data(String, String),
}
#[derive(Debug, Clone, PartialEq)]
pub enum Action {
    None,
    Redraw,
    Home,
    Open(String),
    Request(String, String),
}
