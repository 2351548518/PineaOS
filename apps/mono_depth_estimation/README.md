# 单目深度 · mono_depth_estimation

板端 ID 为 `mono_depth_estimation`。独立 Rust 库通过 [PineaSDK](../../frameworks/PineaSDK) 取得画布、触摸事件和系统返回动作。本地模型为 `depth_anything_v2_vits.mud`。模型和阈值在 [src/lib.rs](src/lib.rs) 配置，摄像头和 NPU 调用由 SDK 统一处理。

在当前目录运行 `python -B build.py --test`，生成独立的 ARM64 应用库 `build/libapp.so` 和测试程序 `build/tests`。用 `--release` 开启跨模块优化。测试程序需在板端 Linux 运行。构建不会自动覆盖板端文件。

[返回项目索引及真机验收记录](../README.md)
