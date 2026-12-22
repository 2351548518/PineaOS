use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

pinea_sdk::application!(
    Vision,
    "ocr",
    Vision::new(Profile {
        mode: Mode::Ocr,
        title: "文字识别",
        model: "pp_ocr",
        thresholds: [0.5, 0.45, 0.5],
        describe: None,
    })
);
