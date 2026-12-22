#[path = "../../local_chat/src/studio.rs"]
mod studio;
use pinea_sdk::{Action, Canvas, Event, Raster};
use studio::{Studio, Feature};
pinea_sdk::application!(Studio, "speech", Studio::new(Feature::Speech));
