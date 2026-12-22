# 松果 CAM 桌面 29 真机验收

主机为松果 CAM，Linux 4.19.125，开机仍由 systemd 托管 PineaDesk。此次更新桌面程序、用户态显示调度和公共静态图层。只重启了图形会话，未重启整机，未改启动卡、内核、频率、内存分区和摄像头画质。采集测试只观察计数器和进程，不保存或上传传感器画面。

## 读数和结论

| 测量项目 | 28 版对照 | 29 版实测 |
|---|---:|---:|
| 分类上滑松手到回桌面 | 654 ms | 92 ms |
| 检测上滑松手到回桌面 | 677 ms | 105 ms |
| 手部关键点上滑松手到回桌面 | 714 ms | 84 ms |
| 首次打开相机至采集计数增长后的下一次显示提交 | 569 ms | 562 ms |
| 第一回立即重开，使用同一计时口径 | 1275 ms | 1469 ms |
| 第二、三回连续重开 | 1432、1323 ms | 863、866 ms |
| 每轮四应用切换后桌面 PSS 中位数 | 61.43 MiB | 58.05 MiB |
| 桌面控制中心静止时显示线程每秒调度 | 31.7 | 18.5 |
| 同一场景显示线程 CPU，按一个核心计 | 0.685% | 0.416% |
| 同一场景整个桌面 CPU，按一个核心计 | 1.82% | 1.96% |

前三行来自原版（`system29/original/vision.log`）和最终版（`system29/burst/vision.log`）各一轮。旧版退出后立即点击的测试有一次超时（`system29/original/vision-fast.log`），对照重跑时在回桌面后加了 400 ms 的等待，不计入回桌面时间。新版三项都在正常交还镜头前显示了桌面，进程分别在其后约 749、748、578 ms 内完成回收。交接期间接受下一项选择，后一个使用镜头的进程仍要等待前一个退出。

相机时间从模拟点按松手算起，VIN 计数器和下一次 VO 提交只是预览时延的近似值，无法从计数器得知屏上像素。见原版（`system29/original/camera.log`）、最终版（`system29/burst/camera.log`）及第二轮带进程时间线的复测（`system29/burst/timing.log`）。第二轮四个数依次为 579、1505、986、948 ms。第一次重开有时更慢，收益集中在后两次。每个时间都是单次样本，不能外推到所有打开场景。

内存和控制中心取自旧版（`system29/original/memory.jsonl`）和重建缓存后的第一版（`system29/cached/memory.jsonl`）同一套连续三轮 MiniCPM Go、跑分选择页、设置、相机测试。相机连续重开策略在此之后单独发布。旧版已长期运行，新版从新会话开始，测量前使用历史不同。旧版三轮为 62935、62903、62837 KiB，新版为 59609、58917、59440 KiB。新版三轮内文件描述符保持 33，线程保持 6。再跑多组传感器、控制中心和手势后，桌面曾到 64881 KiB，随后的40 秒空闲测量（`system29/cached/steady.log`）中位数 61.84 MiB。未观察到每轮固定增长，长时间泄漏仍需更长的观察。

显示提交节流只在静态屏启用，触摸或新帧会唤醒显示线程。约 59 Hz 的面板刷新保持原值。对照见旧面板（`system29/original/panel.log`）与新面板（`system29/cached/panel.log`），减少了显示线程本身的工作，整进程 CPU 有波动。没有关闭 ISP、降低识别频率或修改厂商内核驱动。

## 最终安装复核

最终版连续翻页（`system29/burst/page.log`）重复段约 57.0 帧每秒，采样间隔 P95 为 23.2 ms，没有测到超过 40 ms 的间隔，计数上有 1 帧没有被独立采到。控制中心（`system29/burst/resume.log`）在桌面、MiniCPM Go、跑分选择、设置和相机共通过 1734 次检查，遮盖期间前台进程与映射保持，未触发拍照或录音。

30 秒稳定采样（`system29/burst/steady.log`）中桌面 PSS 中位数 60.99 MiB，CPU 占单核 2.83%。宠物进程 PSS 33.88 MiB，CPU 16.32%，其中 ISP 线程 10.19%。宠物采集保持 20 Hz，NPU 错误中断增量为零。系统检查（`system29/burst/system.log`）中未见故障服务、图形错误或新的内核故障记录，两项后台服务使用不同的低权限账户和独立的挂载命名空间。

电脑最终回归（`../build/system29/tests-b.log`）共 460 项，通过 435 项，25 项跳过。真板暂存目录的最终全套桌面测试（`system29/burst/full.log`）通过 435 项，相机合成测试（`system29/burst/camera-unit.log`）另通过 10 项。不同环境的测试有重叠。部署校验（`system29/burst/verified.log`）逐项比对 30 个文件，备份链完整，窗口管理器和原生输入循环仍在运行。

## 各层实现

