use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

pinea_sdk::application!(
    Vision,
    "hand_landmarks",
    Vision::new(Profile {
        mode: Mode::Hands,
        title: "手部关键点",
        model: "hand_landmarks",
        thresholds: [0.7, 0.45, 0.8],
        describe: None,
    })
);
