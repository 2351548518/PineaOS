# 640 × 480 同尺寸显示优化

真机上已启用此路径。仅切换显示时，相同 8 次翻页的系统 TDP 中断增量从 715 降到 482。翻页期间桌面单核 CPU 从 22.9% 到 23.0%，单测未见明显改变。合入相机优化后的一轮为 19.6%。参见[联合测试结果和恢复步骤](../../../agent/MiniCPM_Go/docs/compute_and_display.md)。

## 这次改了哪里

[桌面宿主](../app/main.py)在启动时确认显示的**逻辑**宽高。仅当宽高为 640 × 480 且 SDK 支持 `image.Fit.FIT_FILL` 时，桌面、托管应用的最终帧和控制中心的最终帧都显式按原尺寸送显。传入这两条路径的图像由宿主固定创建为 640 × 480。启动图来自文件，尺寸不作假设，仍用默认适配。托管应用内部调整素材大小时仍然保留原有的比例处理。

[Sipeed 的显示 API](https://wiki.sipeed.com/maixpy/api/maix/display.html) 默认使用 `FIT_CONTAIN`。[图像枚举](https://wiki.sipeed.com/maixpy/api/maix/image.html) 中 `FIT_FILL` 的值为 0，必须使用 `is not None` 判断。对照本机 SDK 头文件和 [MaixCDK 的 DisplayAx::show](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L693-L826)，主显示层有以下差异。

| 步骤 | 默认适配 | 同尺寸直送 |
| --- | --- | --- |
| SDK 输入帧与格式检查 | 保留 | 保留 |
| 从目标池取帧并清零 | 执行 | 跳过 |
| [TDP 裁剪缩放与目标缓存失效](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L237-L262) | 执行 | 跳过 |
| 送入 VO、旋转、屏幕输出 | 保留 | 保留 |

对紧密 RGB888 帧，少一次清零等于每帧少写 921,600 字节。连续 30 帧/秒时是约 26.37 MiB/s 的逻辑写入量。这个估算不代表 DDR 实测带宽、常驻内存下降量或帧率提升。桌面静止时没有对应的连续提交。SDK 仍可持有帧池，[通用 Display::show](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/src/maix_display.cpp#L174-L207) 还会把 RGBA 转成 RGB。宿主保留原有帧生命周期，控制中心覆盖期间继续接收应用画面，收起后使用最新帧。

## CPU、NPU 和显示硬件

* [芯片厂商 AX630C 介绍](https://www.axera-tech.com/en/product/2931.html?q=zh-hans%2Fproduct%2F2931.html) 和 [Sipeed MaixCAM2 规格](https://wiki.sipeed.com/hardware/zh/maixcam/maixcam2.html) 给出双核 Cortex-A53 和神经网络加速器的规格。整机内存、可用内存和实际频率应以松果 CAM 实测为准。
* [模型转换与运行配置](https://wiki.sipeed.com/maixpy/doc/zh/ai_model_converter/maixcam2.html) 区分完整 NPU 模型和给 AI-ISP 留算力的 VNPU 模型。模型的首尾算子决定输入输出缓存同步要求。此次无须修改这些设置，不能把摄像头 ISP 线程时间算作桌面缩放的收益。
* [IVPS 接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_ivps_api.h#L275-L300) 提供图像处理，[VO 接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_vo_api.h#L360-L370) 负责显示送帧。同尺寸时无需再次缩放。桌面覆盖层继续由 [Rust](../compositor/layers.rs) 合成，避免新建图形层与已有客户端争用，或将 RGB 界面往返转换为 YUV。
* [早期离屏验证](baseline_measurements.md) 只证明了特定 NV12 缩放路径，其他格式及 TDP 的独立探针有失败记录。该结果不能推断厂商内部 TDP 链路也失败。宿主复用现有显示对象，不另行调用全局媒体池初始化或释放。

## 验证与回退

在 PineaDesk 根目录运行以下命令。测试用合成画面，普通内存基准只计时清零，均不导入 Maix 或打开设备。

```text
python -B tests/test_scanout.py -v
python -B tests/timing_scanout.py --synthetic
```

[离线测试](../tests/test_scanout.py) 检查同尺寸分支、零值枚举、RGB 和 RGBA 持有关系、控制中心覆盖及恢复、旧接口和错误回退。Windows 上这 6 项与原有 test_host、test_layers22、test_sheet21、test_motion14、test_motion20 合计 50 项通过，另 9 项平台相关测试跳过。离线测试无法验证板上 SDK 版本、画面方向和驱动输出。

宿主启动时遇到 `--safe`、`/run/pineadesk/strict-fit`、不同逻辑尺寸或旧接口时使用默认适配。运行中显式送帧若抛出兼容性错误、运行错误或返回错误码，当前帧按默认模式重试一次，本次宿主运行不再尝试优化。默认模式异常保持原有处理。启动标记只读一次，需重启桌面进程后生效。

[只读采样脚本](../tests/timing_scanout.py) 在 Linux 上支持 `python3 -B tests/timing_scanout.py --pid <前端PID> --seconds 10`。只读取现有进程统计和系统中断计数。以一核为 100% 计算 CPU，RSS 单位为 KiB。中断是全系统增量，无法直接归因于某一进程。若未公开对应名称，结果为 null。

真机对照要固定场景、帧数和宠物状态，分别检查默认适配与同尺寸路径的中位数和长尾提交耗时、VO 持续出帧、RGB 色块与角标方向、控制中心恢复和连续切换。部分 SDK 的顶层 show 未传递底层返回码，单看返回成功无法排除显示异常。若屏幕异常，启用严格适配后重启宿主即可切回原路径。
