# dsh-Go 与 DeepSeek Harness 源码对照

**普通聊天提交目标后，运行该会话的 Host 负责请求模型和调度工具。** 判断文件是否真的改了，要沿工具回执查到文件系统或子进程，再核对结果。聊天里的文字、请求已受理、进程已启动，分别只能证明对应阶段。

## 阅读范围与版本

[全量索引](dsh-source/modules.json)按 [git ls-files](../tools/index_dsh.py#L11) 统计 dsh-Go 修订 `b3922cc8ae6c` 的 12,519 个受版本控制文件，包括测试、图片、文档和生成物。此前按本地目录扫描 [dsh-Go](../../../../reference/dsh-Go) 和 [deepseek-harness](../../../../reference/deepseek-harness)，排除 `.git`、`.dart_tool`、`node_modules`、`build`、`dist`、`__pycache__` 后分别得到 12,495 和 26,075 个文件。逐项比对[文件清单](dsh-source/inventory.tsv)，dsh-Go 少计的 24 项恰好是 `site/home/dist/` 下 20 个文件和 `runtime/tests/fixtures/host-terminal-engine/node_modules/` 下 4 个测试文件。

以上数字是文件索引规模。本次逐段核对下列核心代码、补丁清单及相关实现，未逐行通读两个仓库。未提取已安装 APK、启动手机引擎或连接远程主机，因此无法仅凭源码确定某台手机的实际引擎版本、启动方式和会话权限。

dsh-Go Android 构建默认锁定 [0.3.0-rc.2](../../../../reference/dsh-Go/runtime/build-runtime.sh#L45)，本地上游 [agent-loop 为 0.3.0-rc.4](../../../../reference/deepseek-harness/packages/core/agent-loop/package.json#L4)。以下上游 TypeScript 行号对应本地 rc.4 工作树，不能当作手机安装包的逐行还原。

## 谁在执行

| 环境 | 源码与行为 |
| --- | --- |
| Android 本机引擎 | [DshService.kt](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/runtime/DshService.kt#L48) 的 `onStartCommand` 第 126–136 行进入 [RuntimeController.startProcess](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/runtime/RuntimeController.kt#L693)，第 782、815 行创建并启动 `DshProcess`。[DshProcess.start](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/runtime/DshProcess.kt#L91) 选择 PRoot、Direct 或 tawcroot，175、228 行用 `ProcessBuilder` 启动引擎。234–250 行等待退出并清理，349 行处理停止，408–434 行读日志并通知就绪。这里启动的是常驻引擎，每条模型命令另有子进程生命周期。 |
| SSH 远程 Host | [SshHostLink._connectOnce](../../../../reference/dsh-Go/app/lib/remote/ssh/ssh_link.dart#L210) 校验主机，按配置连接已有端点或调用 [RemoteDshBootstrap.ensureRunning](../../../../reference/dsh-Go/app/lib/remote/ssh/remote_bootstrap.dart#L122)。第 303–315、337–351 行建本地转发并登录远端 DSH。默认工作区、命令和进程属于所连主机，手机显示事件。 |
| Android 原生屏幕操作 | [runPhoneOperator](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_loop.dart#L156) 第 232、285、320 行观察画面、接收动作、执行并处理验证。Android 另有 [PhoneBridge.executeTool](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/PhoneBridge.kt#L63) 和 [SafetyGate](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/SafetyGate.kt#L207) 的读屏、打开、写操作与视觉点按检查。远程主机上的 Bash 不会因手机连接而自动得到手机触控能力。 |

## Android 怎样装入上游引擎

1. [build-runtime.sh](../../../../reference/dsh-Go/runtime/build-runtime.sh#L300) 第 300–328、462–467 行按锁文件 `npm ci` 安装 `@deepseek-ai/dsh`，核对版本，应用补丁并安装桥接插件。构建使用 npm 发布包，不会直接导入电脑旁边的上游源码目录。
2. [rtbuild.py](../../../../reference/dsh-Go/runtime/lib/rtbuild.py#L382) 的 `patch_names`、`select_dsh_patches`、`cmd_patch_dsh` 按 [series](../../../../reference/dsh-Go/runtime/patches/series) 应用补丁。此快照共 151 项，Android 选 99 项公共补丁和 20 项伙伴补丁，另外 32 项属于 `ohos/`。第 518–532 行校验变更前后摘要再替换文件。
3. 同一脚本[第 1084–1090 行](../../../../reference/dsh-Go/runtime/lib/rtbuild.py#L1084)生成 `dsh` 启动脚本，第 1113–1117 行配置桥接插件，第 1807–1808 行启动回环地址上的 `dsh web`。随包 Node 加载 `@deepseek-ai/dsh/lib/bin.js`。
4. 补丁影响实际行为。[dsh-agent-loop.diff](../../../../reference/dsh-Go/runtime/patches/dsh-agent-loop.diff#L14) 将输入确认关联到具体消息。[dsh-tools.diff](../../../../reference/dsh-Go/runtime/patches/dsh-tools.diff#L98) 第 98–127 行关联手机任务、轮次与分派序号。[dsh-subprocess-local.diff](../../../../reference/dsh-Go/runtime/patches/dsh-subprocess-local.diff#L20) 处理拆分的 UTF-8 字符及游标，第 108、117–118 行适配 Direct 启动。[伙伴 Bash 补丁](../../../../reference/dsh-Go/runtime/patches/companion/dsh-tool-bash.diff#L22)给工具结果加来源信息。

### Android Direct 模式的进程与文件

- [DirectLaunch.Preference](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/runtime/DirectLaunch.kt#L33) 第 33–40 行将 Direct 设为可选项，当前运行时有失败记录时可回到兼容启动。`prepare` 第 258–283、320 行构造两条路径。主 Node 通过加载器及 `--import` 启动 CLI，`guest` 脚本保留 PRoot 参数，`sh` 和 `bash` 经它执行。
- [preload.mjs](../../../../reference/dsh-Go/runtime/direct/preload.mjs#L10) 第 10–35 行校验 rootfs、配置和旧版链接布局，再安装适配器。[processes.mjs](../../../../reference/dsh-Go/runtime/direct/processes.mjs#L54) 的 `command` 将 Node、pnpm 和指定的 ripgrep 分流，其余普通命令交给 `guest`。第 90–146 行接入 `spawn`、`execFile`、`exec`、`fork` 等 Node 接口，保留命令参数。原生 PTY 另由[子进程补丁](../../../../reference/dsh-Go/runtime/patches/dsh-subprocess-local.diff#L117)接入。
- [modules.mjs](../../../../reference/dsh-Go/runtime/direct/modules.mjs#L34) 第 34–46 行替换随包提供的文件、工作目录、策略等适配器。[fs-provider.mjs](../../../../reference/dsh-Go/runtime/direct/fs-provider.mjs#L6) 转换路径并拒绝需要兼容模式或超出执行范围的目标。[policy-provider.mjs](../../../../reference/dsh-Go/runtime/direct/policy-provider.mjs#L4) 保留原策略，只映射工作区和额外可写目录。Direct 启动本身不会授予完整文件权限。

### 权限由会话决定

dsh-Go 的 [autoApproveCommands](../../../../reference/dsh-Go/app/lib/state/settings_state.dart#L23) 初始为 `false`，第 264 行读取偏好时缺省值也为 `false`。[新建会话](../../../../reference/dsh-Go/app/lib/state/sessions_state.dart#L720)第 720–728 行要求本机连接、非安全模式、调用方允许、用户已开启自动批准四项同时成立，才通过 [setPermissionPreset](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L944) 尝试切换 `danger-full-access`。设置失败时继续使用默认预设，远程 Host 也不继承手机这项偏好。手机读屏和触控仍有各自动作检查。

## 一次普通聊天如何执行

1. **提交。** dsh-Go 的 [chat_state.dart](../../../../reference/dsh-Go/app/lib/state/chat_state.dart#L1444) 中 `send` 第 1548 行调用 `_deliver`，第 1843 行调用 [session_api.dart 的 prompt](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L467)。第 481 行发 `session/prompt`，带 `requestId`。上游 [SessionCommandController.prompt](../../../../reference/deepseek-harness/packages/api/session-controller/src/commands.ts#L345) 第 347、373、388 行查重，398–399 行用 `steer` 进入下一步或 `followup` 进入下一轮。
2. **解析模型调用。** [ReactLoopAgent](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts#L271) 的 `kick → turn → preStep → step` 在 271、315、335、357 行衔接。第 568–579 行提取结构化 `tool-call`，交给 `tools.execute`。普通回复里展示的命令文本不会自动执行。
3. **权限与分派。** [tools.execute](../../../../reference/deepseek-harness/packages/core/tools/src/index.ts#L556) 选择可用工具，[executeToolBatch](../../../../reference/deepseek-harness/packages/core/tools/src/batch.ts#L49) 解析参数并安排并行或独占执行。[pipeline.ts](../../../../reference/deepseek-harness/packages/core/tools/src/pipeline.ts#L305) 的 `prepare` 处理允许、询问、拒绝及取消，`dispatchToolBody` 第 394 行实际调用 `tool.execute`。[schema.ts](../../../../reference/deepseek-harness/packages/core/tools/src/schema.ts#L604) 为 `defineTool` 注册的工具先校验参数，再调用实现。

### 文件改动落在哪里

[applyEditTool](../../../../reference/deepseek-harness/packages/fs/tool-fs/src/edit.ts#L118) 第 118–147 行解析策略和目标，取得可选的版本条件，调用 `files.fs.editText`。[applyWriteTool](../../../../reference/deepseek-harness/packages/fs/tool-fs/src/write.ts#L110) 第 123 行调用 `writeText`。本地后端 [LocalFileSystem](../../../../reference/deepseek-harness/packages/fs/fs-local/src/index.ts#L186) 第 186–197 行按目标加锁。

[共享文件实现](../../../../reference/deepseek-harness/packages/util/file-operations/src/index.ts#L744) 第 927–938 行分派写入或编辑。编辑路径第 744–753 行先核验文件和版本、读取旧文、做字面替换，再调用 `publish`。第 491–516 行写临时文件、同步并关闭，按创建条件和平台使用链接、替换钩子或重命名提交。[mutationResult](../../../../reference/deepseek-harness/packages/fs/tool-fs/src/mutation-result.ts#L17) 记录版本并返回路径和结果。版本冲突等错误会作为工具失败回传。

### 命令如何产生真实输出

[Bash 工具](../../../../reference/deepseek-harness/packages/shell/tool-bash/src/index.ts#L589) 第 589–640 行区分执行主机、后台任务与本地前台命令。本地前台路径经 [LocalBashExecutor.execute](../../../../reference/deepseek-harness/packages/shell/bash-local/src/index.ts#L192) 构造 `bash -c` 参数，第 264 行调用 `ctx.subprocess.spawn`。[LocalSubprocessRuntime.spawn](../../../../reference/deepseek-harness/packages/subprocess/subprocess-local/src/index.ts#L210) 选择 Linux scope、Windows Job 或普通进程。普通路径的 [spawnSubprocess](../../../../reference/deepseek-harness/packages/subprocess/subprocess-local/src/spawn.ts#L462) 第 475 行调用 Node `child_process.spawn`，同文件第 189–196、296 行收集退出事件和输出。另选执行主机时，[execHostBash](../../../../reference/deepseek-harness/packages/shell/tool-bash/src/exec-host.ts#L78) 第 100 行改用 `host.exec`。这层工具级路由与手机连接哪台 DSH 主机是两个独立选择。

[Bash 结果](../../../../reference/deepseek-harness/packages/shell/bash-local/src/index.ts#L380) 包括退出码、信号、超时信息和两路输出。[renderResult](../../../../reference/deepseek-harness/packages/shell/tool-bash/src/render.ts#L29) 标注标准错误、超时和非零退出。后台只返回任务号时，[仍需读取作业结果](../../../../reference/deepseek-harness/packages/shell/tool-bash/src/index.ts#L579)。

## 返回、纠错与重试

- [BatchSettlement.start 和 commit](../../../../reference/deepseek-harness/packages/core/tools/src/batch.ts#L238) 第 242–260 行按 `turn / step / callId` 关联 `tool/call` 和 `tool/result`，保留错误标记及调用序号。执行可重叠，提交遵循模型顺序。上游 [buildRequest](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts#L710) 从会话重建下一步消息。手机 [transcript.dart](../../../../reference/dsh-Go/packages/dsh_client/lib/src/transcript.dart#L709) 第 709–729 行按序号和调用 ID 配对展示。
- **推理请求失败**时，[agent.ts](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts#L530) 第 530–545 行发出 `agent/request-error`，仅在策略返回 `retry` 时再次请求。[llm-retry.recover](../../../../reference/deepseek-harness/packages/llm/llm-retry/src/index.ts#L191) 第 213–241 行检查错误类型、普通策略上限和退避。
- **工具失败**时，[dispatchToolBody](../../../../reference/deepseek-harness/packages/core/tools/src/pipeline.ts#L399) 将异常转为错误结果，模型可在下一步重新读取、修改参数或停止。中断遗留的调用由 [ToolCallRecovery.results](../../../../reference/deepseek-harness/packages/core/session/src/repair.ts#L157) 按已启动或未启动补记错误。请求去重和补记都不能保证外部写入恰好一次。写入结果不明时，应先读回实际文件再决定是否补做。

## dsh-Go 补丁对恢复和回执的影响

- **未提交的输入。** 本地 rc.4 [inbox.ts](../../../../reference/deepseek-harness/packages/core/agent-loop/src/inbox.ts#L105) 在 `step/start` 清空待确认输入。dsh-Go 面向 rc.2 的 [agent-loop 补丁](../../../../reference/dsh-Go/runtime/patches/dsh-agent-loop.diff#L33) 第 33–49 行改为看到 `user/message` 后按 ID 确认，第 70–109 行把未接收的消息去重后退回队首或标记为已消费。第 117–137、175–190 行阻止已进入删除流程的会话再接收输入。恢复输入与重复执行外部写入是两个问题。
- **进程输出与取消。** [子进程补丁](../../../../reference/dsh-Go/runtime/patches/dsh-subprocess-local.diff#L70) 第 70–98 行暂存仍不完整的 UTF-8 字符，保留字节游标和输出缺口。[终端补丁](../../../../reference/dsh-Go/runtime/patches/dsh-tool-terminal.diff#L21) 第 21–32 行只转发一次成功的后台取消，若同步抛错仍可再次请求。[作业补丁](../../../../reference/dsh-Go/runtime/patches/dsh-jobs-local.diff#L14) 批量裁剪缓存，并在生产进程结束后释放取消回调。
- **可信执行结果。** 伙伴功能的[工具补丁](../../../../reference/dsh-Go/runtime/patches/companion/dsh-tools.diff#L30) 第 30–52、88–112、186–195 行把 Bash 实际执行、会话身份、调用 ID 和已提交的 `tool/result` 对齐。只有识别为测试或构建的前台调用，且退出状态明确，才按退出码判定成功或失败。普通命令、后台任务及部分沙箱错误保留「未知」。这项分类用于伙伴反馈，不替代文件或业务结果验收。
- **伙伴固定任务。** [dshGoRunTaskTurn](../../../../reference/dsh-Go/runtime/patches/companion/dsh-agent-loop.diff#L189) 第 189–220 行单独记录轮次，执行前后持久化，会在回调中执行指定任务。[审批补丁](../../../../reference/dsh-Go/runtime/patches/companion/dsh-user-approval.diff#L24) 先记录审批关联，记录失败则写入 `unavailable`。[自动恢复补丁](../../../../reference/dsh-Go/runtime/patches/dsh-session-auto-resume.diff#L111) 第 111–124、151–155 行将固定任务或所有权不明的会话排除在普通自动恢复之外。这类回调的完成不能作为普通模型自主选择工具的证据。

以上是参考工程的执行链。松果 CAM 的原生 Agent 是否完成任务，需要独立检查它自己的工具调用、文件、进程结果和设备回执。

