//! Compatibility crate root for both rustc and staged ARM64 builds.
#![cfg_attr(all(target_arch = "aarch64", target_os = "linux", not(test)), no_std)]
mod shade;
mod shell_gestures;
mod layers;
include!("../compositor/blit.rs");
