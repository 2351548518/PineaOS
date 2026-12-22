use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

pinea_sdk::application!(
    Vision,
    "human_pose",
    Vision::new(Profile {
        mode: Mode::Pose,
        title: "人体姿态",
        model: "yolo11s_pose",
        thresholds: [0.5, 0.45, 0.5],
        describe: None,
    })
);
