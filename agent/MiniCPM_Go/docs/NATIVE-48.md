# 第 48 版历史记录 · 原生执行器、命令行与恢复

本文保留第 48 版在松果 CAM 上的测试证据和维护命令。当前普通聊天的使用方法见 [MiniCPM Go 首页](../README.md)。下列命令行语法适用于第 48 版的开发与排查，无需在聊天框输入。

## 当时验证了什么

[第 48 版已安装界面测试](qa48/panel-installed.log)给定了算术与核对两个步骤，验证任务能提交并收到两条回执。旧版的本地计划会顺序执行给定步骤。模型任务由 MiniCPM5-2B 选择工具，可接收会话上下文、已共享的记忆和工具返回内容。任务暂停时可补充回答，取消只阻止后续操作，已完成的文件写入会保留。

以下记录按版本区分本地计划、原生模型循环与独立 SSH 实验。只在有权访问的设备上使用维护命令，避免将敏感信息写入命令行参数。

## 在 SSH 里用 goctl

在有权访问板端服务的 SSH 会话中运行。程序与服务安装在同一目录，以下用局部变量简写路径，无需修改 PATH。除 `journal` 读取固定服务的日志摘要外，命令通过本机回环地址访问服务。无需在命令行传入个人 MAP 凭据。

```sh
ctl=/opt/pineacam/minicpm-go/goctl
"$ctl" --help
"$ctl" status
"$ctl" run '计算 6*7然后核对 42'
"$ctl" terminal 'calc 3*4'
"$ctl" log
"$ctl" journal
```

`run`、`terminal` 和 `ask` 返回的是提交回执，拿到编号后再查最终状态。以下示例中的 12 代表实际返回的任务编号。只对待回答任务使用 `reply`，只对确实要停止的任务使用 `cancel`。

```sh
"$ctl" job 12
"$ctl" log 12
"$ctl" reply 12 '蓝色'
```

- `"$ctl" run '执行 tail -n 5 demo.log | grep ERROR | wc -l'` 在当前工作区筛选已有文件，管线最多五段。外层单引号可避免 SSH Shell 提前解释管道和变量。
- `"$ctl" ask '用工具计算 1 到 100 的偶数和'` 会调用 MAP，可能消耗积分。预期结果是 2550。
- `"$ctl" cancel 12` 提交取消请求。随后用 `job` 核对最终状态。
- `log` 显示会话工具回执。`journal` 从本次启动以来的 `minicpm-go.service` 与 `pineadesk.service` 合计取最近 120 条记录，再按服务汇总数量、错误数和时间范围。可见范围由 SSH 账户的系统权限决定。

[goctl](../native/cli/main.cpp) 的 `run` 使用[本机任务解析器](../native/agent/runtime/local.hpp)，`terminal` 使用[独立终端任务](../native/terminal/README.md)。两者接受的命令集不同，都不会把输入交给任意 Shell。SSH 登录本身持有的系统权限仍由登录账户决定。

### 本机任务的语法和边界

- 每个计划最多 12,000 字节、64 步。推荐用「然后」分隔步骤。计划会先解析，文件名或未知步骤在此阶段被拒绝时整组不执行。具体命令、代码、文件状态和回读结果在相应步骤验证，失败后停止。
- `保存 结果.txt` 用上一步结果新建文件。`$result` 和 `$answer` 仅在用作完整的文件正文时分别代表上一步结果和用户回答。写入后自动回读核对，遇到同名文件会停止。追加会先加入一个换行。
- 工作区只允许当前会话下的单层普通文本文件。单文件上限 48,000 字节，工作区最多 120 个可见文件。越界路径、隐藏文件、软硬链接和受保护的配置名会被拒绝。
- `计算` 和 `代码` 支持受限数字运算、变量、条件和有界循环。即使文件名以 `.py` 结尾，`运行` 也只支持这个算术子集。Lua 使用独立隔离进程，必须返回非空文本，上一条结果可从 `input` 读取。每次最多 7168 字节源码，输入和返回值各限 8192 字节。
- `等待` 接受 1 至 86400 秒，保存断点后释放执行进程。`询问` 暂停等待用户回答。执行中断且无法确认某次操作结果时，先查看任务详情和实际文件，避免重复提交。

