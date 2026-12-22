# 人脸跟踪

使用 `yolo11s_face.mud` 在板端寻找画面中面积最大的人脸。预览显示目标和相对中心的误差，不保存人脸。可点击隐藏标记。

使用云台前要确认 B2、B3 可输出 50 Hz PWM，舵机规格和初始位置匹配，且云台有足够活动空间。长按确认会使舵机移动。连续检测到目标 3 帧后，按误差限速调节角度，失去目标后维持当前角度。暂停、退出、获取图像失败或启用满 45 秒时停用 PWM，尝试恢复[引脚功能](https://wiki.sipeed.com/maixpy/api/maix/peripheral/pinmap.html)。硬件断电或程序崩溃时不能保证自动恢复。

## 本地构建和验收

在当前目录运行 `python build.py`。Rust 入口为 `src/lib.rs`，同类页面编译时共享 `../face_tracking/src/scope.rs`，硬件访问由 `app/sensor_adapter.py` 通过 MaixPy 完成。新程序运行时不调用原版。

运行 `python -B tests/test_sensor.py` 可执行电脑模拟测试。测试替身不连接实际设备。退役原版前，仍需在对应实物上分别验证正常操作、断开和退出。

## 原版备份

原版应用 `face_tracking`，版本 1.0.2。
原始备份中有 7 个文件，共 26,667 字节。
原厂参考资料仅在本机保留，公开仓库不含原厂图标。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/face_tracking/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `face_tracking.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
