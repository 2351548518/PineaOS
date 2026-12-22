# 原生任务断点与重启验收

## 适用范围

本机普通 Agent 目标（`verify=4` 且任务文本以 `agent-goal ` 开头）可以在一次已完成工具调用之后继续。用户停止、窗口仍打开、外部结果不确定、正在导出文件或没有已提交回执时，不重发动作。未进入本机制的旧任务、单独的媒体任务和其他服务仍使用各自的生命周期。

参考实现

- [DeepSeek Harness 会话修复](../../../../reference/deepseek-harness/packages/core/session/src/repair.ts#L157) 分开处理已开始但结果未知的调用、尚未开始的调用。
- [dsh-Go 步骤认领](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/companion/task-store.js#L329) 先记录执行意图，未结清时拒绝另一次认领。
- [dsh-Go 续答](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_api.dart#L774) 与 [自动恢复决定](../../../../reference/dsh-Go/packages/dsh_client/lib/src/session_auto_resume_api.dart#L167) 区分已收到决策和恢复完成。超时不重放不明确的决定。

## 提交顺序

1. 服务独占工作目录后打开 SQLite。主服务和 worker 均明确使用 `synchronous=FULL`。工具开始前用事务核验上一游标，写入 `running`，提交完成后才能调用工具。工具返回、消息、工作区、记忆权限边界、前台状态和游标一起提交。应用打开时的断点标为 `view`，进程中断后停止。
2. 启动时先审计原有延时队列，再处置运行中任务。新目标的空游标保持可调度。先前的断点必须与目标、会话、工具顺序、调用 ID、问题及结果相符。缺行、结果未知、最后一步失败、超预算或错误的任务进入失败态，保留执行日志，撤销相应断点。已排队的有效断点重启不消耗额外轮次，也不提前取消退避。
3. 等待回答的任务保持暂停。有回答的中断任务可恢复，遇到 HTTP 429 也保留原问题和回答。重复提交同一已回答问题、跨会话回答均被拒绝。成功使用回答后清空待答字段。
4. 恢复后同一调用 ID、工具及规范化参数组合已有成功写操作时，拒绝再次执行。只读工具仍可重新查询。文件导出前先关闭断点，避免二次导出。
5. 真实外部设备和远端服务不参加 SQLite 事务。断电可能发生在设备已执行、数据库未确认之间。这种情况需要用户核对实际结果。不同 ID 或不同参数的语义重复动作也无法仅靠回执识别。SQLite 的持久化仍依赖底层文件系统和存储卡正确响应同步写入。

## 隔离测试

在 Linux 工程根目录编译，运行时使用低权限账号。目录需允许该账号执行二进制文件。

```sh
D=/run/minicpm-native48-tests
g++ -std=c++17 -O2 -I native/agent tests/native_recovery.cpp -lcjson -lsqlite3 -o "$D/recovery52"
runuser -u minicpm-go -- "$D/recovery52"
runuser -u minicpm-go -- /usr/local/bin/python3 -IB "$D/qa_service_recovery.py" "$D/service52"
runuser -u minicpm-go -- /usr/local/bin/python3 -IB "$D/qa_database_recovery.py" "$D/service52"
```

把两个 Python 测试脚本放入同一测试目录。它们只作为测试驱动运行，服务恢复逻辑在 C++ 内。C++ 测试在六处直接终止临时子进程，覆盖未提交事务、已提交结果、待答、已答、活跃窗口和导出边界。Python 测试在全新独立目录短时启动服务，禁用工作进程，无 MAP Key。新版合成 20 个任务、21 条回执，同时检查干净关闭和 SIGKILL 重启。

如需验证一次已获准的整机重启，使用下列分阶段命令。测试脚本本身不会重启机器。选择一个从未使用过的目录，将路径记录在电脑上。重启后需将测试脚本和服务二进制重新放回 `/run`。

```sh
D=/run/minicpm-native48-tests
T=/var/tmp/minicpm-go-recovery52-unique
mkdir -m700 "$T" && chown minicpm-go:minicpm-go "$T" || exit 1
runuser -u minicpm-go -- /usr/local/bin/python3 -IB "$D/qa_database_recovery.py" "$D/service52" --prepare-reboot "$T"
# 获得授权并在外部正常重启后，恢复 D、T 变量及测试二进制和脚本
runuser -u minicpm-go -- /usr/local/bin/python3 -IB "$D/qa_database_recovery.py" "$D/service52" --verify-reboot "$T"
```

第二阶段检查 boot ID 已改变，合成数据库保留独立于正式服务的任务，重启仅检查恢复状态与回执。测试不执行真实动作，也不验证物理拔电的电气特性。测试结束后仅清理本次新建的测试目录。
