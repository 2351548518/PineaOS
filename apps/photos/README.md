# 相册 · photos

按日期查看本地照片和视频，可切换排序、筛选类型并左右滑动翻页。点照片进入大图，点画面中间可隐藏按钮。点视频加载首帧，再点画面播放。支持暂停、静音和拖动进度。

长按缩略图进入多选，确认后移入来源目录下的回收站。可撤销最近一批移动，也可重新打开回收站还原。彻底删除需要在回收站多选后再次长按确认，无法撤销。

媒体从 `/maixapp/share/picture` 和 `/maixapp/share/video` 读取。视频需包含 H.264 轨道，解码和声音播放依赖 FFmpeg 与 ALSA。

## 项目与构建

[Rust 界面](src/gallery.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/gallery_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/photos.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

详见[文件边界和隔离验收流程](PORT.md)。[验收脚本](tests/accept.py) 使用合成媒体与临时目录，真实大码率视频的播放表现需单独评估。

## 原版备份

在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/photos` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `photos.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
