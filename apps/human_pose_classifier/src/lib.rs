use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};
mod posture;

pinea_sdk::application!(
    Vision,
    "human_pose_classifier",
    Vision::new(Profile {
        mode: Mode::Classify,
        title: "姿态分类",
        model: "yolo11n_pose",
        thresholds: [0.5, 0.45, 0.5],
        describe: Some(posture::classify),
    })
);
