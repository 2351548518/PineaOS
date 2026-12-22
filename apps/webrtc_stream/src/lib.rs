use pinea_sdk::{Raster, Canvas, Action, Event};
#[path = "../../rtsp_stream/src/publish.rs"]
mod publish;
use publish::{Output, Publish};
pinea_sdk::application!(Publish, "webrtc_stream", Publish::new(Output::Web));
