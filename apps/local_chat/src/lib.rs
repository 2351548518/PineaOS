mod studio;
use pinea_sdk::{Action, Canvas, Event, Raster};
use studio::{Studio, Feature};
pinea_sdk::application!(Studio, "local_chat", Studio::new(Feature::Chat));