- [宠物取景与等待动画](../native/raster.h)直接合成 RGB，保留旧绘制路径。真板独立合成计时各 192 帧，取景中位数 2.694 → 1.271 ms，等待 2.766 → 0.793 ms（`system29/native.log`）。该值仅含对应合成工作。另有[独立 C 栅格程序](../native/tiles.c)，在板上将缓存解压并合成壁纸、图标与底栏，7 页 × 4 主题逐像素一致（`system29/native-tiles.log`），并拒绝 5 个异常输入。独立程序仅供验证，未替换整个前端。运行中仍有 31 个编译模块、CPython 3.13、Pillow、MaixPy 和手写的 C、C++、Rust 热路径。
- [桌面图层](../app/desktop_ui.py)只保留三个不可变背景带，图标区壁纸直接共用。[解压](../app/shell_core.py)复用原生合成器的私有缓冲区分配方法，完整解码后才交给调用方。旧版主题键随桌面文件变化，首轮第二次翻页等待 113.6 ms（`system29/final/page.log`）。重新生成并逐张验证 61 份缓存（`system29/art-prepare.log`），重启图形会话后第二次为 25.5 ms（`system29/cached/page.log`），下一轮翻页（`system29/cached/page2.log`）也通过。旧目录在板上保留备份。
- 隔离分配器对照（`system29/original/heap.jsonl`）使用桌面公共图层，依次测试默认、256、768、1024、1408 KiB 与再次默认。两次默认每轮中位数 74.59、74.66 ms，固定阈值为 79.56～95.30 ms。空闲 PSS 相差不足 64 KiB，保留 glibc 默认策略。每个数组依次为 PSS、已用堆、空闲堆、映射字节，单位 KiB。参数说明见 [glibc 分配器文档](https://sourceware.org/glibc/manual/latest/html_node/Memory-Allocation-Tunables.html)。
- [摄像头会话](../app/session.py)对相机和 13 个只读视觉页启用受控交还，视觉页须完成 SDK 协议握手。旧进程晚到的点击、图像都不会交给下一个客户端。录制收尾保留原有超时。仅基准选择和姿态传感器页面可以明确绕过镜头等待。未在不同应用间传递图像，未保留已关闭相机的句柄。宠物遇到争用时每 400 ms 只读检查占用标记，释放后重验温度和可用内存。交接后推迟 550 ms 自动重新打开宠物镜头，主动打开取景不受这个延迟限制。
- [相机连续重开](../app/main.py)只在确实等过上一个采集进程、完整预热模式、可用内存至少 272 MiB、温度低于 62°C、没有挂起会话且预览未操作时尝试。一次最多保留一个尚未选择任何应用的通用进程，不提前开镜头。普通首次预览不额外常驻。连续预览期间这个子进程单独 PSS 约 29.5 MiB，包含与其他进程分摊的页。实测超时回收（`system29/burst/expiry.log`）进程组从 3 个变回 2 个，总 PSS 从 120534 KiB 回到 97177 KiB。预热窗口约 4 秒，真正退回桌面时会接手常规预热。用户若在控制中心选轻量预热，则不启动这项额外预热。
- [内核离线复现和布局核查](../../../system/kernel/docs/cross_compilation.md)包含四档配置、实际链接的 PIDs 版本和二次构建证明。28 个驱动的符号可解析，但有调试信息的 6 个模块中，PIDs 版有 4 个能观察到类型布局变化。其余 22 个 AX 模块缺少可比类型数据。缺原厂 initramfs，离线包禁止写卡。板上配置（`system29/live-kernel.log`）未提供这些资源控制器，保留现有进程限制和服务隔离。

## 现场校验与回退

电脑端在 PineaDesk 目录执行 `python -IB tools/report_rendering.py`，复核校验清单（`../build/system29/deployment-sha256.json`）、两次发布快照、缓存和报告。上次缓存重建前的中间测试保存在 system29/final，缓存重建后为 system29/cached，加入连续预热后为 system29/burst。现场回退按下面的顺序执行，第一组命令仅读取状态。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_raster.py --check
python3 -IBu tools/publish_raster.py --check-restore desktop29-i18yjo5_ desktop29-6s124w27
python3 -IBu tools/art_cache.py --check-restore tiles29-3cqo_mka
```

如只需撤销连续预热和宠物重开延时，设备空闲时执行 `python3 -IBu tools/publish_raster.py --idle-restore desktop29-i18yjo5_`。如需从本次最终版本直接完整回到 28 版，使用以下命令。两种回退方式择一，完整回退先换回缓存，静态图层版本不匹配期间会临时走实时绘制。实际回退会重启图形会话。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/art_cache.py --idle-restore tiles29-3cqo_mka &&
python3 -IBu tools/publish_raster.py --idle-restore desktop29-i18yjo5_ desktop29-6s124w27
```

仅对当前版本及对应快照有效。此次执行了回退链校验，未实际撤销上线版本。
