# 姿态解算 · imu_ahrs

板端 ID 为 `imu_ahrs`。独立 Rust 库通过 [PineaSDK](../../frameworks/PineaSDK) 取得画布、触摸事件和系统返回动作。主界面和状态机在 [src/imu.rs](src/imu.rs)，硬件及系统接口见 [app](app/)。

在当前目录运行 `python -B build.py --test`，生成独立的 ARM64 应用库 `build/libapp.so` 和测试程序 `build/tests`。用 `--release` 开启跨模块优化。测试程序需在板端 Linux 运行。构建不会自动覆盖板端文件。

## 与原版的对应关系

| 功能 | 实现与边界 |
| --- | --- |
| 姿态解算 | 读取加速度、角速度、磁力计，Rust 用 Mahony 滤波，增益保持 2 和 0.01。没有有效磁场参考时显示相对航向。 |
| 设备与镜头坐标 | 保留三轴示意、俯仰、横滚和偏航读数、温度与采样间隔。镜头视图沿 X 轴偏移 90°。右上角可暂停显示或重连。 |
| 陀螺仪校准 | 保留 6 秒准备、10 秒静止采样。新增二次确认和取消，检测到移动或采样中断时终止。Rust 计算剩余偏差，正式适配层加回旧偏差后调用 SDK 保存并读回核对。 |
| 退出 | 校准页先返回姿态页，再返回桌面。 |

## 校准隔离验收

电脑端在本目录运行 `python -B -m unittest discover tests -v`。这组测试用模拟传感器检查采样间隔、重连、异常输入和保存后读回。

板上安装独立应用与 SDK 后，上传 [tests/private_imu.py](tests/private_imu.py)，让板子停在桌面并保持静止约 25 秒。以下示例假设 PineaDesk 的工具和测试已暂存到 `/run/check/desk`，含 `tools/verify_buddy.py`。

```sh
python3 -I -B /run/check/private_imu.py --idle-private --desk /run/check/desk
```

脚本在 `maintenance()` 中复用板上 `/opt/pineacam/apps16` 的 SDK、适配层与 Rust 页面，触摸事件和渲染只发生在测试进程内。真实 IMU 仅提供原始样本。旧偏差、写入值和读回值都在内存，脚本不会调用设备校准读写接口，也不会保存传感器样本。用户操作或设备忙时会中止。

通过条件包括两种坐标视图、暂停与恢复、取消与防连点、完整倒计时和采集、对照样本均值核对一次内存保存与读回、重新开始解算和退出。成功时输出 `PASS imu_ahrs` 及样本计数。此测试不覆盖真机持久化、断电恢复和参考仪器角度精度。

[返回项目索引及真机验收记录](../README.md)
