# 巡线 · line_tracking

默认识别浅色背景上的深色线条。点画面取色后选「用取色」，再调节 LAB 上下限。暂停后可对同一帧反复试调。二值图可用于判断线条是否完整分离。

结果包含回归线端点、相对 X 轴的角度和方向。只有点「保存」才会写入 `/root/.pineadesk/line_tracking/lab.txt`。

## 可选串口上报

串口默认关闭。确认连接的外设可安全接收数据，并在系统设置中选好 UART。长按顶部「长按开启串口上报」开始，点「停止串口上报」停止。暂停或退出会关闭串口，继续预览后不会自动恢复上报。应用只报告几何数据，接收端可自行处理这些数据。

按[官方巡线协议](https://en.wiki.sipeed.com/maixpy/doc/zh/vision/line_tracking.html)使用 `CommProtocol.report(0x09, payload)`，由 Maix SDK 封帧。载荷按小端有符号 16 位整数依次发送 `x1, y1, x2, y2, angle`，共 10 字节。坐标基于 320 × 240 采集画面。原始角度大于 90° 时用 270° 减去原始角度，否则用 90° 减去原始角度。

每次只发送强度最高的一条回归线，每秒最多 10 次。没有线条时不发送。坐标或角度无效、报告失败时停止并提示。模拟测试已核对载荷、开关、暂停和资源释放，未验证真实串口及接收设备。

## 项目与构建

[Rust 界面](src/lib.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/color_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/line_tracking.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

电脑可运行 `python -B tests/test_line_tracking.py`。详见[回归参数、方向规则与合成图验收](PORT.md)。

## 原版备份

快照中的原版版本为 1.0.0。原版目录共 9 个文件，11,021,182 字节。在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/line_tracking` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `line_tracking.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
