# 从 dsh-Go 到松果 CAM

在 MiniCPM Go 聊天页打开侧栏，进入「全部功能」。团队、社区、SSH 和读屏放在「扩展中心」。下表按功能关联本地 [dsh-Go 源码](../../../../reference/dsh-Go) 与板端实现，方便从界面追踪到处理逻辑。

| 功能 | dsh-Go 参考 | 松果 CAM 入口和实现范围 |
| --- | --- | --- |
| 会话与语音 | [聊天页](../../../../reference/dsh-Go/app/lib/ui/chat/agent_chat_screen.dart) · [语音控制](../../../../reference/dsh-Go/app/lib/ui/chat/voice/voice_controller.dart) | [聊天页](../app/chat_ui.py)与[实时通话](../app/live.py)在同一应用内，使用个人 MAP Key。工具经[参数检查与分发](../app/harness.py)处理。 |
| 工作区与计划 | [文件浏览](../../../../reference/dsh-Go/app/lib/ui/files/workspace_browser.dart) · [定时任务](../../../../reference/dsh-Go/app/lib/ui/features/schedules_page.dart) | [目标、自动化、技能和搜索](../app/productivity.py)按会话组织资料。[工作区](../native/actions.hpp)管理单层文本文件，模型请求改动文件时需批准。 |
| 后台与审批 | [后台任务](../../../../reference/dsh-Go/app/lib/runtime/android_background_turns.dart) · [审批卡](../../../../reference/dsh-Go/app/lib/ui/chat/widgets/approval_card.dart) | [后台中心](../app/tools_center.py)查看跨会话队列。[工作进程](../worker.py)在前台退出后继续处理任务。普通通话随退出结束，[后台语音](../app/background.py)须另行确认开麦，最长 3 分钟。 |
| 多智能体 | [团队接口](../../../../reference/dsh-Go/packages/dsh_client/lib/src/agent_team_api.dart) · [团队页](../../../../reference/dsh-Go/app/lib/ui/agents/team_page.dart) | [智能团队](../app/team_worker.py)按单次任务规划、并行或串行执行、复核和汇总。语音提交后在板上批准。另有[长期角色](AGENTS_FEATURE.md)，支持独立记忆、信箱、后台排队及最多三人接力。参考[任务调度](../../../../reference/dsh-Go/runtime/patches/dsh-schedule.diff)和[模型执行循环](../../../../reference/dsh-Go/runtime/patches/dsh-agent-loop.diff)增加[限次自主交付](../app/agent_loop.py)。 |
| 插件、社区与分享 | [插件 SDK](../../../../reference/dsh-Go/sdk/plugin-kit/README.md) · [社区](../../../../reference/dsh-Go/app/lib/state/community_state.dart) · [分享码](../../../../reference/dsh-Go/app/lib/share_code/share_codec.dart) | [扩展库](../app/extensions.py)支持文字模板、角色和 `.dshgo.json` 分享。[Node 宿主](NODE.md)按[上游锁文件](../../../../reference/dsh-Go/runtime/locks/dsh-0.3.0-rc.2/package-lock.json)引入真实 Cordis 和 ToolsService，支持七个 SDK 示例的本地功能及带离线 npm 依赖的 JavaScript 工具，[Lua 运行器](LUA.md)可执行手动启用的第三方文本脚本。[自托管社区](NETWORK.md)支持配对、发布和撤回文字模板。外部插件导入后默认停用。对话导入为文字回放。[格式与联网说明](EXTENSIONS.md) |
| 宠物与读屏 | [宠物状态](../../../../reference/dsh-Go/app/lib/pets/pet_state.dart) · [屏幕观察](../../../../reference/dsh-Go/app/lib/companion/companion_screen_observer.dart) | [宠物小屋](../app/pet.py)提供养成、专注和任务提示。[悬浮伙伴](../../../desktop/PineaDesk/app/overlay.py)与[单帧读屏](../../../desktop/PineaDesk/app/lens.py)依赖 PineaDesk。 |
| 屏幕操作 | [手机控制](../../../../reference/dsh-Go/docs/guide/zh/04-phone-control.md) · [权限确认](../../../../reference/dsh-Go/app/lib/phone/phone_approval.dart) | 参考[手机操作循环](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_loop.dart)及[动作校验](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/SafetyGate.kt)，[手势编排](AUTOMATION.md)适配 18 个目标，[画面核验](../app/observe.py)支持单次授权的候选选择。[自主操作](GOAL_OPERATOR.md)可从画面提取按钮、生成手势并独立复核结果。[单次授权](../app/operator_scope.py)允许临时加入通过登记和入口检查的自装应用。托管界面另有[本地流程](../../../desktop/PineaDesk/app/routine.py)。[执行器](../app/gesture_runner.py)检查目标应用和触屏归属，目标改变或检测到手动接管时停止。 |
| 终端与主机 | [终端页](../../../../reference/dsh-Go/app/lib/ui/terminal/terminal_page.dart) · [SSH](../../../../reference/dsh-Go/app/lib/remote/ssh/ssh_transport.dart) | [本机终端](../terminal_worker.py)执行限定的任务命令。[交互终端](../app/console.py)提供手动 Bash、SSH、SFTP。电脑端另有[主机管理](HOSTS.md)和[工作台](../tools/desktop.py)。 |

## 两个容易混淆的入口

**跨应用读屏。** 在「扩展中心 → 悬浮读屏」开启悬浮伙伴。它只覆盖 PineaDesk 主桌面与受支持的托管应用，排除 MiniCPM Go 自身、设置页和独占应用。长按伙伴先看本地预览，手动选点可离线完成。要使用 MiniCPM-V 分析，依次点「AI 读屏」和「确认发给 MAP」，这才会上传一帧画面和问题。模型建议的位置还需另点「确认点按」。[操作与隐私范围](../../../desktop/PineaDesk/docs/OVERLAY.md) · [独占应用另有只显示的伙伴](../../../desktop/PineaDesk/docs/EXCLUSIVE_PET.md)。

**交互终端。** 从「扩展中心 → Linux Shell」启动低权限 Bash，或在「SSH 主机」输入 `user@host` 或 `user@host:端口`，选择「连接 SSH」或「SFTP 文件」。首次连接先核对主机指纹，密码用「密文」键输入。SFTP 的 `get`、`put` 与本机 Bash 共用传输目录，和会话工作区分开。模型无法操作这个终端。切换页面可保留连接，退出应用或达到 30 分钟上限时关闭。
