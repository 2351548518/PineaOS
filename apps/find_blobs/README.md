# 色块检测 · find_blobs

默认查找红色色块。点画面读取 RGB 和 LAB，点「用取色」生成阈值区间。选中右侧的上限或下限，再拖动滑条，或点按加减键微调。暂停后仍可在同一帧试调，并查看二值图。

界面最多标出 12 个区域的边框和中心点，优先突出较大的色块。点「保存」才会将六个阈值写入 `/root/.pineadesk/find_blobs/lab.txt`。画面不落盘。

## 可选串口上报

串口默认关闭。确认连接的外设可安全接收数据，并在系统设置中选好 UART。长按顶部「长按开启串口上报」开始，点「停止串口上报」停止。暂停或退出会关闭串口，继续预览后不会自动恢复上报。

按[官方色块协议](https://wiki.sipeed.com/maixpy/doc/zh/vision/find_blobs.html)使用 `CommProtocol.report(0x08, payload)`，由 Maix SDK 封帧。按 `mini_corners()`（兼容 `min_corners()`） 返回的四角顺序发送四组 `x, y`，每个坐标为小端有符号 16 位整数，共 16 字节。坐标基于 320 × 240 采集画面，保留旋转外接矩形越出画面的负坐标。

每次只发送像素数最大的色块，每秒最多 10 次。没有色块时不发送。无法取得四角或报告失败时停止并提示。模拟测试已核对官方示例载荷、暂停和资源释放，未验证真实串口及接收设备。

## 项目与构建

[Rust 界面](src/lib.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/color_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/find_blobs.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

电脑可运行 `python -B tests/test_find_blobs.py`。详见[识别规则和合成图验收](PORT.md)。

## 原版备份

快照中的原版版本为 1.0.1。原版目录共 8 个文件，10,736,111 字节。在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/find_blobs` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `find_blobs.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
