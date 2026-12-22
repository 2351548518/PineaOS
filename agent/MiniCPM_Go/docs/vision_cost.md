# 松果 CAM 桌面宠物的 CPU、NPU 与取帧开销

本文按 [感知循环](../app/ambient/ambient_sensor.py) 和 [手势识别](../app/companions/pet_vision.py) 的 640×480 RGB888、50 毫秒调度路径分析。引用的 MaixCDK 源码固定在 `2bfcbdb`。板上二进制可能来自不同版本，以下计算和候选方案均需与实装版本核对。已有板测见 [调度复测](ambient_performance.md) 和 [挥手回放](WAVE.md)。

新一轮[真机结果与复测步骤](compute_and_display.md)已覆盖相机路径、ISP、两路虚拟 NPU 和桌面显示。下文保留源码分析及未采用方案，用于后续更换 SDK 时复核。

## 先分清三类开销

- [爱芯 AX630C 规格](https://axera-tech.com/zh-hans/product/2931.html) 和 [Sipeed MaixCAM2](https://wiki.sipeed.com/hardware/zh/maixcam/maixcam2.html) 列出双核 Cortex-A53、NEON 和 3.2 TOPS 的 INT8 峰值。进程占单核 20% 表示每秒约 200 毫秒 CPU 时间。ISP 线程已包含在进程值中。从线程占用无法推算 NPU 利用率或等待时间。
- [爱芯 Neutron v4 架构](https://github.com/AXERA-TECH/pulsar2-docs/blob/main/source/neutron/v4/introduction.md) 说明两个逻辑 vNPU 时分共享一个物理核心。编译模式 `NPU1` 对应虚拟资源，`NPU2` 对应完整资源。启动更多线程可能增加手势等待时间。
- [Sipeed 的系统配置](https://wiki.sipeed.com/maixpy/doc/zh/basic/app.html) 说明 AI-ISP 为改善画质会占用部分 NPU 资源。先核对 `maix_npu_ai_isp`、工作状态及 [模型的 model_vnpu 和 model_npu 配置](https://wiki.sipeed.com/maixpy/doc/zh/ai_model_converter/maixcam2.html)。[get_aiisp_workmode](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_camera_maixcam2.cpp#L1816-L1826) 查询出错也返回 false。仅凭一次返回值不能确认其关闭，更不能据此预测 ISP 线程 CPU 降幅。

## 哪些复制值得测

1. [Camera::read](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_camera_maixcam2.cpp#L910-L936) 经 [Frame::to_image](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_pipeline_maixcam2.cpp#L270-L352) 分配图像并复制。按紧密排列计算，每帧 921,600 字节，20 Hz 每秒复制约 17.58 MiB 有效像素。该数字只计一次有效载荷，真实总线流量和 CPU 成本需实测。
2. 在与固件匹配的 C++ SDK 上可试 [Camera::pop](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/include/maix_camera.hpp#L496-L505) 配合 [非持有 Image](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/include/maix_image.hpp#L83-L105)。须确认映射有效、通道顺序、行距单位、缓冲长度和缓存一致性。同步处理完先销毁视图，再归还帧，异常时同样释放。映射若为无缓存内存，多次读取可能比先复制更慢。无法验证时保留原路径。该版本的 pop 仅标记为 MaixCDK 接口。
3. [手部模型](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/nn/include/maix_nn_hand_landmarks.hpp#L257-L310) 先检测手掌，候选框经过筛选后再逐手推理关键点。[FIT_CONTAIN](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/src/maix_image.cpp#L1699-L1744) 会缩放到临时图、复制到目标并补黑边。可预先分配固定尺寸黑底，按相同取整和插值直接缩放到中央区域。必须保留原图给 [旋转裁剪](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/nn/include/maix_nn_hand_landmarks.hpp#L591-L607)。[IVPS 裁剪缩放接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_ivps_api.h#L294-L311) 可单测掌检缩放，不能假定等效于旋转仿射变换。
4. 预览关闭时无需传像素。[MaixPy 的字节转换](https://github.com/sipeed/MaixPy/blob/d56d4df988e175f5483823932a1c22bc63d44d74/components/maix/include/maixpy_bytes.hpp#L31-L73) 仍可能创建 Python bytes。现有 `sendmsg` 省掉消息拼接，`copy=False` 无法保证全程免复制。

如直接对接 AXEngine，参考 [官方 AX630C 的 ax620e 示例](https://github.com/AXERA-TECH/ax-samples/tree/main/examples/ax620e) 和 [引擎接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_engine_api.h#L19-L51)。按 `GetIOInfo` 校验布局、步长和大小，复用上下文及输入输出缓冲，按具体模型首尾算子的执行设备处理缓存刷新和失效。不要把某个 YOLO 模型的缓存参数套用到掌检模型。

## 验收实时性

- 保留手势优先、每轮至多一项低频任务。记录取帧、掌检、关键点、人脸、物品、预览各阶段的墙钟时间和线程 CPU。若超出 50 毫秒，先延后低频任务并限制连续延期，避免人脸跟踪超出 850 毫秒。已确认的挥手应立即发给桌面。[MaixPy 双缓冲](https://wiki.sipeed.com/maixpy/doc/zh/vision/dual_buff.html) 返回上次结果，低频模型会额外延迟一个调用周期。
- 只有取得 [帧序号和 PTS](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_global_type.h#L312-L329) 且校准时间单位、时钟来源和采样位置后，才用它们估算帧龄。20 Hz 是调用目标，不能证明每轮都拿到最新画面。
- 用 [同机对照脚本](../tests/ambient_camera_benchmark.py) 分别测预览开关、无人、单手、多手，固定照度和曝光模式，交替重复基线与候选。报告 P95、最大间隔、超时、CPU、PSS 和释放后的 CMM 残留。[回放脚本](../tests/ambient_wave_samples.py) 覆盖六组往返和四组反例，另需核验随机起手时刻、丢帧和不同照度。全程只保留统计值。
