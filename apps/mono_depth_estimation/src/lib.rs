use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

pinea_sdk::application!(
    Vision,
    "mono_depth_estimation",
    Vision::new(Profile {
        mode: Mode::Depth,
        title: "单目深度",
        model: "depth_anything_v2_vits",
        thresholds: [0.5, 0.45, 0.5],
        describe: None,
    })
);
