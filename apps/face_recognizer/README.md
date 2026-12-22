# 人脸识别

使用 `yolo11s_face.mud` 与 `insghtface_webface_r50.mud` 完成本地检测和比对。点击预览可隐藏标记，右栏显示人数、模板数量和帧耗时。详见 [MaixPy 人脸识别](https://wiki.sipeed.com/maixpy/doc/en/vision/face_recognition.html)。

征得本人同意后，请单人面向镜头，点学习，再长按确认。程序重新取一帧，仅在画面中有一张未登记人脸时录入，最多 32 人。保存的位置是 `/root/.pineadesk/face_recognizer/known.bin`，权限 0600。模板包含敏感的生物特征，未加密。程序不保存照片、不上传数据、不读取原版模板。清空仅对本应用生效，需再次长按确认。

## 本地构建和验收

在当前目录运行 `python build.py`。Rust 入口为 `src/lib.rs`，同类页面编译时共享 `../face_tracking/src/scope.rs`，硬件访问由 `app/sensor_adapter.py` 通过 MaixPy 完成。新程序运行时不调用原版。

运行 `python -B tests/test_sensor.py` 可执行电脑模拟测试。测试替身不连接实际设备。退役原版前，仍需在对应实物上分别验证正常操作、断开和退出。

## 原版备份

原版应用 `face_recognizer`，版本 1.0.3。
原始备份中有 4 个文件，共 7,752 字节。
原厂参考资料仅在本机保留，公开仓库不含原厂图标。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/face_recognizer/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `face_recognizer.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
