# MiniCPM Go 板端验证和恢复

本次发布适用于配对的松果 CAM、PineaDesk 和 PineaSDK。电脑端模块位置见[工程目录](../../../agent/MiniCPM_Go/docs/LAYOUT.md)，使用说明见[记忆和技能](../../../agent/MiniCPM_Go/docs/AGENT.md)。模型仍使用个人 MAP 账号，工具不借用其他应用的设备身份。

## 执行和验证

| 测试入口 | 结果与范围 |
| --- | --- |
| 键盘输入打开相机（`system44/launch2.log`） | 模拟 16 次屏幕触摸，发送到预览约 1.96 秒，无需二次点击。 |
| 拍摄后只看本次照片（`system46/picture46.log`） | 4.0 秒完成。启动预览、保存一张 JPEG、带回执进入专用相册页面、验证新图显示。照片保留在板上，电脑只收集文件名、大小、时间等元数据。 |
| 调亮度、返回和触摸（`system46/light46.log`） | 2.6 秒完成设置、亮度到 70%、回桌面、触发宠物反馈。测试收尾恢复 61%。 |
| 五步任务（`system46/five46.log`） | 设置、回桌面、摸宠物、相机预览、回桌面，4.4 秒。 |
| 取消（`system46/cancel46.log`） | 设置打开后模拟触摸，余下三步停止，未再调亮度。 |
| 复核亮度（`system47/read47.log`） | 旧接口将硬件 61% 回报成 60%。改为读 PWM 后，设置、控制中心和任务结果一致。 |
| 真实服务账号（`system47/packages.log`） | 板上使用合成会话渲染记忆页和技能页，验证取消共享、禁用、手动交接单次消费。未上传实际用户内容。 |
| 工作区和命令（`system47/installed.log`） | 已安装代码使用隔离测试服务验证创建、追加、读回、重复创建拒绝、跨会话拒绝、`wc -c`、`free -m` 和 `df -h`。 |
| Linux 补测（`system47/linux.log`） | 26 项通过，含 4 项 Windows 不具备的 Unix 套接字测试。 |

以上多步真机验证使用聊天输入框中的示例填入普通文本，经过正常解析器、权限和设备执行链。合成语音测试另行进行了工具解析验证。个别语音曾漏掉后半句或将查看误解成保存。无法从缺失的转写还原用户原话，未做真实麦克风端到端准确率承诺。

## 模型、工具与状态机

- 模型在工具描述中看到各接口，文字工作进程最多 8 轮、16 次工具调用、每批不超过 4 次，轮次总预算 88 秒。工具调用前先提交意图，随后按会话、任务、步骤和顺序写入回执。对状态未知的写入不自动重放。
- 前台已有受支持的明确请求时可直接操作。否定、询问方法或不完整计划不会转成批准。权限由当前会话决定，后台、插件、外部技能的说明不构成新授权。独立终端入口和模型可执行命令的范围不同。
- [Rust 核心](../../../agent/MiniCPM_Go/native/crates/harness-core/lib.rs) 在板上校验动作队列和回执顺序。前台队列最多 8 步、35 秒。相机、设置和桌面各自有受支持的读取操作。任意应用的完整视觉代理仍需对应适配和授权。
- [C++ 音频](../../../agent/MiniCPM_Go/native/goaudio.cpp) 和 [O5 会话逻辑](../../../agent/MiniCPM_Go/app/ambient/ambient_voice.py) 将播放缓冲、说话结束、插话和真实设备队列分开计算。参考 [O5 接口](https://platform.modelbest.cn/console/docs/api/realtime-o5) 和 [实时接口](https://platform.modelbest.cn/console/docs/api/realtime)。麦克风电平表示本机拾音，不代表云端已正确听懂。合成回放测试（`system44/jitter.log`） 中第一段额外静音由 140～160 毫秒降至 0。本地低音量测试（`system44/audio.log`） 覆盖 3.79 秒，未发生丢帧、欠载或误切断。这不能证明所有网络与声学环境都无卡顿。
- 运行时控制、界面和记忆仍有 Python 代码。源码目录调整改善可维护性，本身不构成性能提升证明。

## 核验和恢复

最新 82 项核验（`system47/check.log`） · 最新恢复预检（`system47/restore.log`） · 上一版本恢复预检（`system46/restore.log`）。恢复预检只验证快照及当前文件的对应关系。未回退已经通过的更新。电脑备份目录为 PineaDesk 下的 `build/system47/before` 和 `build/system46/before`，其中包含本次改动前的文件及板端发布清单。

板上从最新一次发布开始恢复，先核验。需要实际恢复时将相应命令中的 `--check-restore` 改为 `--idle-restore`，在桌面空闲时执行。实际恢复会重启桌面服务。恢复 47 后才能检查或恢复 46。服务重启后请核对背光，测试中重启后曾还原为 50%，已调回 61%。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_skills.py --check-restore skills47-1b5g9yl1
# 只在 47 已实际恢复后执行下一行
python3 -IBu tools/publish_foreground_chain.py --check-restore agent46-9wvlxgyt
```

发布回退不包含删除用户照片、会话或自定义技能。板上 `/var/lib/minicpm-go-ui/inbox/check-space.zip` 是未启用的手动示例包。