例如下面的第一条计划把字面量 `\n` 存为文件中的换行，第二条用 Lua 对上一步计算结果做算术。两条均可通过 `goctl run` 提交。

```sh
"$ctl" run '新建 sum.py s=0\nfor i in range(1,101):\n    if i%2==0: s+=i\nprint(s)然后运行 sum.py然后核对 2550'
"$ctl" run '计算 10然后Lua return tostring(tonumber(input)*2)然后核对 20'
```

### SSH 下单独做的 G++ 实验

[独立脚本](../tests/qa_shell.sh) 在普通用户的 SSH 会话中用 `mktemp` 创建私有目录，生成 CSV 和 C++ 源码，直接调用系统 `g++` 编译，再用系统工具核对排序、去重、分组求和与失败退出。脚本结束时清理临时目录。[实测记录](qa48/shell.log)中 9 行输入筛出 7 行，去重后 6 行分成 3 组，合计 70，异常输入以退出码 7 结束且没有部分输出。编译用时 4780 毫秒，总耗时 4880 毫秒。

这项实验验证了板子的编译工具链和独立 SSH 环境。第 48 版的 `go_exec`、`goctl terminal` 和 `goctl run` 均未向模型开放 G++、任意 Shell 或 SSH 控制权。

## 实现和上游参考

| 环节 | 第 48 版实现 |
| --- | --- |
| 常驻服务 | [Rust 调度器](../native/crates/agent-runtime/src/lib.rs)处理连接、唤醒和子进程回收，[C++ 接口](../native/main.cpp)读写 SQLite。入队后主动唤醒，短任务刚启动时约每 50 毫秒检查一次，常规轮询间隔约 350 毫秒。执行队列同时只保留一个外部工作进程。 |
| 本机执行和模型执行 | `verify=4` 的本机计划及 `verify=5` 的原生模型任务交给 `go-agent`。`agent_steps` 记录步骤，`agent_resume` 保存游标、等待问题和恢复上下文。参见[任务队列](../native/agent/runtime/queue.hpp)、[断点](../native/agent/runtime/run.hpp)和[存储](../native/store.hpp)。 |
| 终端 | `kind=terminal` 交给 `go-terminal`。状态、文本管线和算术走原生实现。检查 Python 文件语法时仍启动固定的隔离 Python 编译器，只检查语法。 |
| 保留的 Python | 面板、语音和实时音视频、前台输入及应用切换编排、部分插件与团队功能仍使用 Python。兼容分支继续调用 [worker.py](../worker.py)，包括图片问答、OCR、语音合成及部分旧任务。普通文字输入还会按意图分流。 |

**模型工具循环。** 参考 DeepSeek Harness 的 [agent.ts](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts) 和 dsh-Go 的 [运行时补丁](../../../../reference/dsh-Go/runtime/patches/dsh-agent-loop.diff)。板端 [loop.hpp](../native/agent/runtime/loop.hpp) 按轮次接收工具请求、检查整个批次、逐项回填结果，再决定是否继续。默认上限为 12 次模型步骤、24 次工具调用、每批 4 项，单次循环预算 86 秒。前序操作未完成时同批后续项会跳过，已知的重复写入复用回执，无法确认的历史操作不自动重放。[写入检查](../native/agent/verification/admission.hpp)要求用户明确指定操作和目标文件，并受会话权限控制。技能正文和工具输出不能单独授予写入权限。

**屏幕操作。** 参考 dsh-Go 的[手机操作循环](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_loop.dart)和[动作检查](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/SafetyGate.kt)。板端由[前台步骤解析](../app/automation/sequence.py)、[运行回执](../app/automation/run_receipt.py)和 PineaDesk 共同验证目标、状态及返回结果。当时的亮度测试预先指定了打开设置、读取亮度、返回桌面三个动作。既有的[视觉操作模块](../app/automation/screen/goal_operator.py)另有授权范围。第 48 版的原生模型工具清单未提供任意应用读屏和坐标点击。

## 验收证据

以下为当次硬件和测试数据的记录。队列端到端时间、单次进程时间和模型往返时间采用不同起止点。

