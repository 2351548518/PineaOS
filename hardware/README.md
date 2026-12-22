# PineaCAM 硬件适配

[板卡档案](pineacam.toml) 固定芯片、目标、内存、屏幕和 SDK ABI。公共接口按实际调用边界拆分，驱动仍使用板载 Linux、Maix 和 AX 厂商库。

| 接口 | 源文件 |
| --- | --- |
| AX630C 资源位和电量解析 | [media.rs](ax630c/media.rs)、[power.rs](ax630c/power.rs) |
| 相机参数与拍摄 | [pinea_camera.py](camera/pinea_camera.py) |
| 显示输出和 VO 接口 | [VO.md](display/VO.md) |
| 麦克风和扬声器 | [paths.rs](audio/paths.rs) |
| 模型请求校验、推理和资源占用 | [pinea_npu.py](npu/pinea_npu.py) |
| 传感器 | [pinea_sensors.py](sensors/pinea_sensors.py) |
| 媒体资源客户端 | [pinea_device.py](clients/pinea_device.py) |

SDK 的 [pinea_hal](../frameworks/PineaSDK/app/pinea_hal.py) 对源码树按需导入，部署时通过 [assemble](../frameworks/PineaSDK/tools/assemble.py) 平铺到 SDK。应整批构建配套 SDK 和应用。可用[驱动检查](../system/drivers/README.md)核对节点，不会打开传感器。
