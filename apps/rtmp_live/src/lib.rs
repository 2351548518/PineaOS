use pinea_sdk::{Raster, Canvas, Action, Event};
#[path = "../../rtsp_stream/src/publish.rs"]
mod publish;
use publish::{Output, Publish};
pinea_sdk::application!(Publish, "rtmp_live", Publish::new(Output::Rtmp));
