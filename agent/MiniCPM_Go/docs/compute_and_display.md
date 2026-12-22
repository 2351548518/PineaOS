# 松果 CAM 的 CPU、NPU、摄像头与显示

这份记录对应固件 1.1.12、MaixPy 4.12.6、AX SDK V3.0.0_20250319114413、ISP 4.0.39、OS04D10 和本地桌面陪伴模式。桌面仍由 systemd 运行，用户空间是 C++ 会话管理、ARM64 前端、Rust 合成与输入处理、内嵌 CPython 及 MaixPy 的组合。未改内核、供电、时钟、启动参数或厂商固件。桌面、宠物、后台预热分进程，摄像头随前台应用交接。采样只记录统计，不存图、不上传。

## 查资料的入口

| 方向 | 原始材料及对应项目 |
| --- | --- |
| 硬件和 CPU | [AX630C 官方规格](https://www.axera-tech.com/zh-hans/product/2931.html)、[MaixCAM2 硬件参数](https://wiki.sipeed.com/hardware/zh/maixcam/maixcam2.html)、[松果 CAM 本地板端开发指南](../../../../docs/pineacam-docs/docs/04-板端开发.md)、[内存划分](../../../desktop/PineaDesk/docs/balanced_memory.md) |
| 模型编译、NPU 和缓存 | [爱芯 Neutron v4 架构](https://github.com/AXERA-TECH/pulsar2-docs/blob/main/source/neutron/v4/introduction.md)、[MaixCAM2 模型转换](https://wiki.sipeed.com/maixpy/doc/zh/ai_model_converter/maixcam2.html)、[本项目 NPU 与掌检分析](vision_cost.md) |
| 芯片监控 | [厂商 axmon 数据源说明](https://www.axera-tech.com/zh-hans/news/3224.html)、[AX630C 的 vNPU 性能统计示例](https://www.ebaina.com/articles/140000017161)、[板端即时测量脚本](../tests/ambient_monitor.py) |
| 曝光及采集 | [MaixCDK 的 set_fps](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_camera_maixcam2.cpp#L1069-L1081)、[传感器属性 API](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_api.h#L236-L237)、[曝光与白平衡统计](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_isp_iq_api.h)、[旧版曝光故障](HAND_FIX.md) |
| 图像内存 | [Frame::to_image](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_pipeline_maixcam2.cpp#L305-L352)、[缓存与缓冲池 API](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_sys_api.h)、[20 版采集对照](ambient_performance.md) |
| 桌面及硬件合成 | [显示路径与 SDK 对照](../../../desktop/PineaDesk/docs/display_scaling.md)、[系统架构](../../../desktop/PineaDesk/docs/system_navigation.md)、[控制中心](../../../desktop/PineaDesk/docs/control_center_integration.md)、[先前帧时测量](../../../desktop/PineaDesk/docs/system_performance.md) |

覆盖本机工作负载所需的公开资料、可读 SDK 和驱动计数。部分固件库只有二进制，未获得全部内部 ISP 算法和寄存器说明。板上 Linux 识别两个 A53 核，CPU 为 1.2 GHz，NPU 处于列出的最高档 800 MHz。两路虚拟 NPU 共用计算资源，不能直接相加。保留 AI-ISP，掌检和关键点模型保留原有输入输出缓存设置。实测只采集、跳过推理时，第二路利用率降到 0%，第一路仍为 57%。两路负载应分别看待。

## 实现及取舍

1. [陪伴进程](../app/ambient_sensor.py)启动时保留原始曝光环境。驱动最初只返回 269 字节的头部，预热 1.2 秒后开始探测，最多再试 14 次，间隔至少 250 毫秒。仅处理匹配的固件、管线 0 和 1440p30 配置。未知版本保持 SDK 默认。每次持有镜头只尝试切换一次。
2. [C++ 采集控制](../native/ambient_isp.cpp)读取传感器属性，只改帧率并回读确认。50 毫秒手势节拍由真实输入驱动，提前约 6 毫秒等待下一帧，避免在两个独立定时器间积累延迟。仍使用 640×480 RGB888，原有自动曝光、自动白平衡、分辨率、手势阈值、人脸及物品调度均保留。释放镜头前还原属性并回读。相机应用实测回到 24.02 Hz。
3. [C++ 取帧](../native/ambient_frame.cpp)从 Camera::pop 借用帧，检查池块、长度、宽高与步长，建立缓存映射并在 CPU 读之前执行缓存失效。首三帧与 SDK 拷贝对照，逐字节校验。Python 图像引用持有 C++ 所有者，逆序析构图像、映射、底层帧。仅用于只读同步推理与缩略预览。常规路径省去每秒 17.58 MiB 的全帧复制，模型内部仍有缩放、转换。映射出错时本次相机使用周期回退到 SDK 读取。
4. [桌面宿主](../../../desktop/PineaDesk/app/main.py)只在同尺寸下直送，不改变屏幕方向、硬件旋转和原来的图层所有权。8 次翻页的系统 TDP 中断增量依次为 715、482、436，对应旧版、只改显示、显示和摄像头一起改。中断是全机计数，第三组还包含相机降帧影响。仅改显示时桌面翻页 CPU 为 23.0%，和原 22.9% 相近。

放弃的实验包括隔帧采集白平衡与曝光统计，单核占用只差约 0.1 个百分点。直接使用无缓存的池地址会使掌检反复访问慢内存，进程 CPU 升至 48.01%。20、21、22 Hz 三档的 ISP 线程分别约 10.6%、11.3%、11.9%。生产代码只设置 20 Hz。低频模型没有改成滞后一轮返回结果的双缓冲模式。

## 结果

[原始计数与运行记录](cpu-npu-23-results.txt)中 CPU 以单核满载为 100%，同进程线程已计入进程消耗。短测采用同一板、相同 640×480 输入、新建进程和单个 malloc arena，预热 4.4 秒后计约 6 秒。原路径对照关闭两个扩展。带亮度统计及逐帧校验的样本均单列。

| 指标 | 对照 | 两轮优化后 |
| --- | ---: | ---: |
| 整个识别进程 CPU | 20.84% | 16.99% / 17.04% |
| ISP 线程 CPU | 12.74% | 10.59% / 10.59% |
| 主线程 CPU | 7.49% | 6.09% / 6.14% |
| 其中取帧 CPU | 2.11% | 0.88% / 0.87% |
| 其中手部处理 CPU | 3.29% | 3.37% / 3.39% |
| 手势调度 | 20.03 Hz | 20.02 / 20.02 Hz |
| 检测间隔 P95 | 50.42 ms | 50.38 / 50.42 ms |
| vNPU 1 / 2 利用率中位数 | 69% / 11% | 57% / 9% |
| 识别进程 PSS | 34.23 MiB | 34.36 / 36.14 MiB |

两轮进程均值较对照下降约 18.4%。主要收益来自处理更少的无用采集帧及减少复制，模型自身计算开销没有明显下降。单次短测无法证明内存减少。曝光均为 40001 微秒。另轮对照和优化版平均亮度为 104.13 和 104.21，极暗极亮像素比例为 4.63% 和 4.75%。这是当时同一环境的汇总数据，不能推导出其他光照或运动中的画质。

安装后 60 秒监测期间，单核 CPU 平均为桌面 4.37%、陪伴进程 16.41%，其中 ISP 10.50%。60 次传感器读数都是 20 Hz，虚拟 NPU 中位数 57% 与 9%，NPU 错误中断增量为零。CMM 总占用 140564 KiB，识别进程的虚拟映射数保持 402。进程 PSS 范围 33.06 到 33.18 MiB。桌面 PSS 在 57.86 到 61.41 MiB 间波动。

[公开手部样本回放](../tests/ambient_wave_samples.py)使用真板 NPU 与模拟时钟，100 到 400 毫秒往返 6 组全中，静止、抖动和单向运动 4 组均未误触，无重复事件。每步实际耗时均值 13.41 毫秒，最长 29.91 毫秒。回放没有经过镜头，50 毫秒检测间隔也不代表手势到屏幕的端到端延迟。

连续 8 次左右翻页，后 6 次提交频率从 55.8 到 56.1 帧/秒，间隔 P95 从 25.9 降到 23.7 毫秒，未见大于 40 毫秒的间隔。相机交接两轮通过。桌面、MiniCPM Go、跑分、设置和相机的控制中心回归通过 1775 次检查，覆盖相机期间三轮共收到 102 帧。测试核对提交、进程和显示状态，未用外部仪器测量面板像素。

关闭 NPU 统计后另外测了 120 秒，桌面 CPU 4.45%，陪伴进程 16.43%，其中 ISP 10.49%。桌面 PSS 中位数 60.46 MiB，结束比开始低 0.04 MiB。陪伴 PSS 中位数 34.02 MiB，首尾差小于 0.01 MiB。CMM、映射数和传感器帧率每秒读数都保持不变。两段监测均未见 NPU 错误中断增加。最后一次检查未见内核故障、分配失败或 OOM。这些结果只适用于本次短时测试。

PC 上的感知、交接、互动与回退测试通过 79 项。桌面测试执行 54 项，51 项通过，3 项跳过。开发板回归另列于上文。板端回滚快照另有一份[旧识别脚本](../build/ambient23/before-ambient_sensor.py)和两份编译产物保存在电脑的 build/ambient23 下，均已校验摘要。

## 复测与恢复

PC 上的 [依赖脚本](../tools/fetch_ambient_headers.py)按固定提交和 SHA-256 准备 22 个头文件，另需 pybind11 2.13.6。可使用 `python -IB tools/fetch_ambient_headers.py <空目录>`。只把头文件目录放进板端暂存根目录的 msp 下。板上使用 g++ 和 Python 3.13 头文件，构建时限制单个编译进程的地址空间。当前桌面版本的暂存目录为 `/root/pinea-v022-session`，其中 desk 和 projects/MiniCPM_Go 并列配套。以下命令在板端执行。

```sh
cd /root/pinea-v022-session/projects/MiniCPM_Go
python3 -IBu tests/ambient_monitor.py --seconds 30
python3 -IBu tests/ambient_monitor.py --seconds 60 --npu
```

默认监测只读。带 --npu 时临时启用统计，结束后恢复。空闲时可运行 `python3 -IBu tests/ambient_profile_benchmark.py --idle-camera base final verify q_base q_final`，它会暂停陪伴并临时使用镜头。verify 每张图都执行对照，q 开头的组额外统计亮度。测试退出后恢复陪伴。板端只构建，不安装的命令为 `sh tools/build_ambient.sh`。安装路径由 [发布脚本](../tools/ambient_release.py)检查原文件摘要，配合媒体锁和空闲检测，备份后原子替换。桌面使用原 22 版发布流程，重新编译 31 个内嵌模块，仅更新宿主和前端文件。

要单独禁用摄像头加速，可在板端创建空文件 `/run/pineadesk/strict-camera`，下次宠物重新取得镜头后生效。显示路径的临时回退文件是 `/run/pineadesk/strict-fit`，下次桌面启动生效。已验证两个快照的哈希和版本关系。仅在需要恢复本次变更且桌面空闲时执行下列命令，第二条恢复命令会重启图形会话。

```sh
cd /root/pinea-v022-session
python3 -IBu projects/MiniCPM_Go/tools/ambient_release.py --idle-restore sensor23-x12c26cu
python3 -IBu desk/tools/publish_sdk.py --idle-restore native22-dnm9s89u
```
