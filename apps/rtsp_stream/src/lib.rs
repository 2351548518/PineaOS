use pinea_sdk::{Raster, Canvas, Action, Event};
mod publish;
use publish::{Output, Publish};
pinea_sdk::application!(Publish, "rtsp_stream", Publish::new(Output::Rtsp));
