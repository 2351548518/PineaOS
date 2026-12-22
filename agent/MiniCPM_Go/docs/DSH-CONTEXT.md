# dsh-Go 的插件能力、技能注入与陪伴记忆

本篇补充[聊天提交和手机操作的调用链](DSH-APP.md)。松果 CAM 当前最明显的落差在于，同一个会话中，普通文字目标、手动技能和「原生助手」分别构造上下文。用户在记忆页分享一条偏好，随后直接问一个普通问题，模型很可能看不到这条偏好。

## 复核范围

- dsh-Go 用[本机源码](../../../../reference/dsh-Go)，提交 `b3922cc8ae6c64860fbfc3e5ea7df68d555b1356`。下文的 `B/` 指 `runtime/bridge/dsh-go-bridge/lib/`，`K/` 指 `app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/`。补丁行号指 diff 文件中的行号。
- `runtime/patches/pins.json:1031–1043,1159–1163` 给两个技能包锁定 `0.3.0-rc.2` 补丁。[独立的上游仓库](../../../../reference/deepseek-harness)提交 `9e7a0955611d0ce6ad198b8b750cbb90ee1d120b`，`packages/skill/tool-skill/package.json:4` 为 `0.3.0-rc.4`。下文将上游的完整实现与手机仓库直接可证的行为分开。
- 脚本用于路径检索、定位符号和逐字节比对。人工核读了下文引用的分支、调用点和部分断言，未逐行通读整个仓库。MiniCPM Go 部分以本文编写时的[本地工程](..)为准。本次未运行手机或板端程序，未调用云端。文中测试名对应源码里的验收条件。

## 1. 手机怎样决定一个插件能做什么

假设插件想放一个「开始听写」按钮。插件可声明按钮、需要的能力和事件回调，手机选择能否显示和执行。麦克风实际由 Android 持有。

| 阶段 | 代码证据 | 对结果的影响 |
| --- | --- | --- |
| 编写插件 | `sdk/plugin-kit/lib/index.js:3–13`、`sdk/plugin-kit/lib/caps.js:7–31,140–163` | SDK 提供视图、工具卡、效果和降级渲染。省略支持列表时按 v1 的四个界面位置和已知控件处理，显式空列表表示一个也不支持。 |
| 注册和发现 | `B/index.js:354–357,407–409`、`B/native/core.js:160–188,224–246` | Cordis 提供 `dshGo` 服务，扫描已启用且有活动实例的加载项。结合声明、协议、最低版本及健康状态生成贡献列表，注册和健康状态变化会影响缓存。 |
| 探测手机 | `app/lib/plugins/native/native_capabilities.dart:604–626`、`B/native/routes.js:45–71` | 手机只在有对应声明时探测媒体和文件能力。微型视图由 Flutter 绘制，文件还要求桥接可达。桥接接收版本、语言、位置、控件和能力列表。 |
| 决定能否点击 | `B/native/manifest.js:262–309` | 先判定整个插件是否可用。动作要有静态效果或已注册回调，并且满足全部 `requires` 才标记 `ready`。未就绪的动作仍能带着诊断信息返回。 |
| 执行动作 | `B/native/routes.js:298–324`、`B/native/capabilities.js:130–169` | 动态调用再次核对当前连接协商结果和注册令牌。音频、语音及浮层只接受已声明且支持的即时返回效果。文件选择还需用户手势。 |
| 持有资源 | `B/native/capability-runtime.js:35–52,55–113`、`app/lib/plugins/native/native_capabilities.dart:235–296,324–348` | 桥接签发临时租约并在断开时撤销。客户端复核前台状态、连接、会话、点击时限和所属实例。开麦还需同意和系统权限。 |
| 驱动设备 | `K/nativemedia/NativeMediaPlugin.kt:24–39,137–199,299–310,336–347` | 一次只有一个媒体所有者。旧令牌不能控制新实例。讲话时先尝试释放播放器，再通知 Dart。释放失败会撤销当前所有者。 |

`sdk/plugin-kit/scripts/sync-bridge.mjs:14–23` 列出 SDK 与运行期共享的五个文件。本次逐字节比较 `sdk/plugin-kit/lib/bridge/` 和 `B/native/` 的 `limits.js`、`util.js`、`effects.js`、`manifest.js`、`capabilities.js`，五份均相同。手机内部的播放、授权和租约回收另有实现。可参考 `runtime/tests/native-capabilities.test.mjs:111–155` 中的跨连接、失效事件和断开测试。

**跨应用控制有独立入口。** `K/phone/PhoneToolCatalog.kt:323–336` 定义多界面 `task(goal,hint)`。在 `K/phone/PhoneControl.kt:270–287,301–305`，MCP 收到 `task` 后交给操作模型桥，未选择模型时返回不可用，单步工具和回放另行分派。一个能画按钮和请求音频的插件，不能凭这两项声明获得全屏操作权限。

