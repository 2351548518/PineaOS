# 松果 CAM 系统升级与实测记录

## 当前架构

保留现有 Linux、systemd 和 AX 显示栈。常驻桌面控制输入和唯一的显示输出，应用通过共享帧和本地套接字提交内容。对这块双核板，继续复用同一显示会话，能避免应用切换时反复申请显示设备。后台任务、状态查询和前台绘制分开运行，降低慢连接对操作的影响。

本轮实际升级了三部分。

- [C++ 窗口管理](../window/window_manager.cpp)统一决定桌面、托管应用和内置系统页何时提交、合并、补显或丢弃一帧。硬件控制中心完全展开时继续确认应用帧，仅留最新画面，第一次露出底层就补显。软件合成路径也会恢复原图。每次切换绑定新序号，旧窗口的迟到帧无法覆盖新窗口。[心跳](../window/window_status.cpp)只含进程、时钟和计数，使用独立临时文件原子发布。读取端核对前台、版本、PID、心跳、偶数序号和重复读取一致性。心跳用于发现异常，未启用强杀前台的看门狗。
- [Rust 本地收发循环](../../../agent/MiniCPM_Go/native/crates/agent-runtime/src/ipc.rs)同时维护最多 8 个连接。限制队列中请求的数据量，每连接每轮最多读或写 64 KiB，设置空闲及总时限。音频每次取 16 KiB，避免一次读入大文件。SQLite 仍由单线程持有，重任务独立运行。慢网络客户端不会占住处理循环，耗时数据库查询或同步 C++ 操作仍可能阻塞。
- [MiniCPM Go](../../../system/services/minicpm-go.service) 和 [板子状态](../../../system/services/pineacam-board-status.service) 使用不同非特权账号、独立挂载、私有设备目录、只读系统根、禁止提权、空能力集及系统调用过滤。Go 仍能写工作数据并运行任务。状态服务使用动态账号，限制主动连接、派生子进程和写普通文件，屏蔽应用、设备和用户任务目录。隔离配置经运行中进程的 /proc、prlimit 及临时 systemd 实例复核。

| 内核实际生效的限制 | MiniCPM Go | 板子状态 |
| --- | ---: | ---: |
| 每个进程的虚拟地址空间 | 160 MiB | 96 MiB |
| 同一实际 UID 下的任务数，包含线程 | 10 | 1 |
| 每进程的文件描述符上限 | 128 | 32 |
| core 文件大小 | 0 | 0 |

