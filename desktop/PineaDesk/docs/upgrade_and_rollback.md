# 松果 CAM 第 27 版验收和回退

本轮保留启动卡的 Linux 4.19.125。板上已更新桌面与 MiniCPM Go 服务，已通过热切换后的检查。没有重启、改动引导文件或接触备用卡。离线测试包只用于配对设备，含原厂二进制文件，请保存在本地。

## 直接使用离线包

离线 ZIP（`../build/system27/PineaCAM-27-offline.zip`） 约 190.5 MiB，附有 SHA-256 文件（`../build/system27/PineaCAM-27-offline.zip.sha256`）。在 Windows PowerShell 中从 PineaDesk 项目根目录核对，通过后解压到新的短路径。用 Python 3.11 或更新版本运行。

```powershell
$zip = (Resolve-Path 'build/system27/PineaCAM-27-offline.zip').Path
$expected = ((Get-Content -LiteralPath "$zip.sha256" -Raw) -split '\s+')[0]
if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $expected) { throw 'ZIP 校验失败' }
$dst = Join-Path $env:TEMP ('pineacam-' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath $zip -DestinationPath $dst
Push-Location -LiteralPath $dst
try {
    python -IB tools/check_recovery.py --kconfig
    if ($LASTEXITCODE) { throw '离线验证失败' }
} finally { Pop-Location }
Write-Output $dst
```

已从新解压目录独立验证（`../build/system27/bundle-check.log`） 91 个文件、38 份原机恢复文件、22 个匹配的 AX 驱动和 5 个 ARM64 目标文件，9 项模拟恢复通过。测试只使用临时目录。包里的 kernel.img 是原机内核。这个包不能用来制作整张启动卡，也没有根文件系统、个人数据或新的可引导内核。恢复工具只支持匹配卡上原内核文件的回退，详见[恢复范围和读卡器检查](../../../system/recovery/docs/card_recovery.md)。

## 内核与服务

在独立的非特权目录中，用真板 GCC 11.4 和 Kbuild 展开原始配置与三档候选，编译了 cgroup、PID、CPU 调度、内存控制和 ARM64 内存初始化五个目标文件。[配置与驱动核验](../../../system/kernel/docs/driver_compatibility.md)列出了对应的厂商源码、交叉工具链和硬件验证要求。

| 配置 | 变化开关数 | task_struct 字节 | mm_struct 字节 | comm 偏移 |
| --- | ---: | ---: | ---: | ---: |
| 原始 | 0 | 3072 | 856 | 1408 |
| 任务数 | 1 | 3072 | 856 | 1408 |
| 内存与任务数 | 4 | 3072 | 864 | 1408 |
| 再加 CPU | 7 | 3200 | 864 | 1480 |

启用全部控制器后，内核任务结构及字段位置都改变了。28 个实际模块中还有 6 个外围模块缺少对应的厂商文件，闭源模块对新布局的兼容性尚未验证。现有证据不支持直接替换引导内核。备卡试验仍需匹配的完整内核、模块、厂商封装和真实冷启动验证。应先在备用卡上验证原始系统能够启动，再从改动最少的任务数配置开始。

现有系统的 [C++ 后台调度](../../../agent/MiniCPM_Go/docs/task_admission.md) 已启用。服务可读取组内进程和 CPU 统计，内存与线程统计回落到进程级。它只决定何时启动新的聊天或终端任务，不能给已经运行的整个进程组强制限额。隔离压力测试（`system27/admission.log`）中，6 个任务延迟启动，提醒用时 271.6 毫秒，本地 HTTP 工具接口耗时 3.4 毫秒，放宽限制后 6 个任务均完成。测试未向云端发送请求。

## 桌面与相机

- [原生事件循环](../native/event_loop.h)接管按下、移动、抬起、拖动和边缘手势的判定。独立 C 测试（`system27/native.log`）覆盖 4096 个事件和 2576 条手势路径。生产桌面仍通过 [frontend21](../native/frontend.c) 启动 CPython 3.13 和 31 个内置模块，界面绘制回调、MaixPy 设备接口和应用托管仍有解释器依赖。
- [相机交接](../app/session.py)允许桌面在原进程清理硬件时接收输入。[启动逻辑](../app/main.py)允许预加载公共库，相机占用结束后才允许下一位使用者接管镜头。没有通过强杀旧相机来提前显示结果。测试仅预览，没有录制、保存或上传画面。
- 本轮初版（`system27/launch-final.log`）和预热版（`system27/launch-warm.log`）的立即重开样本，从松手到前台标记为相机分别为 1696 和 1248 毫秒。每版各一次，不代表首张预览出图耗时或长期均值。预热版三次回桌面分别为 112、96、95 毫秒。最后一次回桌面后约 619 毫秒才观察到旧进程消失，进程消失时间不能精确代表硬件释放时刻。
- 控制中心（`system27/resume-final.txt`）下拉后采集维持约 30 Hz，收起后相机 PID 和进程启动时间未变。571 次显示检查通过。8 次翻页（`system27/pages-final.log`）首次往返提交 56.5 帧/秒，重复时为 57.5 帧/秒。观测到的提交间隔 P95 为 24.3 毫秒，最大 29.0 毫秒。统计反映软件提交，未使用外部设备测量面板。
- 30 秒静置（`system27/ambient-final.log`）桌面单核 CPU 2.77%，PSS 中位数 54.01 MiB。宠物视觉进程 16.76%，其中 ISP 占 10.19%，采集 20 Hz，PSS 中位数 33.05 MiB。系统抽样（`system27/status-final.log`）中 MiniCPM Go 服务 PSS 1704 KiB，没有失败单元、图形错误或新增 NPU 错误。短测不能证明长期稳定性。
- 桌面回归（`system27/tests-warm.log`）通过 184 项。服务恢复测试（`system27/service.log`）通过 11 项。首次部署另测过侧滑（`system27/back.txt`）、控制中心恢复（`system27/resume.txt`）和扩展应用（`system27/panels.txt`）。

## 恢复已部署的软件

已把两次桌面发布和一次服务更新前的副本保存到电脑备份目录（`../build/system27/before`），另有本次二进制文件（`../build/system27/current`）和部署文件校验清单（`../build/system27/deployment-sha256.json`）。这些是独立的软件备份，未放入内核测试包。板上对应快照保存在 /root/pineadesk-rollback 和 /root/minicpm-go-rollback。

通过 SSH 登录配对板后，先执行只读检查。下列命令已在本版本实际核对（`system27/verify.log`），不执行恢复。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_camera_handoff.py --check-restore desktop27-7iuprcu8 desktop27-rsj459l8
python3 -IBu ../projects/MiniCPM_Go/tools/release_service_admission.py --check-restore budget27-t2aazswc
```

需要撤销本轮更新时，先回到桌面，确认没有录制、语音或后台任务。只在对应检查通过后执行所需的一条。第一条按从新到旧的顺序撤销两次桌面发布，第二条撤销后台服务更新。恢复会重启对应进程。保留板端脚本和快照，不要把这些命令用于不同版本的系统。此次没有在运行中的机器执行实际回退。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_camera_handoff.py --idle-restore desktop27-7iuprcu8 desktop27-rsj459l8
python3 -IBu ../projects/MiniCPM_Go/tools/release_service_admission.py --idle-restore budget27-t2aazswc
```
