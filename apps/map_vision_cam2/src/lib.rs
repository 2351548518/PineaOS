#[path = "../../local_chat/src/studio.rs"]
mod studio;
use pinea_sdk::{Action, Canvas, Event, Raster};
use studio::{Studio, Feature};
pinea_sdk::application!(Studio, "map_vision_cam2", Studio::new(Feature::Vista));
