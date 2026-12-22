# MiniCPM Go 后台服务健康与恢复

## 分层和当前瓶颈

systemd 以 minicpm-go 账号运行[后台服务](../../../system/services/minicpm-go.service)，限制服务可写入的目录。[Rust 运行时](../native/crates/agent-runtime/src/lib.rs)监听回环端口 18766，负责本地请求、定时唤醒和单个模型或终端子进程。[C++ 调度器](../native/main.cpp)管理任务状态，[数据层](../native/store.hpp)使用 SQLite WAL。前台退出不会清除已排队的任务。语音、触摸和文本通过[工具入口](../app/runtime/harness.py)调用服务，会话编号随请求传递，文字任务还携带运行中的父任务编号。

**板端限制**　这台 4.19.125 系统的内核没有启用 CONFIG_MEMCG 和 CONFIG_CGROUP_PIDS。服务配置中的 MemoryMax=80M 和 TasksMax=10 没有生效。运行[系统巡检](../../../desktop/PineaDesk/tests/system_health.py)可核对请求值和实际控制器。单任务调度仍生效。新版已安装，安装前备份为 `service25-dtg31g_0`。使用发布脚本前需要确认后台空闲并由桌面主动释放陪伴镜头占用，避免手工移除忙标记。

这种方案适合当前双核设备，能限制模型客户端的并发内存消耗。主要缺点是 Rust 在一个线程里读取 HTTP、返回响应并轮询调度器，慢客户端会延迟到期提醒和取消请求。一般情况下每 350 毫秒检查一次任务，较慢的本地连接可能让间隔延长到秒级。此版本未调整并发模型。后续可将连接的读写改成有总字节上限和截止时间的事件循环，保留任务调度及数据库的单写入者，先加入慢客户端期间的调度延迟测试。

## 本轮修复

| 故障 | 处理 |
| --- | --- |
| 调度器数据库异常时进程曾返回 0，systemd 的 on-failure 无法触发 | 显式区分 SIGINT、SIGTERM 和内部失败。调度回调异常以退出码 1 交给 systemd |
| 第二个服务进程在端口绑定前就把首个服务的运行中任务标为中断 | 在打开数据库前锁住私有工作目录，锁描述符在子进程执行时关闭 |
| 任务异常缺少时间线提示 | 子进程收尾、启动恢复和正常退出时，只为仍处于 running 的中断任务写入一次失败记录和会话错误事件 |
| 异常退出可能遗留图片输入和合成语音临时文件 | 回收和取消时核对任务编号、模型、终态、目录及文件归属和权限，只清理匹配的单链接普通临时文件。保留已生成的 WAV、其他模型文件和工作区资料 |

仅清理发生状态变化或被回收的任务。已存在的历史失败任务不会被批量扫描或清空。该机制不承诺在突然断电时数据库和文件系统更新完全同步。

## 隔离验收

真板使用 [service_health.py](../tests/service_health.py) 启动独立的临时数据库和随机回环端口，仅使用新建的测试凭证、合成文件和本地提醒。数据库异常由测试脚本在临时数据库内模拟。旧版 11 项检查中有 6 项失败，修复版 11 项全部通过。没有调用云端模型、读用户任务正文或启用摄像头和麦克风。

板端在独立的 MiniCPM_Go 暂存目录下运行。先保留原版二进制以供复现。安装新版后，原版路径应替换为可执行的原版临时副本，备份本身保留只读数据权限。

```sh
python3 -IBu tests/service_health.py --baseline /opt/pineacam/minicpm-go/minicpm-go
make -B -C native minicpm-go
python3 -IBu tests/service_health.py native/minicpm-go
python3 -IBu tests/test_status_release.py
```

[发布脚本](../tools/release_service_isolation.py)只替换后台服务二进制，并在工作队列、桌面和语音资源空闲时运行。发布前用 `--check` 获取系统服务及候选文件摘要，核对已经验收的两个版本。使用 `--idle-install OLD_SHA256 NEW_SHA256` 执行发布，快照放在 `/root/minicpm-go-rollback/`。发布后检查进程是否保持稳定、进程映像是否正确、工作台能否加载，以及无令牌的控制请求是否被拒绝。用 `--check-restore SNAPSHOT_NAME` 验证快照，需要退回时在桌面空闲状态使用 `--idle-restore SNAPSHOT_NAME`。
