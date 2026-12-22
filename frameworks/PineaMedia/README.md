# PineaMedia

[视觉视图](src/vision.rs)把深度、姿态、分类、分割、旋转框、OCR 和手部关键点帧转换为 Rust 页面。它处理缩放、暂停、轨迹、叠加层与触控，依赖 [PineaUI](../PineaUI/README.md)。

[设备桥](../PineaSDK/app/pinea_vision.py)向 [相机](../../hardware/camera/README.md)和 [NPU](../../hardware/npu/README.md)申请资源。真实驱动留在设备进程中，Rust 只借用当前帧。不要跨帧缓存 @camera 位图。

~~~sh
python -IB -X utf8 frameworks/PineaSDK/tests/test_vision_adapter.py
cargo check --locked --offline --all-targets --target aarch64-unknown-linux-gnu -p pinea-media
~~~
