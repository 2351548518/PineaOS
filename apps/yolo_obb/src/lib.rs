use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

pinea_sdk::application!(
    Vision,
    "yolo_obb",
    Vision::new(Profile {
        mode: Mode::Oriented,
        title: "旋转目标检测",
        model: "yolo11n_obb",
        thresholds: [0.5, 0.45, 0.5],
        describe: None,
    })
);
