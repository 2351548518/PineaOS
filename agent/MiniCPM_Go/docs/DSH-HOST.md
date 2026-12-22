# dsh-Go 会话、外部 Agent 和团队通信源码导读

以下按本机 `../../../reference/dsh-Go` 副本追踪。先看谁持有会话，再看谁确认工作已经完成。手机端由桥挂载 AgentHub，电脑端可单独运行 Agent Host。两者共享会话协议，普通 DSH 对话仍由 DSH 的会话控制器管理。[桥初始化](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/index.js#L345) · [独立主机入口](../../../../reference/dsh-Go/runtime/agent-host/lib/server.js#L65)

## 普通 DSH 对话

1. Flutter 用 `client.prompt` 提交会话 ID、请求 ID、文字、图片和文件回执。`queue` 等下一轮，`steer` 向当前轮补充信息，`interrupt` 先请求停止，等旧轮结束再发送。[发送模式](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L1521) · [提交参数](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L1843)
2. `client.watch` 接收助手增量、队列变化与同步事件。输入离开收件箱才产生 `user/message`。重连时按序号重建队列，把本地待发送项和服务端状态对齐。[订阅](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L907) · [恢复队列](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L1045)
3. 外部进程通过 MCP 的 `ask_dsh` 请求普通会话时，桥记录起始游标，再调用 `controller.prompt` 和 `wait`。它会核对游标之后的 `turn/end`，避免将旧答复当成本次结果。等待超时返回 `still-running`，可用空提示继续等。调用方明确中断时，桥先撤掉尚在排队的请求，已开始则调用 `cancel`。[等待与撤销](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/dsh-ask.js#L26)

## 外部 Agent 后端

Claude Code、Codex 和 ACP 等后端各自维护运行时。主机执行 `backend.open`，订阅后端事件。聊天页通过通道提交 `turn`、`steer` 或 `followup`，由后端能力决定可用模式。[主机打开会话](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L1283) · [客户端提交](../../../../reference/dsh-Go/app/lib/state/agent_backend_state.dart#L994)

| 问题 | 源码中的处理 |
| --- | --- |
| 如何判断完成 | `clientMessageId` 在当前存活会话内去重。同一编号、不同内容会冲突。`input.delivery` 只说明输入是否被接受。后续 `events` 推送工具、回答和回合状态，等目标轮的 `turn.end` 再判结果。[输入回执](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L1450) · [事件推送](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L2110) |
| 如何停止 | `cancel` 绑定 `instanceId` 和 `turnToken`，防止迟到的停止请求误伤下一轮。正常取消要同时等到后端确认和对应回合结束，期间暂停排队输入。[目标校验](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L1589) · [取消结算](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L2354) |
| 断线怎么办 | WebSocket 关闭只解除订阅。重连先 `attach` 取现存事件与提交回执，会话已回收时再尝试通过后端保存的 ID 恢复。明确收到 `not-live` 才能确定这次输入未送达。结果未知时不盲目重发。[连接清理](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/routes.js#L235) · [会话快照](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L1353) · [恢复](../../../../reference/dsh-Go/app/lib/state/agent_backend_state.dart#L746) · [未送达处理](../../../../reference/dsh-Go/app/lib/state/agent_backend_state.dart#L1011) |

## 团队通信与 Hive

- **会话互问。** `dsh-peer` 把 DSH 的开始、回复和结束事件交给 Peers。成员用 `peers/send/wait/read` 通信。通知不唤醒对方，需要答复的请求有独立 ID，可用 `reply_to` 明确回信。子问题尚未解决时，父问题暂挂，收到答案后再交给原会话。停止任务还会撤回它派出的请求。[事件映射](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/dsh-peer.js#L63) · [回合结束](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/peers.js#L236) · [答复与撤回](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/peers.js#L579)
- **共同任务。** `work` 管理领取、执行、等人回答和完成。提交成果时复核任务版本，文件记录保存路径、大小和主机，文件内容留在产出主机。所有任务完成后会唤醒首位成员做总体验收和总结。[任务状态](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/hive/room.js#L20) · [成果校验](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/rooms.js#L1465) · [团队总结](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/rooms.js#L1269)
- **恢复边界。** Hive 按 `epoch/after/mark` 恢复读取，`done` 标出接收方已确认的位置。房间记录按 ID 去重并按逻辑时钟排序。当前 AgentHub 的 Node 配置为 `NO_JOURNAL`，主机重启时不能假设所有在途消息都能回放。Rooms 单独恢复房间日志，恢复后处于休息状态，等用户再次发言。[传输协议](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/hive/node.js#L3) · [记录去重](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/hive/room.js#L50) · [主机配置](../../../../reference/dsh-Go/runtime/agent-host/lib/agents/hub.js#L223) · [房间恢复](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/agents/rooms.js#L223)

## 对 MiniCPM Go 的建议

聊天页负责提交目标、订阅进度和回答追问。执行器持有每轮状态，依据真实工具回执决定下一步。前台退出后继续保留任务，重新打开时先查任务 ID 与最后一条已确认的步骤。写文件、拍照等有副作用的操作若回执丢失，先核对产物或询问用户，避免重复执行。
