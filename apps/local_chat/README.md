# 随身问答 · local_chat

首页可直接读取 Linux 的内存、存储、开机时长和芯片温度，也能查询时间、计算带括号的算式。表达式只解释数字和算术运算，不能运行 Shell。小内存机型默认用这些本机工具，它们不提供通用语言理解。

右上角可以选择 Qwen2.5-0.5B 或 MiniCPM5-2B。Qwen 由 MaixPy 加载 `/root/models/Qwen2.5-0.5B-Instruct/model.mud`，需要 4 GB 机型。MiniCPM 通过 MAP 接收单条文字提问，提交前需要长按。没有固定保存对话历史。

点击文字框可使用拼音、大小写和数字键盘，点候选字输入，点右上角完成，最后点「回答问题」。

可编辑文字时，支持本地语音输入或云端听写。当前板缺少完整的普通话词库，显示「云端听写」时，需单独长按同意才会向 MiniCPM-o 5 发送 5 秒语音。转写结果只填入输入框，涉及上传的后续操作仍需确认。

## 权限与依赖

进入应用时不启动传感器、不连接外网。云端能力复用 MiniCPM Go 已有的个人 MAP 接口，可能消耗积分。未接入原厂设备登录。退出会释放当前任务，已发送的内容无法撤回。

本应用的 Rust 入口在 [src/lib.rs](src/lib.rs)，驱动入口在 [app/model_adapter.py](app/model_adapter.py)。共享 [交互界面](../local_chat/src/studio.rs)、[进程管理](../local_chat/app/inference_adapter.py) 与 [推理实现](../local_chat/app/worker_adapter.py)。部署需要 PineaSDK ABI 16 与同版本的 `local_chat` 驱动目录，编译时读取 MiniCPM Go 项目中的拼音词表。每次任务单独启动一个受限时长的工作进程，媒体通过匿名文件传输，无需把用户输入放进命令行。

## 编译与检查

在本目录运行 `python build.py --release --test --bundle` 生成 ARM64 动态库、测试程序与安装包。在上一级 `apps` 目录运行 `python -I -B -X utf8 local_chat/tests/test_models.py` 执行离线单测，需 Pillow。板端集成脚本见 [private_models.py](../local_chat/tests/private_models.py)，加 `--vision` 可用程序生成图做本地检测和 OCR。脚本不上传画面、不录音、不启动相机。测试页面与合成输入无法替代真实网络、语音及用户场景验收。

## 校验本应用

在本目录运行 `python build.py --verify`。脚本校验本机备份根目录（[配置说明](../README.md)）的 `pre-rust-016` 中的清单、整包摘要和 `maixapp/apps/local_chat/` 下的每个文件。无需连接开发板。

## 导出原版

运行 `python build.py --export-original`，在本机备份根目录下新建仅当前用户可读取的目录，生成独立的 `local_chat.tar`。
归档保留应用目录结构、文件内容、基本权限和修改时间。归档可能含本机配置，请勿公开分享。
命令仅操作电脑上的备份，不会安装应用、删除文件或修改设备。
