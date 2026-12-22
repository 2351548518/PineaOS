# PineaUI

[画布](src/canvas.rs)按 640 × 480 逻辑坐标绘制文字、形状和位图。[可见区域记录](src/projection.rs)与绘制同帧进行，给 Agent 提供控件和遮挡状态。[事件和动作](src/lib.rs)由输入法、视觉页面和宿主共用。

该模块只依赖 Rust 标准库，不访问触屏或帧缓冲设备。[PineaSDK](../PineaSDK/README.md) 保留应用 ABI。调整渲染协议后，需核对各应用和 MiniCPM Go 的摘要及测试。

~~~sh
cargo check --locked --offline --all-targets --target aarch64-unknown-linux-gnu -p pinea-ui
~~~
