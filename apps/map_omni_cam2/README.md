# 实时对话 · map_omni_cam2

PineaDesk 首页的「实时对话」进入本项目。「O5 Harness」交给官方启动器处理扫码和官方会话。两个入口共用一套物理设备，退出当前对话后再进入另一个入口。详见[入口和额度](../../agent/MiniCPM_Go/docs/voice_dispatch.md)。

在右上角选择模式，点「开始对话」并长按确认后才连接 MAP。单次通话上限 10 分钟，支持静音、打断播放和结束。若使用视频模式，静音只停止发送有效语音，镜头仍在工作，点「结束」退出。

- 工具语音经 MiniCPM-o 5 实时传输声音。仅允许时间和板况两个只读工具，查询结果随会话回传。禁用外挂插件、写文件和执行命令。
- 视频对话经 MiniCPM-o 5 发送实时声音和每秒约一帧的镜头画面。无状态查询能力。
- 轻松聊经 MiniCPM-o-4.5-Realtime 进行语音问答，禁用工具。

调用 MiniCPM Go 的实时协议及音频模块，不读取其聊天记录。握手使用随协议模块提供的合成声音参考样本。音频采用硬件可用的双工路径，缺少必要组件时使用 ALSA 并在播放时门控麦克风。

## 权限与依赖

进入应用时不启动传感器、不连接外网。云端能力复用 MiniCPM Go 已有的个人 MAP 接口，可能消耗积分。未接入原厂设备登录。退出会释放当前任务，已发送的内容无法撤回。

本应用的 Rust 入口在 [src/lib.rs](src/lib.rs)，驱动入口在 [app/model_adapter.py](app/model_adapter.py)。共享 [交互界面](../local_chat/src/studio.rs)、[进程管理](../local_chat/app/inference_adapter.py) 与 [推理实现](../local_chat/app/worker_adapter.py)。部署需要 PineaSDK ABI 16 与同版本的 `local_chat` 驱动目录，编译时读取 MiniCPM Go 项目中的拼音词表。每次任务单独启动一个受限时长的工作进程，媒体通过匿名文件传输，无需把用户输入放进命令行。

## 编译与检查

在本目录运行 `python build.py --release --test --bundle` 生成 ARM64 动态库、测试程序与安装包。在上一级 `apps` 目录运行 `python -I -B -X utf8 local_chat/tests/test_models.py` 执行离线单测，需 Pillow。板端集成脚本见 [private_models.py](../local_chat/tests/private_models.py)，加 `--vision` 可用程序生成图做本地检测和 OCR。脚本不上传画面、不录音、不启动相机。测试页面与合成输入无法替代真实网络、语音及用户场景验收。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/map_omni_cam2/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `map_omni_cam2.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
