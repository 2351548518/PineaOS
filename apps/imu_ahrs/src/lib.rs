use pinea_sdk::*;
mod imu;
pinea_sdk::application!(imu::Imu, "imu_ahrs", imu::Imu::new());
