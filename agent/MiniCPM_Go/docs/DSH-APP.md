# dsh-Go 的聊天提交、手机操作与会话恢复

对松果 CAM 最值得复用的设计是把**用户表达的目标、模型建议的下一步、设备确认的结果**分开存放。输入框递交整句话，主机接管回合。用户只需在聊天页看进度、补充要求或停止。应用切换后，界面从记录中恢复进度，不按历史重做操作。

## 版本和阅读边界

本次使用[本地 dsh-Go 仓库](../../../../reference/dsh-Go)，Git 提交 `b3922cc8ae6c64860fbfc3e5ea7df68d555b1356`。核对时 `git status --porcelain -- app/lib packages` 为空。下文行号均相对于这个提交，除非注明是 MiniCPM Go。

- `app/pubspec.yaml:19–23,57–60` 显示应用版本为 `2.1.0+1`，构建号为占位符。`packages/dsh_client/pubspec.yaml:7` 与 `packages/dsh_remote/pubspec.yaml:7` 都是 `0.1.0`。`runtime/patches/pins.json:11–14,1637` 有面向 `0.3.0-rc.2` 的引擎补丁及平台补丁集。三种版本号各自独立，不能据此断言手机实际安装的引擎版本，也不能拿上游开发分支替代该快照的协议。
- **脚本索引**使用 `git ls-files -z -- app/lib packages` 列出跟踪文件，逐文件读取字节，对 `.dart` 按 `splitlines()` 计行，含测试、生成物和第三方代码。再按函数、事件名、RPC 端点搜索调用关系。
- **人工核读**集中在下文列出的方法体、调用点、协议字段、条件分支和部分测试断言。另查 Android 原生入口，核对 Dart 桥与设备执行是否相接。未逐行读完索引中的所有代码，尤其未通读 `dartssh2`、`dsh_tavern`、翻译生成物及无关测试。未启动 Flutter、访问外网或运行真机测试。本文列出的测试是源码证据。

| 索引范围 | 跟踪文件 | Dart 文件 | Dart 行 |
| --- | ---: | ---: | ---: |
| app/lib | 2,265 | 1,599 | 846,336 |
| packages/dsh_client | 370 | 302 | 133,055 |
| packages/dsh_remote | 116 | 88 | 25,588 |
| packages/dartssh2 | 206 | 172 | 37,315 |
| packages/dsh_tavern | 603 | 511 | 250,317 |
| 合计 | 3,560 | 2,672 | 1,292,611 |

下文使用短路径，方便在本地按行号定位。

| 前缀 | 目录 |
| --- | --- |
| `A/` | [app/lib/](../../../../reference/dsh-Go/app/lib) |
| `C/` | [packages/dsh_client/lib/src/](../../../../reference/dsh-Go/packages/dsh_client/lib/src) |
| `R/` | [packages/dsh_remote/lib/src/carrier/](../../../../reference/dsh-Go/packages/dsh_remote/lib/src/carrier) |
| `O/` | [app/lib/phone/operator/](../../../../reference/dsh-Go/app/lib/phone/operator) |
| `K/` | [Android 原生 phone/](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone) |

## 从普通聊天到主机执行

