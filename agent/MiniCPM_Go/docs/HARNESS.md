# MiniCPM Go 的会话与工具执行

当前实时语音入口、设备绑定和回执处理见[语音协作说明](voice_dispatch.md)。

## 参考和实现

本项目独立实现了 [dsh-Go](https://github.com/ccch1mneyyy/dsh-Go) 的部分会话交互和执行流程。参考目录在 ../../../reference\dsh-Go。没有打包 Android 应用、原引擎、原图标或官方预装程序。

| 阅读的 dsh-Go 部分 | 在本项目中的落点 |
| --- | --- |
| README.zh.md、架构文档、docs/guide/zh 中对话、功能清单、智能体、终端、工作区和定时任务章节 | 板上为主要工作区。电脑是可选的协作端。 |
| app/lib/ui/chat 下的 chat_header、empty_state、composer 与 voice_controller | app/chat_ui.py、panel.py 和 main.py。顶部是会话和模型，底部是语音优先的输入栏，侧栏打开最近会话、文件和任务。 |
| 会话状态、通话桥接、工具交互及审批卡 | app/live.py、protocol.py、harness.py、schema.py。语音和文字共用工具与事件记录，可在通话中审阅、批准或拒绝。 |
| runtime/patches/dsh-agent-loop.diff 和 bridge 中的 agents/hub.js | native/crates/agent-runtime/src/lib.rs 负责 HTTP、令牌检查、调度和子进程。native/main.cpp 与 actions.hpp 负责任务、文件和动作校验。native/store.hpp 用 SQLite WAL 持久化。 |
| 后台任务、会话分支、任务进度和文件引用 | worker.py 的短进程、事件表和任务表。UI 重开时从数据库复原。会话分支复制消息。后台模型任务串行执行。 |
| 设备操控指南、PhoneTaskDriver 和 MainScreenDriver | app/gestures.py 校验动作，app/gesture_runner.py 识别目标进程并派发点按与滑动。切换应用前在本机确认。详见[后台与屏幕操作](AUTOMATION.md)。 |
| 终端、工作区、技能和定时任务 | app/terminal_ui.py 和 terminal_worker.py 提供[受限终端](TERMINAL.md)。app/productivity.py 管理[计划、技能、搜索和自动化](PRODUCTIVITY.md)，通过本机服务调度。 |
| 宠物及任务状态提醒 | app/pet.py 在聊天和[宠物小屋](PET.md)内呈现伙伴。后台任务的结果由本机服务保存，回到应用即可查看。 |

## 一轮对话

1. 点语音时用个人 Key 向 MAP 建立 WSS 会话。在队列释放后发送系统提示、近期对话片段、合成音色和工具定义。收到 session.created 才打开录音。普通 4.5 轻聊不会注册工具。
2. 默认每秒提交一份 16 kHz 浮点 PCM。视频模式每秒额外发一帧 JPEG。扬声器播放期间暂时对麦克风输入做静音处理以减少回声。触摸打断可以停止本地播放。没有专用回声消除算法，实机打断体验仍需现场确认。
3. 只执行已完成的工具请求。名称和参数受 schema 限制，调用只走本机的受限令牌。前台的管理令牌用于记录、人工审批等操作。请求绑定会话编号。文字模型发出的请求还绑定在运行中的父任务上。
4. 同一实时连接里按调用编号去重，同一轮中的相同副作用请求也会合并。文字模型用同一套动作校验和审批。模型只能看到工具返回的数据，不能调用任意系统程序。
5. 写文件、重命名、归档、打开应用、模型委派和周期任务进入 review。用户在界面确认前不会执行。电脑动作进入 pc_wait，只能在电脑端确认。完成后通过 input.tool_result 或 input.standalone_event 返回。任务卡和历史记录由本机 SQLite 保存。
6. 助手的最终文字与用户指令、笔记、结果显示在同一会话。切换会话会结束当前前台语音连接，防止历史串到另一个工作区。退出前台会释放普通通话设备。已入队任务由系统服务接管。「后台语音」需要单独启动和确认，最多 180 秒，绑定启动时的会话，不注册切换会话或修改计划的工具。

## 资源和测试

### 0.4.1 启动与响应

安装时预编译应用模块。启动时先显示本地 PNG，首个聊天界面提交后才查询可打开的应用。启动图加载失败时仍可进入首页。Rust 主循环改为通过 poll 等待本地请求或调度时间到达，消除了每次请求最多 45 毫秒的固定轮询等待。切换前先结束正在使用的前台音频。板上通过原有 33 项测试及新增的 3 项启动测试，另通过隔离数据流程和离线模型检查。见[启动测量](STARTUP.md)。

### 0.4.0 实测

在 MaixCAM2 固件 1.1.12 上收集的单次结果。常驻进程和前台测试进程的数字分别测量，二者均不能代表整机峰值。

| 场景 | 结果 |
| --- | --- |
| 板端自动化测试 | 33 项单元测试全部通过。隔离工作区的流程测试和离线模型接口测试也已通过。 |
| 后台任务服务 | 开机启动，以 minicpm-go 运行。一次空闲测量的常驻内存为 4912 KiB，约 4.8 MiB。 |
| 后台语音生命周期 | 使用相同的 systemd 隔离设置，在设备占用目录写独立的测试标记。确认降权、密钥目录只读、音频组、本机通信、倒计时与清理。未开启真实麦克风。 |
| 已安装服务的任务测试 | 终端审批、结果隐藏、进度、排队暂停与恢复、取消、跨会话查询、搜索和拒绝手势请求均通过。 |
| 真实屏幕 | 独占测试验证点按和滑动。在桌面空闲时，用测试脚本打开跑分，再由正式手势执行器切换模式并返回。目标日志确认模式切换，桌面重新获得触屏，未开始跑分。界面确认按钮通过模拟触摸测试。 |
| 已安装前台与 MAP | 使用合成 PCM、个人 Key、真实 MiniCPM-o 5 和隔离数据库，记录一条笔记并收到语音答复，界面停止后资源释放。前台测试进程峰值 72044 KiB，不含真实显示与音视频硬件。 |
| 未覆盖 | 实体录音和播放、回声、相机实拍、实时视频、其他手势目标、长时间稳定性。 |

在板端源码暂存目录执行以下离线检查。最后一条用于已安装 0.4.0 且配置过 Key 的板子，要求 root 启动临时单元，不写正式会话，不接触音频设备。

```sh
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B tests/background_probe.py --no-audio
```

### 0.3 历史基线

以下结果保留用于与本次改动比较。

| 项目 | 结果 |
| --- | --- |
| 0.3 版本板端服务，含 SQLite、Rust、C++ | 测试进程 VmRSS 5024 KiB，VmHWM 5064 KiB |
| 从安装位置加载的前台，模拟音频设备、真实 WSS 和触屏点按逻辑 | 峰值 69316 KiB，不含真实显示、音频驱动、相机缓冲和后台服务 |
| 合成音频 → MiniCPM-o 5 → 工作区工具 → 会话 | 记录一条笔记并收到语音回复。安装版完成关停和资源标记清理 |
| 4.5 轻聊 | 收到 listen、text 和 audio，保存助手文字，不执行工具 |
| 文字、视觉、OCR 与 Jev | 使用合成文字图和测试数字分别调用两个文字模型、两个视觉模型、文档解析和候选评分，均获得有效结果 |
| 浏览器与板端 | 经 SSH 回环代理验证网页、会话、应用、任务、文件、历史及系统状态接口。浏览器交互测试使用模拟数据 |
| 尚未实测 | 实体麦克风、扬声器音量与回声、相机实拍、实时视频、手指触控、实际切出到其他应用、长时间运行稳定性 |

## 会话和模型回归测试

在板端源码暂存目录运行以下命令。前两项离线测试不使用个人 Key。后四项会向 MAP 发起真实请求，有费用。实时测试使用项目内的合成样本，不打开硬件，不写入正式工作区。

```sh
python3 -B tests/smoke.py
python3 -B tests/model_contracts.py
python3 -B tests/model_contracts.py --map
python3 -B tests/live_roundtrip.py
python3 -B tests/live_roundtrip.py --casual
python3 -B tests/installed_chat.py --map
```

## 开发资料

- [松果 CAM 开发指南](https://github.com/TheNight-Watch/pineacam-docs)和[设备介绍](https://openbmb.cn/docs/hardware/pineacam/introduction)
- [MAP 模型与价格](https://platform.modelbest.cn/console/docs/models)、[文本接口](https://platform.modelbest.cn/console/docs/api/chat)
- [实时音视频](https://platform.modelbest.cn/console/docs/api/realtime)、[MiniCPM-o 5 实时协议](https://platform.modelbest.cn/console/docs/api/realtime-o5)
- [文档解析](https://platform.modelbest.cn/console/docs/api/document-parse)、[OCR 核验](https://platform.modelbest.cn/console/docs/api/ocr-jev)