## 2. 技能描述和正文怎样进入模型

### 手机仓库直接可证的部分

1. `packages/dsh_client/lib/src/features_api.dart:309–327,576–594` 按会话请求 `skills/list`，返回用户可调用的技能。条目单独记录 `modelInvocable`，用户可以选择仅限手动调用的技能。
2. `app/lib/state/commands_state.dart:179–194,306–321` 按应用、主机、技能顺序合并同名命令。`app/lib/state/composer_insert.dart:25–45` 将 `/name` 作为消息插入对应会话。手机操作路线采用独立的只读卡片。
3. `runtime/patches/dsh-skill-filesystem.diff:1–5,16–38` 修补目录监听、发现失败和元数据内存占用。`runtime/patches/dsh-tool-skill.diff:1–12` 防止摘要截断 Unicode 代理对。`runtime/tests/skill-catalog-unicode-live.mjs:80–96` 检查模型请求中确实出现目录并保留合法字符，`runtime/tests/skill-catalog-remote-change.test.mjs:67–69` 要求新增技能使远端目录失效且通知中不夹带路径。

### 上游 rc.4 的注入方式

以下行号相对于 `deepseek-harness/packages/skill/tool-skill/src/index.ts`。这段源码解释了两个入口如何配合，可作为松果 CAM 移植参考。手机 rc.2 的完整打包行为仍应按实际版本复测。

- **目录按需更新。** 第 261–297、316–324、423–446 行在 `agent/pre-step` 获取技能快照，筛选模型可调用的项目，比较摘要和会话历史。目录改变才发布或替换，条目只有名称、简介等元数据。第 335–350 行处理目录清空和发现不完整。
- **模型主动加载。** 第 181–213 行的 `skill` 工具在列表和正文两个阶段都要检查模型调用资格。模型得到正文后才依照技能处理任务。
- **用户手动点名。** 第 229–255 行先等待其余注入完成，再检查实际定义上的用户调用资格，把正文追加为 `skill-invocation` 来源的指引。未知或禁用的名字仍按普通文本处理。这样可以保留原始请求与技能正文各自的来源。

## 3. 陪伴记忆有三条不同的调用链

| 入口 | 选择逻辑 | 代码证据 |
| --- | --- | --- |
| 手机本地陪伴 Agent | 每轮依据角色、当前输入、明确邀请及控制修订号检索。向量排序不可用时退回文本匹配。屏幕观察最多选 3 条，其中故事最多 2 条且需文字依据。历史消息按会话和角色读取。 | `app/lib/companion/companion_agent.dart:579–618`、`app/lib/companion/companion_memory.dart:847–899` |
| 主机按问题检索 | 请求中的 `query` 与手机传入的 `phoneMemory` 互斥。按关键词及原文命中排序，补入最多两条未命中的置顶背景。此路径最多取 6 条、2048 个 Unicode 码点，异步完成后再次确认目标会话。 | `B/companion/prompt-context.js:122–146`、`B/companion/routes.js:182–197`、`B/companion/store.js:38–63,194–196` |
| 主机自动召回 | 用户确认的背景资料按置顶、更新时间和 ID 排序，过滤过期及无效项。取前 12 条以内，总文本最多 1200 个 UTF-16 单元，遇到第一条超限数据就停止。最终序列化段另有 8192 字节上限。 | `B/companion/store.js:186–191`、`B/companion/recall-selector.js:3–11,29–71` |

自动召回需要专门的会话绑定。它不会默认附加给每个聊天请求。

1. **检查宿主和会话。** `B/index.js:385–406` 按需导入适配器。`B/companion/recall-engine.js:10,137–165,191–202` 检查 `dsh-go-companion-full` 预设、DeepSeek 适配器、上下文挂载、执行管线、空闲会话与收件箱，显式拒绝 `AUTO_PRESET`。因此直接把这个适配器接到 MiniCPM 供应商上会被拒绝。
2. **绑定一份记忆库。** `B/companion/recall.js:236–268` 在串行队列中核对版本、会话与既有绑定，写标记前禁用旧检索。`B/companion/prompt-context.js:522–535` 禁止同一会话同时绑定手机记忆和主机自动召回。
3. **限定每次注入。** `runtime/patches/companion/dsh-agent-loop.diff:255–272` 在组装系统提示前调用 `prepare`。`B/companion/recall.js:323–346` 每轮固定资料，逐步绑定会话、版本和到期时间。`runtime/patches/companion/dsh-llm.diff:107–139` 复核新轮次有用户消息及 `dsh-go:confirmed-memory` 段的内容和数量，关闭模板插值。
4. **写入和撤销会使旧授权失效。** `B/companion/recall.js:305–321,369–392` 在记忆变更时撤销原绑定，请求尝试和工具执行需复核许可。`runtime/patches/companion/dsh-llm.diff:145–150,185–189,217–232` 将检查落实到模型请求和工具边界。可对照 `runtime/tests/companion-recall-system-prompt.test.mjs:53–63` 的断言，诊断和全局提示中都应看不到该段。