这些限制没有给整棵进程树设置物理内存总额，也没有限制 CPU 时间份额。详见 [Linux getrlimit](https://man7.org/linux/man-pages/man2/getrlimit.2.html)、[systemd.exec](https://man7.org/linux/man-pages/man5/systemd.exec.5.html) 和 [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)。

## 真板对照

五轮交替测试（`system26/compare.log`）在同一块板上使用已校验的旧版和新版程序，每次使用新工作目录、临时凭证、回环端口和独立数据库。测试客户端发送半个 JSON 后等待，100 毫秒后另一个客户端查询首页，同时由第三方观察本地提醒的实际完成时间。两套程序使用相同的内核资源限制。结果为每版 5 次的中位数。

| 场景 | 旧版 | 新版 |
| --- | ---: | ---: |
| 无其他连接时的首页查询 | 5.35 ms | 4.23 ms |
| 慢连接期间的另一条首页查询 | 1972.24 ms | 4.89 ms |
| 提醒晚于到期时间 | 1258.7 ms | 231.5 ms |

每次新版都通过独立工作进程算出 6 × 7 = 42。临时服务（`system26/unit.log`）使用与正式服务相同的隔离设置，屏蔽正式数据目录。合成 WAV 共 6,291,500 字节，回传后哈希一致，暂停读取期间另一个查询耗时 4.52 ms。此次服务进程历史 RSS 峰值没有增加。另核对两份静态文件内容和响应头。测试未读取真实会话、接触真实云端凭证、播放声音或调用计费模型。

## 桌面与整机

| 验证 | 观测 |
| --- | --- |
| 侧滑返回（`system26/back2.txt`） | MiniCPM Go、设置、跑分选择页、相机共 653 次显示检查，测试了子页和退出。 |
| 控制中心（`system26/resume2.txt`） | 桌面和上述 4 个应用共 1,751 次显示检查，硬件层翻页 616 次。相机三轮遮挡时保持 30.01～30.02 Hz，期间每轮各收到 48 帧。Go 收起面板后 113～139 ms 回到原窗口。 |
| 额外应用（`system26/panels.txt`） | 分类、检测、手势分类、人体姿态、姿态解算和本地聊天，120 次显示检查。核验下拉、收起前后进程与库映射一致。 |
| 窗口决策（`system26/pulse3.log`） | 最终渲染进程累计 31 次窗口绑定、377 次遮挡帧合并、8 次补显、0 次错误或过期提交。回到桌面后遮罩行数和窗口属主均为 0。合成事件测试（`system26/display.log`）另验证 7,680 次面板变化和 15,360 次过期请求拒绝。 |
| 翻页（`system26/pages.txt`） | 保持本地宠物识别，8 次来回翻页。后 6 次拖动测得 56.6 次显示提交/秒，间隔中位数 16.7 ms，P95 为 24.1 ms，最大 28.1 ms。使用显示计数与背光抽样，无法证明每个液晶刷新周期的实际像素内容。 |
| 系统巡检（`system26/health.log`） | 15 秒内 CPU 空闲 77.0%，可用内存 337.4 MiB，温度 48.4℃，5 个被测服务无自动重启，失败服务、显示错误和新增 NPU 错误中断均为 0。Go 服务 PSS 约 1.69 MiB，状态服务约 11.54 MiB。复查（`system26/after.log`）仍正常。 |
| 桌面静置（`system26/ambient.log`） | 另取 30 秒，单核口径桌面 3.30%，陪伴进程 16.82%，其中 ISP 10.26%，不可重复相加。桌面 PSS 中位数 63.40 MiB，陪伴进程 33.05 MiB。ISP 报告的摄像头帧率维持 20 Hz。单个模型的实际推理频率未在本轮测量。 |
| 回归 | ARM64 桌面 177 项（`system26/tests.log`）、窗口集成 5 项、状态服务 11 项、Go 服务故障恢复 11 项（`system26/service-health.log`）、发布事务模拟 6 项通过。PC 的桌面测试通过 381 项，跳过 24 项。MiniCPM Go 通过 360 项，跳过 8 项。Windows 社区隧道测试修复了测试探针抢占监听端口的竞争，未修改 SSH 服务或账号。 |

## 尚存的边界

1. 内核审计（`system26/kernel-final.json`）确认本板 Linux 4.19.125 缺少 MEMCG、CGROUP_PIDS、CGROUP_SCHED。systemd 的 MemoryMax=80M 和 TasksMax=10 尚无对应组控制文件。已提供[基础配置片段](../../../system/kernel/config/linux-4.19.125/cgroup-base.config)、[含 CPU 控制片段](../../../system/kernel/config/linux-4.19.125/cgroup-cpu.config)及[厂商 BSP、构建、验证和恢复条件](../../../system/kernel/docs/resource_controllers.md)。已加载 21 个 AX 模块，未验证同版驱动构建树及匹配松果固件的独立救援介质。本轮未刷写内核、启动分区、设备树或驱动，未重启整机。
2. 桌面仍需特权访问设备，进程中保留 31 个编译内置模块及 CPython 3.13 运行时。内置设置和相册与桌面共用故障域。原生窗口决策已接入当前桌面，独占设备的兼容路径仍需单独处理。
3. 相机上滑后，4、33、63、89 ms 均观察到显示提交，724 ms 时相机子进程消失，752 ms 时桌面报告可用。在另一轮为 667 ms。桌面已先绘制过渡，退出协议仍等相机清理和可能的录制收尾。在未单独验证录制完成及租约移交前，不强制终止进程或提前复用同一相机。当前短测无法判断录像保存时的最长延迟。
4. 本轮没有覆盖所有应用业务、真实跨网中继、付费云端、多日连续运行或冷启动。systemd 校验提示厂商的 6 个 unit 文件带可执行位，未改变其权限。未上传或保存现场画面。定时任务、峰值内存、摄像头频率和页面流畅度因工作负载而异。

## 复查与回退

电脑上 文件清单与摘要（`../build/system26/sha256.json`） 包含程序及配置的升级前快照和现用版本。板端保留原始快照和配套脚本。在配对开发板的 root SSH 中运行下列只读命令。系统巡检要求桌面空闲。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tests/system_post_install.py 15
python3 -IBu tools/kernel_audit.py
python3 -IBu tools/publish_window_manager.py --check-restore window26-1o2ern7d window26-z4himz9_
python3 -IBu ../projects/MiniCPM_Go/tools/release_service_limits.py --check-restore service26-u3q8m933
python3 -IBu ../projects/o5-board-status/release_status.py --verify status26-lt93apa5
```

仅需撤回时选择对应命令。回退会重启所选组件。桌面快照按新到旧合并恢复，只切换一次。验证阶段未在真板进行破坏性故障注入或回退。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_window_manager.py --idle-restore window26-1o2ern7d window26-z4himz9_
python3 -IBu ../projects/MiniCPM_Go/tools/release_service_limits.py --idle-restore service26-u3q8m933
python3 -IBu ../projects/o5-board-status/release_status.py --restore status26-lt93apa5
```
