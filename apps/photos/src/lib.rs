use pinea_sdk::*;
mod gallery;
pinea_sdk::application!(gallery::Gallery, "photos", gallery::Gallery::new());