1. [Composer._send](../../../../reference/dsh-Go/app/lib/ui/chat/composer.dart#L375) 检查连接、会话就绪与忙碌状态，再回调 `onSend`。`A/ui/chat/chat_screen.dart:2501–2544` 绑定到页面的 `_send`。
2. `A/ui/chat/chat_screen.dart:747–827` 读取输入、附件、引用及生成模式。无附件、无引用且不在媒体生成模式时才分流斜杠命令。等待 `_ensureSession` 和 `waitForSync` 后重新核对客户端、连接代次、草稿归属、正文、附件和引用。等待时改字或切换会话会取消这次提交。
3. `A/ui/chat/chat_screen.dart:828–921` 若仅有一个待答问题且符合发送条件，直接 `chat.answer`。其余消息经 `_sendVersionPrompt` 进入 `ChatController.send`。失败时 `_giveBack` 只向原主机的草稿归还文字、附件和引用，不覆盖新输入。
4. [ChatController.send](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L1444) 在 `1444–1495` 分配 `requestId`，生成本地待发送消息。空闲时立即提交；正在执行的回合收到普通新消息会转为 `steer`。用户也可选择 `queue` 排队或 `interrupt`。在 `1518–1556`，打断会等待旧回合收尾。停止失败且连接仍有效时转为插话。
5. `A/state/chat_state.dart:1777–1873` 先提交文件，再由 `_deliver` 复核来源，调用 [DshClient.prompt](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L467)。`C/session_api.dart:461–495` 给普通会话发送 `session/prompt`，请求含会话 ID、请求 ID、投递模式和文本、图片或文件回执。子智能体经父会话路由。RPC 成功只证明进了收件箱。
6. `A/state/chat_state.dart:1565–1586,1777–1782` 根据用户消息回显、收件箱及认领记录核实接收。结果不明时为同内容与相同附件 ID 保留请求 ID。只有主机明确拒绝图片能力时才把图片改作文件投递。上传与消息去重是两件事。

**长期目标是单独的控制能力。** `A/ui/chat/chat_screen.dart:1608–1652`、`A/state/chat_state.dart:1186–1215` 和 `C/session_api.dart:947–960` 表明，被主机命令表识别的 `/goal` 走 `commands/execute`。虽然 `C/goals_api.dart:315–370` 提供 `createGoal` 等接口，本快照在 `app/lib` 中未找到直接调用 `createGoal()` 的地方。普通输入无需先建长期目标。

`C/goals_api.dart:264–300` 的 `foldGoalProjection` 从快照和后续 `goal/change`、同目标的后续回合重建进度，旧主机没给目标投影则使用已载日志。`A/state/goal_dock_state.dart:133–215,256–336` 分开处理日志中的目标修订与当前主机是否可继续运行。用户通过 `A/ui/chat/dock/goal_sheet.dart:34–51,233–241` 编辑、暂停、恢复或清除目标。

## 语音和小屏交互

- **听写**由 `A/ui/chat/chat_screen.dart:418–420,1069–1077` 将语音控制器接到输入框。`A/ui/chat/voice/voice_controller.dart:689–700,750–776` 分别更新音量、临时文字和最终文字，空结果可以恢复草稿。
- **通话**由 `A/speech/call/voice_call.dart:419–490` 的 `_recognize` 独立转写话音，忽略短于 350 毫秒的片段，丢弃过期结果并区分附和与真正插话。原话保存在 `_heard`，可按模式选择附带语音提示或上次打断位置。`_cutIn` 在 `535–550` 停止播放并中断尚未结束的回合。`A/speech/call/chat_call.dart:58–80,118–123` 再走普通会话的 `chat.answer`、`chat.send` 或 `cancel`。
- **局部刷新**依靠 `A/ui/chat/chat_screen.dart:1861–1887` 只订阅页头和输入条所需字段。`A/ui/chat/chat_list.dart:470–482,896–897,1087–1113` 由列表订阅完整聊天数据，结合 `A/ui/chat/chat_rows_cache.dart:80–102` 的 `_reuseTail` 保留历史行身份，流式草稿只更新变化区。状态变化可能影响历史行时仍会清缓存。

松果 CAM 的 O5 工具回包里，模型填写的 `utterance` 与独立输入转写具有不同来源。建议把音量、已上行、已转写、已提交分别显示。允许自动操作时应以当前输入对应的原话为依据，不能把上次回答、提示词或模型生成的工具参数当作新的操作授权。若得不到可信的当前回合文本，可让用户在原聊天页修订并发送。

## 手机操作从哪里来

本节追踪的是 Android。其他平台要单独验证。`A/app.dart:228–237` 只在 Android 订阅 `phoneOperatorBridgeProvider`。普通工具、可选择的快速操控模型、已录制技能回放分别有独立入口。

| 阶段 | 核读的代码 | 实际行为 |
| --- | --- | --- |
| 选工具 | `K/PhoneGuest.kt:127–129`、`K/PhoneToolCatalog.kt:323–336`、`K/PhoneControl.kt:270–287,301–305` | 简单操作直接调原生工具，连续跨屏目标可调 `task(goal,hint?)`。`task` 经 `operatorBridge.admit`，回放经 `replayWork`，其余工具交给 `nativeToolWork`。未配置操作模型时快档不可用。 |
| 绑定会话 | `A/state/phone_operator_settings.dart:7–24,29–44`、`A/state/phone_operator_state.dart:32–80` | 空配置让主模型负责操作。快档只保存模型和路由标识。桥绑定本地连接及其代次，连接或模型配置改变时失效。 |
| 初始读屏 | `K/PhoneOperatorBridge.kt:69–79,136,340–385`、`K/PhonePlugin.kt:365–418` | 原生先读不含图像的屏幕，带调用 ID 和剩余时间经 `dsh/phone/operator` 发 `operatorStart`。反向支持 `operatorStep`、`operatorAbort`。 |
| 创建执行上下文 | `O/phone_operator_bridge.dart:45–75,88–150,165–217` | `_receive` 校验调用、会话与截止时间，拒绝重复 invocation。符合条件时可提前启动应用。单次快档上限 32 步，同时受剩余时间约束，历史仅接收已确认动作名。 |
| 模型观察 | `O/phone_operator_bridge.dart:217–255`、`O/phone_operator_legacy.dart:79–103`、`O/phone_operator_context.dart:238–270` | 模型支持图像时才考虑对弱文本界面补读。图像绑定到具体观察。上下文保留最近两个屏幕的文字，采集数据在下一轮传一次，拒绝读取时清理相关信息。 |
| 解析与执行 | `O/phone_operator_stream.dart:6–31,35–85`、`O/phone_operator_plan.dart:44–80`、`O/phone_operator_legacy.dart:311–331` | 按行解析 NDJSON，逐步交给执行器，同一条记录只能是 `do`、`done` 或 `handoff`。动作包括打开、点按、输入、滚动、按键、等待、采集和读屏。旧宿主按能力走兼容路径。 |
| 核验回执 | `O/phone_operator_run.dart:39–75,89–135`、`K/PhoneOperatorBridge.kt:433–448` | 支持原生 `run` 时，一条模型步骤提交一个原生动作。核对主屏或后台屏、步骤编号、动作、跳过与完成状态、应用标识及后屏。未确认写入时保留未知状态。 |

[runPhoneOperator](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_loop.dart#L156) 的内层会依次执行同一轮模型输出的多个动作。以下三点决定任务是否真正完成。

1. `O/phone_operator_loop.dart:285–324,348–369` 收不到操作回执就交还控制，不重发。待验证写入只准读或等，要求同应用、同屏幕路线、同预期条件。验证后丢弃旧计划中剩余的写操作。
2. `371–427` 找不到目标、歧义、超时或条件失败会放弃后续步骤并重新观察。同一失败连续三次或满足计数条件的重复屏幕连续三次会停止。只读观察不会简单地被当作无进展操作。
3. `288–296` 的完成声明必须能通过 `O/phone_operator_context.dart:149–187` 的当前屏幕证据校验。重绑行号时必须唯一匹配。`O/phone_operator_bridge.dart:261–269` 可把已确认步骤交回主模型。`isError:false` 也可能是尚未完成的交接，不能单独拿它显示“已完成”。

## 权限与工具执行

本地源码没有支持“dsh-Go 默认在所有场景自动批准”的结论。至少有三种独立决策。

- **新会话命令权限**。 `A/state/settings_state.dart:23,264` 的 `autoApproveCommands` 默认关闭。`A/ui/features/permission_page.dart:48–64,96` 处理预设选择与风险提示。`A/state/sessions_state.dart:673–729` 的 `createForConnection` 仅当调用者允许、本机连接、未进入安全模式并显式开启此设置时，才尝试设置 `danger-full-access`。预设不可用时保留主机默认值。
- **本对话都允许**。 `A/state/chat_state.dart:1121–1168` 以事件 ID 去重，逐条发 `allowOnce`，失败则把卡片还给用户。`C/session_api.dart:743–750,789–802` 经 `$events/result` 应答。普通客户端只对明确失效的事件流标识有限重试。
- **本机操作与系统授权**。 `A/phone/phone_approval.dart:6–22` 和 `A/notify/answer_native_request.dart:4–19` 限定原生卡片只能在展示时的连接代次回答一次允许或拒绝。Android `K/SafetyGate.kt:406–435,438–472,485–500` 另行处理本次操作、任务授权、拒绝和超时，并过滤受保护屏幕。聊天命令预设不等同于摄像头、读屏或终端授权。

## 技能和记忆的边界

- **会话技能。** `C/features_api.dart:309–328,576–594` 的 `listSkills` 按会话取 `skills/list`，保留 `modelInvocable`。`A/ui/features/skill_use.dart:92–135` 在需要时切换到技能所属工作区，通过 `A/state/composer_insert.dart:25–45` 预填 `/name`。`A/state/commands_state.dart:20–22,179–193,306–321` 区分应用命令、主机命令和技能。技能名与参数作为用户消息交给主机加载，手动可用和模型可主动调用必须分开。
- **手机回放。** `A/state/phone_skill_use.dart:17–46` 保存原客户端、代次、会话与选择修订。`A/ui/features/phone_skill_use.dart:59–95` 核对所选应用和技能修订后准备一次调用，失效即撤销。`A/ui/chat/chat_screen.dart:345–368` 的 `_sendPhoneSkill` 以 `queue` 方式发送，递交前再次检查来源，不消耗普通输入或引用。
- **伙伴记忆。** `A/companion/companion_agent.dart:579–617` 分开传递当前指令和较早对话。`A/companion/companion_memory.dart:847–899` 的 `selectForAgent` 按角色、控制修订、明确输入选择记忆。向量不可用时走文本选择，屏幕观察额外限制故事匹配。`C/companion_memory_scope_store.dart:43–59` 过滤范围、有效性及失效引用。这部分属于伙伴路径，不能据此推断所有普通聊天都自动使用伙伴记忆。

## 断线、重启和恢复

| 情况 | 处理方式与代码依据 |
| --- | --- |
| 切到其他页面 | `A/state/chat_state.dart:653–670` 给离开页面的会话保留 60 秒。仍在执行、有待确认发送或本会话自动批准时继续保留。该计时是客户端观察者寿命。 |
| 连接中断 | `A/state/chat_state.dart:846–869,899–955` 重新订阅，开启 `includeSyncEvents`。只有应用了新快照才算同步成功。`C/session_api.dart:1305–1314,1383–1448` 要求每个新订阅先拿快照，补齐持久历史，忽略已处理的序号。同步模式下持久事件跳号、流式草稿修订断档都会触发重新同步。 |
| 重建聊天页 | `C/transcript.dart:377–413,709–738` 的 `ChatTranscript.apply` 及事件归并逻辑把收件箱、日志、未完成草稿和工具回执恢复为页面数据。`A/state/chat_state.dart:953–978` 对重新入队的认领记录恢复等待状态。 |
| 主机重启 | `A/state/auto_resume_state.dart:10–29`、`A/ui/shell/auto_resume_banner.dart:24–46,167–177` 和 `C/session_auto_resume_api.dart:106–179` 通过 `sessionAutoResume/watch` 展示可恢复项。用户选择后只提交一次 `decide`。接受决定和实际恢复有独立反馈；缺少可选端点时隐藏能力，其他错误仍上报。 |
| 远程响应过大 | `R/remote_endpoints.dart:6–28,85–89,122–176` 和 `R/tunnel_carrier.dart:428–444` 对可重读端点单独列白名单。响应太大时允许部分只读操作切换传输方式；提交消息、执行命令和决定恢复不会因此重发。 |

## 给松果 CAM 的实现建议

1. **让用户始终从聊天页提交原话。** 文本、经过核验的语音转写、工具回执应有独立字段。给每次提交固定的会话 ID 和请求 ID，显示“已排队、执行中、等你补充、已验证、结果待核对”。原生任务选工具时只把用户本次明确给出的目标视为授权。切换应用可以释放前台，不应结束任务。
2. **把复合操作拆到能分别核实的粒度。** 阅读时 [MiniCPM Go 的原生入口](../native/agent/main.cpp#L11) 已能分派 `agent-goal`，但 [session.hpp](../native/agent/runtime/session.hpp#L128) 中当时的设置与跑分工具仍各含固定多步路径。可以保留快捷动作，同时向模型提供获取当前窗口、打开应用、观察控件、执行单个动作和验证结果的能力。工具返回窗口代次、应用、目标 ID、操作前后状态与回执。页面变化立即作废旧控件 ID。相机拍照等写入收不到回执时先核对本次请求的产物，不能补拍。
3. **按设备负载收敛上下文。** 优先读取本地控件和已脱敏的语义信息。图像仅在页面无法解释、模型支持且用户允许时传递。保留最近两次观察和已确认步骤，工具输出独立于指令。聊天状态变化只重绘尾部、工具卡和顶部状态标识。
4. **从可核对的故障开始验收。** 首次发送等待中修改草稿、同一请求断网重连、用户切换会话、读取结果晚到、动作已生效但回执丢失、旧窗口重用控件号、恢复中撤权都应分别测试。预期分别为取消旧发送、同号去重、跨会话不执行、丢弃过期观察、只查不重做、重读屏幕、停止剩余写入。

可对照的原仓库测试包括 `app/test/chat/session_sync_draft_test.dart:189–211`、`app/test/chat/phone_skill_delivery_test.dart:14–56`、`app/test/phone/operator/phone_operator_verification_test.dart:187–215` 和 `packages/dsh_client/test/session_auto_resume_api_test.dart:60–81`。这些断言覆盖草稿被编辑、准备后撤销、未知写入仅复读和恢复决定只提交一次。它们不能替代松果 CAM 自身的设备回归测试。
