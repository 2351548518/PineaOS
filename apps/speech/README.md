# 语音识别 · speech

右上角切换识别模式，点「开始录音」后才调用麦克风。「数字」适合连读数串。「唤醒词」检测“小爱同学”“天猫精灵”“天气怎么样”，不会触发其他动作。本机三种 Maix Speech 模式最长收音约 15 秒，可提前结束。对应官方开发示例见 [数字和连续语音识别](https://github.com/sipeed/MaixPy/blob/main/docs/doc/en/audio/recognize.md) 和 [关键词检测](https://github.com/sipeed/MaixPy/blob/main/docs/doc/en/audio/keyword.md)。

- 需要 `/root/models/am_3332_192_int8.mud` 和相应声学模型。普通话连续识别还需 `lmS` 目录中的 `lg_6m.sfst`、`lg_6m.sym`、`phones.bin` 和 `words_utf.bin`。当前机型缺这套词库，不会自动下载。
- 4 GB 机型可用 SenseVoice 录制并本地识别 6 秒语音。
- 云端听写需单独长按确认。录制并上传接下来 5 秒声音给 MiniCPM-o 5，通过受限函数请求取得逐字稿。模型可能漏字或未按约定返回，使用前请核对。

## 权限与依赖

进入应用时不启动传感器、不连接外网。云端能力复用 MiniCPM Go 已有的个人 MAP 接口，可能消耗积分。未接入原厂设备登录。退出会释放当前任务，已发送的内容无法撤回。

本应用的 Rust 入口在 [src/lib.rs](src/lib.rs)，驱动入口在 [app/model_adapter.py](app/model_adapter.py)。共享 [交互界面](../local_chat/src/studio.rs)、[进程管理](../local_chat/app/inference_adapter.py) 与 [推理实现](../local_chat/app/worker_adapter.py)。部署需要 PineaSDK ABI 16 与同版本的 `local_chat` 驱动目录，编译时读取 MiniCPM Go 项目中的拼音词表。每次任务单独启动一个受限时长的工作进程，媒体通过匿名文件传输，无需把用户输入放进命令行。

## 编译与检查

在本目录运行 `python build.py --release --test --bundle` 生成 ARM64 动态库、测试程序与安装包。在上一级 `apps` 目录运行 `python -I -B -X utf8 local_chat/tests/test_models.py` 执行离线单测，需 Pillow。板端集成脚本见 [private_models.py](../local_chat/tests/private_models.py)，加 `--vision` 可用程序生成图做本地检测和 OCR。脚本不上传画面、不录音、不启动相机。测试页面与合成输入无法替代真实网络、语音及用户场景验收。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/speech/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `speech.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
