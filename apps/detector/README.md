# 目标检测 · detector

打开后按模型输入尺寸采集画面，使用板载 `/root/models/yolov5s.mud` 识别目标。置信度阈值为 0.5，交并比阈值为 0.45。界面每帧最多处理 64 条检测结果，显示位置、类别和置信度。

点预览区切换标注，右上角暂停或继续，设备打开失败时可重试。右侧耗时来自上一帧，包含取景、推理和显示环节。帧率反映本次运行节奏，不等同于模型的纯推理吞吐。

## 项目与构建

[Rust 界面](src/lib.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/object_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/detector.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

电脑可运行 `python -B tests/test_detector_adapter16.py` 验证模拟检测和边界处理。模型精度与实际帧率需结合目标场景评估。

## 原版备份

快照中的原版版本为 1.0.3。原版目录共 10 个文件，10,159,882 字节。在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/detector` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `detector.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
