# dsh-Go 核心框架导读

从聊天页提交「写个程序，运行后根据结果操作设备」时，最先要追踪的是 **谁持有会话、谁执行代码、谁证明设备状态**。看清这三处才能判断一次任务是否完成。

## 范围与证据

阅读的是电脑上的 [dsh-Go](../../../../reference/dsh-Go) 修订 `b3922cc8ae6c` 和相邻的 [deepseek-harness](../../../../reference/deepseek-harness)。已逐文件索引 12,519 个 Git 跟踪项，按扩展名和路径启发式归类为 3,982 个源码、4,606 个测试、17 个生成文件、2,411 个文档或数据文件和 1,503 个二进制文件。第二轮校对 8,605 个源码、测试和生成文件的摘要，提取 29,816 处库内显式引用。人工逐段核读下面的入口、运行时和相关测试。其余模块如论坛、主题、翻译、第三方库等未逐行通读。未用手机 APK 进行对照运行。

- [按模块找实现](dsh-source/areas.md) · [逐文件索引](dsh-source/inventory.tsv) · [引用文件与行号](dsh-source/imports.tsv) · [统计口径](dsh-source/modules.json)
- 在项目根目录依次执行 `python -B tools/index_dsh.py` 与 `python -B tools/dsh_imports.py` 可按当前检出重新生成。[扫描器](../tools/index_dsh.py)和[引用提取器](../tools/dsh_imports.py)仅分析文本，不会启动参考项目。引用统计不包括所有动态加载、RPC 与 Cordis 注入。
- [Android 构建脚本](../../../../reference/dsh-Go/runtime/build-runtime.sh#L45) 默认安装 DSH 0.3.0-rc.2 的 npm 发行包，再按 [series](../../../../reference/dsh-Go/runtime/patches/series) 选取平台补丁。本机[上游循环包](../../../../reference/deepseek-harness/packages/core/agent-loop/package.json#L4)为 0.3.0-rc.4。下文标注「上游」处用其解释实现，具体手机行为仍需对照 rc.2 补丁和安装版本。

## 普通任务从哪里开始

| 阶段 | 可复查的源码 | 对执行结果的含义 |
|---|---|---|
| 前台 | [main.dart](../../../../reference/dsh-Go/app/lib/main.dart#L27) 加载启动状态、语言和目录，再由 [ChatState.send](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L1444) 进入提交逻辑 | 聊天页负责整理输入、附件和发送状态。用户无需先选某套动作。 |
| 提交 | [客户端 prompt](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L467) 通过 `session/prompt` 传输 sessionId、requestId、mode、文本、图片与附件回执 | 同一请求重试沿用 requestId。拿到 ID 只说明提交阶段结束。 |
| 排队 | 上游 [SessionCommandController.prompt](../../../../reference/deepseek-harness/packages/api/session-controller/src/commands.ts#L345) 查重和分派，手机 [inbox 补丁](../../../../reference/dsh-Go/runtime/patches/dsh-agent-loop.diff#L33) 跟踪具体的消息 | steer 影响后续步骤，followup 进入后续回合。插话、追问回答和取消须有目标 ID。 |
| 选择 | 上游 [ReactLoopAgent](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts#L295) 在每一步准备模型和工具，[请求准备](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts#L594) 检查模型选择，[工具分支](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts#L568) 提取结构化调用 | 模型写在消息里的示例代码仅是文字。要真正执行需产生工具调用。工具结果与新增上下文影响下一步。 |
| 分派 | 上游 [pipeline](../../../../reference/deepseek-harness/packages/core/tools/src/pipeline.ts#L305) 校验权限、参数与取消状态，[batch](../../../../reference/deepseek-harness/packages/core/tools/src/batch.ts#L240) 将调用与结果成对记录 | 每个工具调用有 callId。独立读取可并发，依赖程序输出的设备操作必须等输出返回。 |
| 执行 | 上游 [文件写入](../../../../reference/deepseek-harness/packages/fs/tool-fs/src/write.ts#L110)、[Bash](../../../../reference/deepseek-harness/packages/shell/tool-bash/src/index.ts#L589)、[本地执行](../../../../reference/deepseek-harness/packages/shell/bash-local/src/index.ts#L192)、[子进程](../../../../reference/deepseek-harness/packages/subprocess/subprocess-local/src/spawn.ts#L475) | 代码经文件系统写入，命令交给执行主机。读取 stdout、stderr、退出状态和超时信息后，模型能修改并重跑。后台启动需要继续取结果。 |
| 交互 | [提问回答与审批](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L743)、[同步事件](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L1383)、[聊天投影](../../../../reference/dsh-Go/packages/dsh_client/lib/src/transcript.dart#L377) | UI 可离开并重新订阅。断线后的第一件事是读回记录，不能重发可能已生效的操作。 |

### 终端存在三种路径

模型的 Bash 工具在运行时启动子进程。手机用户打开的 [交互终端](../../../../reference/dsh-Go/packages/dsh_client/lib/src/terminal_api.dart#L1) 使用 retain、attach、snapshot、write、resize 和 ack，最新连接持有输入权。远程主机与附加执行主机另有[传输适配](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/exec-hosts/subprocess.js#L60)。追踪文件时要先确定命令在哪台机器的哪个目录执行。Android [Direct 适配](../../../../reference/dsh-Go/runtime/direct/processes.mjs#L54)还会区别直接运行的程序和交给 guest 的命令。

### 手机操作需要独立证据

[屏幕循环](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_loop.dart#L222) 先读取当前页面，再处理模型给出的动作或完成声明。第 289–314 行检查完成证据、待验证写入和动作预算。第 348–388 行处理需要复读的操作、后置条件与连续失败。原生层发出点按后仍须确认界面变化。[核验测试](../../../../reference/dsh-Go/app/test/phone/operator/phone_operator_verification_test.dart#L187)明确覆盖「写入结果不确定时只读取，不重复点按」。

在板上，Python 程序打印「已打开设置」只能算 stdout。只有桌面实际报告了设置页、亮度和回到桌面的记录，才能确认该工具生效。现版仍把几个动作封装在一个工具里。任意页面的控件枚举、重新观察和下一次点按尚未统一接入普通聊天。

## 三种容易混淆的任务

| 通道 | 核心代码 | 行为 |
|---|---|---|
| 普通对话 | [prompt](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L467) | 一条用户消息，运行多轮模型与工具，工具选择随观察改变。 |
| 持续目标 | [GoalDock](../../../../reference/dsh-Go/app/lib/state/goal_dock_state.dart#L97)、[goals API](../../../../reference/dsh-Go/packages/dsh_client/lib/src/goals_api.dart#L315)、上游 [round driver](../../../../reference/deepseek-harness/packages/goal/goal-round-driver/src/index.ts#L145) | 目标含编号、修订号、轮次预算、active/paused/blocked/complete 状态。自动继续的 armed 状态只在进程内生效。保存会话后再检查新消息和子任务，每次只预订一轮。 |
| 专门的陪伴任务 | [task-service](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/companion/task-service.js#L2)、[task-store](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/companion/task-store.js#L329)、[task-model](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/companion/task-model.js#L5) | 笔记转待办、查找草稿、比较草稿和票据制表有固定处理器。辅助模型流拒绝工具调用。把这条路径移植成通用聊天会限制模型能采取的行动。 |

上游 [pre-step](../../../../reference/deepseek-harness/packages/goal/goal-round-driver/src/index.ts#L372) 在等待其他钩子前后均校验目标版本和轮次，避免目标已暂停或被改写时执行旧操作。持久化的 active 不会绕过[进程启动时停用自动继续](../../../../reference/deepseek-harness/packages/goal/goal/src/index.ts#L259)。这解释了为何「退出页面后继续任务」「重启后可恢复」「无限制自动重复执行」是三件不同的事。

## 深入阅读

- [聊天、语音、权限、手机操作与断线](DSH-APP.md)
- [上游引擎、Android 补丁、文件与终端](agent_references.md)
- [多后端、团队、通信和恢复](DSH-HOST.md)
- [技能、记忆与插件](DSH-CONTEXT.md)
- [MiniCPM Go 这一版的行为、真板测试和差距](terminal_execution.md)
