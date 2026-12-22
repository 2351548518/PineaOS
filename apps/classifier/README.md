# 图像分类 · classifier

打开后读取 640 × 480 本地相机画面，按模型输入比例居中裁剪，再用 `/root/models/mobilenetv2.mud` 做单帧分类。将主体放在画面中央，可查看得分最高的类别和置信度。

点预览区可切换结果显示，右上角可暂停、继续或在启动失败后重试。右侧列出上一帧的取景与裁剪、推理、显示和总耗时。帧率按相邻帧间隔估算，不代表屏幕的物理刷新率。推理在设备上完成。

## 项目与构建

[Rust 界面](src/lib.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/object_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/classifier.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

电脑可运行 `python -B tests/test_classifier_adapter16.py` 检查模拟适配流程。真板已验证本地模型、实时取帧、暂停、恢复与退出。未评估准确率。

## 原版备份

快照中的原版版本为 1.0.1。原版目录共 1,668 个文件，86,781,488 字节。在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/classifier` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `classifier.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
