# 松果 CAM 的系统显示与 ISP 实测

在 AX630C、系统 1.1.12、Linux 4.19.125 和 AX SDK V3.0.0_20250319114413 上验证。显示服务已安装，ISP 实验参数已恢复。可查阅本轮回归与空闲原始记录（`graphics-24-results.txt`）、上一版 120 秒记录（`../../../agent/MiniCPM_Go/docs/cpu-npu-23-results.txt`）和[图层接口调研](display_layers.md)。

## 这次改动所在的系统层次

`pineadesk.service` 仍然拥有显示会话。由 C++ 会话管理器启动 ARM64 前端，前端内嵌 CPython 及 31 个编译模块，沿用 Rust 输入与合成组件和 MaixPy。此次增加一个 14,464 字节的 C++ 动态库，改动在桌面运行时和厂商 VO 的用户空间接口。未更换系统镜像、内核模块、厂商库、时钟或全局调度策略。未配置系统范围的预加载。

- 从 [Linux DRM/KMS](https://docs.kernel.org/gpu/drm-kms.html) 和[板端枚举](../tools/planes.c)核对物理显示路径。DRM 主平面 28 输出 NV12，叠加平面 37 输出带透明度的 AR24，光标平面 47 未启用。VO 状态为 V0+G，物理尺寸 480×640。这里只使用显示控制器已有的平面，未实现通用 3D GPU 桌面。
- [窗口模块](../window/window_surface.cpp)按逻辑尺寸 640×480 把控制中心分块旋转一次，内容变化时更新。每次拖动向备用页写入面板可见行和半透明遮罩，调用 FBIOPAN_DISPLAY 后回读偏移。视频与透明图层由显示控制器合成。CPU 仍负责编排、填充和拷贝，单页约 1.17 MiB。两页显存复用驱动的现有分配，面板旋转缓存只在使用期间映射。
- [宿主](../app/main.py)在半屏时继续提交应用内容。全屏覆盖时仍接收并确认应用帧，只保留最新一帧，收起时恢复。应用前台身份、输入路由与手势状态由[控制中心](../app/shade.py)管理。硬件路径只覆盖控制中心叠在桌面或前台应用上的场景。翻页、启动、普通窗口和独占应用仍各自使用原有路径。
- [显示线程策略](../native/video_output.cpp)在本渲染进程的 libdrm 调用边界运行。只有桌面无输入、无动画、无前台应用、距上次活动至少 185 毫秒，才允许名称匹配的 vo0-thread 在一次阻塞式原子提交成功后用 futex 等待至多 66 毫秒。新触摸、绘制请求、前台活动会唤醒它。每次调用仍提交原请求，测试提交、异步提交和带事件提交均不增加等待。面板时序和内核中断保持原样。
- [桌面等待](../app/shell_core.py)修复触摸占用期间的空转。传感器消息无法被消费时暂不监听其就绪事件，触摸仍可唤醒。松手后取走排队数据。

## 显示真机对照

CPU 按单个核心满载 100% 计算，VO 线程已包含在桌面进程内。旧版为本轮改动之前的版本，三次均在首页开着本地陪伴。桌面宠物每秒绘制量受环境影响，短样本不能当作恒定节能比例。

| 采样 | 桌面 CPU | vo0-thread CPU | 线程调度次数/秒 | 面板中断/秒 | VO 层计数增量/秒 | 主界面送帧/秒 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 旧版 15 秒 | 4.328% | 2.360% | 59.60 | 59.33 | 59.33 | 0.87 |
| 新版 15 秒 | 2.463% | 0.779% | 31.82 | 59.25 | 17.91 | 0.53 |
| 新版 45 秒 | 2.908% | 0.875% | 33.57 | 59.28 | 20.42 | 0.93 |

另外用同一个 ambient_monitor.py 脚本对照前后两版的 120.02 秒记录。桌面 CPU 从 4.45% 降至 2.87%，减少 1.58 个百分点，约为原来的 64.5%。桌面 PSS 中位数从 60.46 MiB 到 60.98 MiB，增加约 0.52 MiB，本轮首尾差为 −0.06 MiB。陪伴进程 CPU 16.43% → 16.38%，其中 ISP 10.49% → 10.23%，这部分没有上线新的 ISP 策略，差异按环境波动处理。采集频率每秒采样均为 20 Hz，CMM 计数恒为 140,624 KiB，NPU 错误中断增量为零。短期样本不代表长期峰值。

[翻页测试](../tests/qa_pages.py)在本地陪伴开启时完成八次拖动。第一对翻页为 56.6 帧/秒，首帧中位数 29.5 毫秒。后六次为 57.4 帧/秒，首帧中位数 20.8 毫秒，间隔 P95 为 23.3 毫秒，最大 28.3 毫秒。共 209 个间隔中没有超过 40 毫秒的样本。此处帧率来自软件观察的提交。

[控制中心回归](../tests/qa_resume.py)覆盖首页、MiniCPM Go、跑分选择页、设置和相机。共 1,745 次显示检查，图形层成功翻页 553 次。三次从 MiniCPM Go 下拉时主层均无需重新提交，图形层各翻 17 次，松手到状态变化分别为 113、113、114 毫秒。相机被盖住时三组各收到 40 帧，VIN 30.04～30.10 Hz。收起后仍为相同的前台进程。回到桌面时驱动偏移恢复到零，两页均为全透明。没有保存或上传画面。

C++ 合成测试对 7 种裁剪高度逐像素核验，共 2,150,400 个逻辑像素。真机另核对了驱动图层、双页偏移、亮度、相机计数、应用生命周期和合成失败次数。当前驱动没有提供可用的独立 DRM 图层回读，未用外部相机对面板拍摄，也没有测量触摸到发光时延。这些数据不能保证屏幕绝无撕裂或所有程序都已消除黑屏。

## ISP 线程

保持 640×480 RGB 手势输入、20 Hz 采集与 AI-ISP。参考 [ISP 线程接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_api.h#L288-L292)。每组单独进程，预热约 4.6 秒，随后测约 6 秒。使用线程 schedstat 的运行纳秒数计算占比，等待时间为整组累计。仅对测试进程持有的相机管线操作。

| 试验 | ISP CPU | 等待毫秒 | 手势间隔 P95 毫秒 |
| --- | ---: | ---: | ---: |
| 原始休眠 0 毫秒 | 10.50% | 27.86 | 50.15 |
| 休眠 2 毫秒 | 10.37% | 28.13 | 50.24 |
| 休眠 8 毫秒 | 10.39% | 26.71 | 50.20 |
| 恢复原始休眠 | 10.37% | 29.98 | 50.15 |
| 原始对焦统计，双核调度 | 10.32% | 28.31 | 50.17 |
| 暂停对焦统计 | 10.46% | 42.30 | 50.19 |
| 仅 CPU0 | 10.35% | 21.07 | 50.15 |
| 仅 CPU1 | 10.31% | 25.26 | 50.15 |
| 恢复双核与对焦统计 | 10.34% | 28.76 | 50.16 |

各组手势调度约 20.03 Hz，ISP 执行计数均增加 120。休眠时长和 CPU 亲和性没有显著减少每帧工作量。保留[上一版的采集与映射](../../../agent/MiniCPM_Go/docs/compute_and_display.md)，没有为了节省 CPU 降低手势频率、锁定曝光或关掉白平衡。若要继续压低每帧 ISP 耗时，需要有可验证的厂商逐阶段性能数据或新 SDK，并重测暗光、背光、快速运动和相机交接。

## 构建与复测

PC 端在 PineaDesk 中使用 `python -IB native/compile_frontend.py` 重建前端。392 项桌面测试通过 368 项，24 项依赖平台而跳过。在真板针对原生图形、窗口、输入、应用交接和回退等复测 93 项，全部通过，包含 [4 项硬件路径与回退测试](../tests/test_graphics.py)和 [2 项等待测试](../tests/test_wait_sensor.py)。原有长按测试受板上已安装的独立跑分应用影响，现分别模拟旧版可用与独立版可用的场景，确保前者只交接一次且后者不走兼容启动。板端暂存目录已配齐原有 SDK、源码、前端二进制和依赖，编译产物与已安装库 SHA-256 一致。电脑保留一份动态库（`../build/graphics24/libdisplay24.so`）。

```sh
cd /root/pinea-v022-session/desk
sh native/build_display.sh
python3 -IBu tools/publish_renderer.py --check
python3 -IBu tests/idle_display.py 45
python3 -IBu ../projects/MiniCPM_Go/tests/ambient_monitor.py --seconds 120
```

以下交互测试需要桌面空闲，后两项 ISP 对照需要释放陪伴镜头，会短暂开启摄像头。测试只记录计数和耗时。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tests/qa_pages.py --idle-pages
python3 -IBu tests/qa_resume.py --idle-all
cd ../projects/MiniCPM_Go
g++ -std=c++17 -Wall -Werror -O2 -fPIC -shared -I../../msp tests/isp_focus.cpp -o tests/libisp_focus24.so -L/opt/lib -lax_proton -Wl,-z,relro,-z,now -s
chmod 644 tests/libisp_focus24.so
python3 -IBu tests/isp_interval.py --idle-camera base 2 8 base
python3 -IBu tests/isp_focus.py --idle-camera base noaf cpu0 cpu1 base
```

## 兼容和恢复

[加载器](../app/shell_core.py)只为系统渲染会话加载原生库，核对路径、所有者、写权限和厂商 libax_vo.so 的已知摘要。未知 SDK 自动沿用原有实现。图形层接管要求目录锁可用、尺寸格式匹配、偏移为零、双页全透明。失败后当帧交回软件合成，本进程不再尝试硬件覆盖。锁仅约束协作进程，不支持其他程序在同一时期直接写同一显存。异常断电、SIGKILL、外部程序越过锁并发写入未作故障注入。

单项停用可以在 /run/pineadesk 下创建 strict-vo 或 strict-plane 空文件，二者一起停用可创建 strict-display。下次前端启动读取，重启系统后临时标记消失。安装前通过[发布脚本](../tools/publish_renderer.py)备份，已验过 22 个文件的恢复链。当前运行版比更新前只改变 main.py、shell_core.py、shade.py、frontend21 与 libdisplay24.so。下列第一条检查命令只读，末行在需要退回上一版且桌面空闲时才执行，会重启图形会话。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_renderer.py --check-restore graphics24-bbemki_l
# python3 -IBu tools/publish_renderer.py --idle-restore graphics24-bbemki_l
```
