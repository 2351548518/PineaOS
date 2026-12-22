use pinea_sdk::*;
mod benchmark;
pinea_sdk::application!(
    benchmark::Benchmark,
    "benchmark",
    benchmark::Benchmark::new()
);
