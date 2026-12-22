# 相机 · camera

打开后先显示 16∶9 实时预览。点右上角暂停或继续，轻点取景框切换构图网格。选择「照片」或「录像」后按右侧快门。定时拍摄支持 3、5、10 秒，倒数时再次按快门便可取消。

- 照片默认输出 JPEG，可加时间水印或另存 RAW。拍摄成功后点右侧缩略图进入相册。
- 视频使用 H.264 封装为 MP4。录像默认静音，启用录音和打开补光灯都需要单独确认。延时摄影始终静音。
- 开始录像后，红点和计时显示录制状态。按快门停止，按返回会先请求停止并等待应答。请留意空间不足或缺少音轨的提示。
- 「设置」可调画面尺寸、码率、白平衡、感光度、快门速度和相对亮度。实际可用档位由传感器与 SDK 决定。

## 项目与构建

[Rust 界面](src/lib.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/capture_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/camera.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

Rust 单测通过模拟应答检查拍摄和权限流程。[硬件验收脚本](tests/accept.py) 会调用真实镜头和编码器，音频场景还会开麦，构建不会运行该脚本。

[实现说明与真机验收结果](PORT.md)

## 原版备份

快照中的原版版本为 1.0.0。原版目录共 8 个文件，10,359,050 字节。在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/camera` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `camera.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
