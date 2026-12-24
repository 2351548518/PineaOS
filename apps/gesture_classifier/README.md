# 手势分类

原版应用 `gesture_classifier`，版本 1.0.0，现有独立 Rust 版本。

在本目录运行 `python -B build.py --test` 构建 ARM64 应用库和测试程序。界面与事件见 [src/lib.rs](src/lib.rs)，硬件适配见 [app](app/)。[查看部署和验收状态](../README.md)。

## 通过公开安装包使用

从 [PineaOS 安装包](../../README.md#安装-pineaos)安装即可。安装器只读取固件 1.1.12 原厂手势应用中的两个文件，核对大小和摘要，再用板载 NumPy 把分类参数写入 `/var/lib/pineaos-installer/gesture.weights`。采集由硬件适配层负责，Rust 处理分类、置信度、模式切换和界面。运行时不重新训练，也不会把训练集上传到云端。

[板端验证脚本](tests/check_device.py)可在安装后用 `/usr/local/bin/python3 -IB check_device.py` 运行。它在本机比较 14 类与 4 类两种模式的左右手标签和显示置信度，共 36 组。使用已有测试数据，不打开相机。该测试验证算法一致性，不能衡量陌生用户的识别准确率。

## 本机模型

公开仓库不分发原厂分类权重或手势测试向量。默认构建会读取板上生成的模型。缺少模型时会显示提示并保持镜头关闭。要测试实际分类或打包 ARM64 版本，请准备经核验的固件 1.1.12 应用快照和 NumPy。将环境变量 `PINEA_BACKUP_ROOT` 指向包含 `pre-rust-016` 的目录，在本应用目录执行以下命令。

~~~powershell
python -IB -X utf8 tests/export_gesture.py
cargo check --locked --offline --features local-weights --all-targets --target aarch64-unknown-linux-gnu
python -IB build.py --test --bundle
~~~

[导出脚本](tests/export_gesture.py)核对备份清单、整包及应用文件后生成本地 `src/gesture.weights` 和 `tests/gesture-cases.txt`。Cargo 开发构建要显式启用 `local-weights`。直接运行本应用的 SDK 构建脚本时默认使用私有权重。公开安装包单独构建无内嵌权重的版本。

## 原版快照

原始备份中有 10 个文件，共 911,609 字节。
原厂参考资料仅在本机保留，公开仓库不含原厂图标。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/gesture_classifier/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `gesture_classifier.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
