# 实时聊 · 宠物说话字幕

在桌面点宠物气泡，打开「云端陪伴 → 实时聊」。确认环境适合后，点「同意并开始」。宠物回答时，取景框下方会自动显示名字和两行字幕。长句会向上滚动，回复结束后保留约 8 秒供阅读。按「打断回复」或结束通话会清空字幕。

合成画面中的月薪喵（`system36/speaking.png`）

滚动效果（`system36/subtitles.gif`） · 长句示例（`system36/scroll.png`） · [5 分钟通话与动作说明](o5_video.md)

## 哪些话会显示

[MiniCPM-o 5 普通双工协议](https://platform.modelbest.cn/console/docs/api/realtime-o5)提供倾听、回复文字和语音事件。字幕直接使用模型回复的文字，按片段出现，时间可能略早于语音。无需再调用一次模型。此次实测没有收到用户语音转写，屏幕只显示宠物的话。未单独把麦克风数据送给其他语音识别服务。

[语音进程](../../../agent/MiniCPM_Go/app/ambient/ambient_voice.py)只通过本次通话的本机双向套接字发送当前文字，最多保留最近 160 个字符。遇到拥堵只等待发送最新一段，避免卡住音视频。[桌面接收端](../app/buddy_io.py)过滤无效数据，打断后丢弃排队中的旧字幕。[通话控制器](../app/buddy.py)不把字幕存入宠物记忆、聊天记录或日志。仅当收到明确的用户转写字段时才显示「我」。

[字幕绘制](../app/buddy_ui.py)按实际字宽断行，只缓存当前一条字幕的像素，不把字幕放入通用界面缓存。[原生合成](../native/raster.h)在同一遍输出中组合取景、宠物和字幕。字幕区域共 640 × 101 像素，占 193,920 字节，结束时释放。

## 开发板验证

- 合成音视频联调（`system36/captions.log`）单次 25.02 秒，25 组音视频，2 次宠物回复均收到语音和字幕。两轮字幕分别包含预期的蓝色和红色关键词。第一段字幕到达接收端分别比第一段非静音音频早 485 毫秒和 415 毫秒。这是进程接收时间，未测量屏幕与扬声器的物理时差。18 次倾听事件中未收到用户转写。没有使用真实收音、实拍上传或外放。
- 离线联通测试（`system36/bridge.log`）通过真实 Unix 套接字把合成文字送入桌面控制器，验证分段、打断、恢复、自动隐藏和退出。可在板上发布目录运行 `python3 -IBu tests/qa_caption.py` 重现，不消耗积分。
- 桌面测试 192 项（`system36/units.log`）和音视频测试 27 项（`system36/go-units.log`）均通过。授权页检查（`system36/physical.log`）仅预览后返回，没有开始真人通话。
- 预检（`system36/preflight.log`） · 安装（`system36/install.log`） · 当前版本（`system36/check.log`） · 备份核验（`system36/restore.log`）

## 恢复

电脑上 `build/system36/before/` 保留了修改前的五个文件和清单。板端已核验 40 个文件，未实际降级。在开发板进入 `/root/pinea-v022-session/desk`，可执行以下只读检查。

```sh
python3 -IBu tools/publish_live_captions.py --check
python3 -IBu tools/publish_live_captions.py --check-restore caption36-i_biyw10
```

如需恢复到 v35 无字幕版本，先结束通话并回到空闲桌面，在上述目录执行 `python3 -IBu tools/publish_live_captions.py --idle-restore caption36-i_biyw10`。该操作将重启桌面。
