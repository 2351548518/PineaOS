# 自学习分类

原版应用 `self_learn_classifier`，版本 1.0.4，现有独立 Rust 版本。

在本目录运行 `python -B build.py --test --bundle` 生成应用库、测试与独立压缩包。界面和事件见 [src/lib.rs](src/lib.rs)，设备适配见 [app](app/)。[查看部署和验收状态](../README.md)。

原始备份中有 6 个文件，共 273,437 字节。
原厂参考资料仅在本机保留，公开仓库不含原厂图标。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/self_learn_classifier/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `self_learn_classifier.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