## 4. 松果 CAM 当前的差异

本节路径均相对 `MiniCPM_Go/`。下表区分用户在同一聊天框内实际能进入的几条路径。

| 输入或入口 | 本地源码中的实际行为 | 证据 |
| --- | --- | --- |
| 常规文字目标 | 聊天框在排除快捷操作后，将整句包装为 `agent-goal`。首次请求只有系统提示和原话。仅匹配「记忆、偏好、习惯」时提供 `go_memory`，匹配「技能、skill、Skill」时提供 `go_skill`。提供工具后还需模型主动调用。 | `app/ui/panel.py:503–524,567–607`、`native/agent/main.cpp:9–13`、`native/agent/runtime/session.hpp:67–87,108–121` |
| 继续同一项任务 | `go_ask` 挂起时保存消息、工作区和回执。用户通过「继续任务 编号 回答」补充内容，恢复断点并补入工具结果。新建普通任务没有这份断点。 | `app/ui/panel.py:535–546`、`native/agent/runtime/session.hpp:88–107,241–249` |
| 「原生助手」前缀 | 通过 `op=ask` 进入另一条路径。首次请求自动带共享偏好中 ID 最大的 8 条，以及同会话最近 10 条用户或助手事件。 | `app/ui/panel.py:548–549`、`native/agent/models/model.hpp:76–94`、`native/agent/context/context.hpp:151–159,291–303` |
| 手动 `/技能名` | 本地解析技能，发放绑定会话和命令、有效期 180 秒的一次性文件。原生进程校验文件归属和内容，消费时删除文件。此轮只读，不能借技能正文取得写入权限。 | `app/ui/panel.py:550–566`、`app/runtime/agent_store.py:106–123`、`native/actions.hpp:294–299`、`native/agent/context/context.hpp:104–130,312–330`、`native/agent/models/model.hpp:23–29,38–57,88–93` |
| 共享技能或偏好 | 按会话读取已启用的共享快照。内置技能为 `board-status`、`workspace`、`screen`。技能正文按码点分页，每页初始上限 2200，序列化过长会缩短。偏好可列表或按编号读取。 | `native/agent/context/context.hpp:133–165,210–260,262–286` |
| Node 插件 | 单请求启动隔离进程，实际创建 Cordis 和工具注册表，界面协议由 SDK 的 `createTestHost` 提供。会话 ID 固定为 `local`，仅内置文件摘要请求开放 `files`，其他请求能力列表为空。宿主能列出插件工具，普通聊天的模型工具表没有自动合并这份列表。 | `app/addons/node/node_host.mjs:1–5,31–76,104–154`、`app/addons/node/node_plugins.py:177–206`、`native/agent/runtime/session.hpp:56–87` |
| 桌面宠物 | `context(memory)` 按有限的枚举值拼接角色背景。该接口没有把原始陪伴记录注入普通聊天。 | `app/ambient/ambient_persona.py:28–44`、`native/agent/runtime/session.hpp:108–121` |

## 5. 建议优先验证的改动

1. **统一普通文字目标与「原生助手」的上下文构建。** 在共享开关打开时提供相关偏好和技能目录，正文按需读取。测试用例可以是先分享「回答尽量用表格」，再直接问「比较内存和存储」。检查发给模型的结构化请求，并在关闭共享或切换会话后检查旧偏好不再出现。
2. **将手动技能和自动检索分开。** 允许普通任务看到可自动调用的技能简介，保留手动技能的一次性和只读约束。用同名技能、禁用后续跑、跨会话和 Unicode 分页验收。删除技能后，旧目录不能再让模型加载正文。
3. **按本轮可用性向模型公开设备与插件工具。** 只注册声明完整、当前可用、能拿到真实回执的工具。设备租约与任务和前台应用绑定。用插件卸载、相机被占、旧回调晚到、设备交接中断测试撤销路径。已知动作成功后，恢复任务只回读状态，避免重复拍摄或写入。
4. **把陪伴资料作为独立授权域。** 宠物、会话及资料版本分别校验。修改或删除后，在模型发送、重试、断点恢复前重新检查版本和期限。用两只宠物、两个会话和一条过期记忆验证隔离。宠物提到的偏好不能代替用户当前的操作授权。