| 验收项 | 结果与证据 |
| --- | --- |
| 跨平台回归 | [Windows](qa48/windows.log) 520 通过、22 跳过，另有 58 条警告。跳过项在板端分为 [13 项平台相关测试](qa48/test-board48.log)和 [9 项原生终端测试](qa48/terminal-test.log)，两组均通过。 |
| 本机执行 | [发布版测试](qa48/qa-release.log)覆盖 24 个场景、32 个任务、128 条步骤记录。36 次进程调用中位耗时 30.79 毫秒，P95 为 100.95 毫秒。测试含 64 步长链、超限、断点、询问、取消、文件与管线边界。另见[测试源码](../tests/qa_local.py)。 |
| 调度 | [调整前](qa48/queue-before.log)与[调整后](qa48/queue.log)各一次同类测试，本机任务完成从 394.95 降到 48.34 毫秒，终端任务从 354.78 降到 46.82 毫秒。最终 4 项完成、2 项取消，等待期间重启后没有重复执行。 |
| 原生循环与隔离 | [循环测试](qa48/qa-loop.log)、[沙箱](qa48/sandbox-test.log)、[17 项写入意图断言](qa48/test-admission.log)、[记忆和技能边界](qa48/test-context.log)通过。[已安装 Lua](qa48/installed-lua.log)两次运算各带核对，共 4 步，179.31 毫秒。 |
| MAP 联调 | [合成数据测试](../tests/qa_map_tools.py)共 7 类场景、8 次尝试、累计 26 次请求。[记录](qa48/conversation.log)中管线场景第一次在文件写入时因授权不明确被拒绝，后一次通过。7 类场景最终均有成功记录，不能解读为每次模型调用都能成功。 |
| 命令行与前台 | [goctl](qa48/goctl.log)记录本机 5 步 154.1 毫秒，终端 72.6 毫秒。[设置读回](qa48/read48.log)记录约 1.9 秒完成三步，亮度仍为 61%，返回桌面后进程号保持不变。 |
| 空闲开销 | [服务快照](qa48/health-final.log)记录主服务 RSS 4920 kB、PSS 1925 kB、私有脏页 696 kB，采样时没有子进程。四个原生可执行程序均未直接链接 Python 库。该快照不含打开界面、语音处理或启动工作进程时的峰值。 |

## 备份和恢复

[安装日志](qa48/release.log)记录了本板第 48 版更新前的备份目录 `/root/minicpm-go-rollback/native48-2ct3l9nt`。其中保存上一版的服务程序、`panel.py`、`chat_ui.py` 和校验清单。恢复脚本会核对版本及备份，恢复旧文件，移除本次新增的三个可执行程序，并重启和检查服务。备份范围不含整张启动卡、数据库或工作区内容。

**仅当板子已处于第 48 版、且确实要退回安装第 48 版之前的版本时，才使用下面的命令。如果已安装第 49 版，先用第 49 版自己的恢复流程退回第 48 版，再进行这里的检查。** 不要在后续版本上直接运行第 48 版恢复命令。

1. 先完成或取消本机及原生助手的排队、执行中和待回答任务。收起控制中心，停在空闲桌面，确认媒体和手势服务空闲，近期没有到期任务。
2. 在该板的 root SSH 会话里先做只读版本与健康检查。若校验失败，停止恢复，核对当前版本、备份和脚本来源。

```sh
python3 -IB /root/pinea-v022-session/desk/qa48/mgo/tools/release_service_native.py --check-restore native48-2ct3l9nt
```

3. 确认要退回旧版后，执行空闲恢复。脚本会再次检查桌面、任务、文件摘要及服务状态。完成后检查 `systemctl is-active minicpm-go.service`。

```sh
python3 -IB /root/pinea-v022-session/desk/qa48/mgo/tools/release_service_native.py --idle-restore native48-2ct3l9nt
```

脚本及检查逻辑见 [release_service_native.py](../tools/release_service_native.py) 和 [release_service_isolation.py](../tools/release_service_isolation.py)。不要使用 Python 的 `-O` 模式运行，因为恢复依赖断言校验。
