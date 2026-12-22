use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

pinea_sdk::application!(
    Vision,
    "yolo11_seg",
    Vision::new(Profile {
        mode: Mode::Mask,
        title: "实例分割",
        model: "yolo11n_seg",
        thresholds: [0.5, 0.45, 0.5],
        describe: None,
    })
);
