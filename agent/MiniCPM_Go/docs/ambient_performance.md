# 桌面宠物常驻识别性能复测

本轮保留 [50 毫秒挥手检测](WAVE.md) 的模型、阈值、调度和消息格式。[感知进程](../app/ambient/ambient_sensor.py) 直接取 [识别引擎](../app/companions/pet_vision.py) 的手势或人脸状态，跳过游戏积分、提示和手部绘图框的计算。只有打开本地取景面板时才生成预览。预览通过同一条私有套接字发送头部和像素，减少 Python 端的临时拼接。发送期间保留缩略图对象，遵守 [MaixPy 图像缓冲区生命周期](https://wiki.sipeed.com/maixpy/api/maix/image.html#to_bytes)。

## 松果 CAM 真机短测

每一组启动新的工作进程，打开镜头后预热 1.45 秒，再统计约 5.3 秒。CPU 按单核满载 100% 计，主线程包含手部处理，用时不可相加。PSS 由 Linux 按比例分摊共享内存，CMM 为板上多媒体专用内存池的全机在用量。两项单独比较。

| 同轮方案 | 进程 CPU | 主线程 CPU | 手部 CPU | PSS | 检测频率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 原版 | 20.87% | 7.50% | 3.76% | 33.58 MiB | 20.02 Hz |
| 简化识别路径 | 20.72% | 7.32% | 3.51% | 34.77 MiB | 20.02 Hz |
| 简化识别路径，单个 malloc arena | 20.44% | 7.04% | 3.29% | 33.06 MiB | 20.02 Hz |

短测中主线程开销下降约半个单核百分点。PSS 会随分配器和大页状态波动，单次测量不足以认定节省固定容量。取景面板未开启，合成预览另测了消息内容的逐字节一致性。20 Hz 表示轮询频率，真实动作被识别还需要有效帧、轨迹和稳定时间。

## 传感器候选路径

OS04D10 的采集模式会影响视频输入和内存池布局，具体见 [MaixCDK 的相机中间件](https://github.com/sipeed/MaixCDK/blob/main/components/maixcam_lib/include/maixcam2/ax_middleware.hpp)。构造时指定 30 或 60 帧可对比 1440p 和 720p 输入，模型侧始终读取 640×480 RGB888。全程保留自动曝光，不调用 [运行中的 set_fps](https://github.com/sipeed/MaixCDK/blob/main/components/vision/port/maixcam2/maix_camera_maixcam2.cpp#L1069-L1081)。

| 另轮方案 | CPU | PSS | CMM | 检测频率 | P95 检测间隔 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 常规采集，单个 arena | 20.49% | 33.02 MiB | 140520 KiB | 20.02 Hz | 50.38 ms |
| 720p，单个 arena，进程禁用透明大页 | 19.19% | 32.86 MiB | 116404 KiB | 20.02 Hz | 50.35 ms |

视频内存差 23.55 MiB，不能折算为 Linux 进程可用内存。两组大页配置不同，CPU 差额不能完全归因于输入模式。两组曝光读数均为 40001 微秒，仍需在不同照度下核对有效视场、噪声和快速动作命中率。只有轮询间隔一致并不能证明相机到识别的总延迟一致。

## 如何复测

在板端暂存根目录放置 `projects/MiniCPM_Go/app`、`projects/MiniCPM_Go/tests/ambient_camera_benchmark.py` 和 `desk/tools`。保持系统桌面空闲，启用本地或云端陪伴模式。在该暂存根目录执行以下命令。

```sh
python3 -IBu projects/MiniCPM_Go/tests/ambient_camera_benchmark.py --idle-camera base candidate candidate_arena
python3 -IBu projects/MiniCPM_Go/tests/ambient_camera_benchmark.py --idle-camera quality_1440 quality_720 quality_1440
```

[复测脚本](../tests/ambient_camera_benchmark.py) 暂停常驻识别并在退出时恢复。base 读取当前安装的版本，发布后如需复现原版对照应使用发布前的环境。第二行对比两种输入的汇总亮度、离散度、相邻像素对比度和极暗极亮比例，计算这些统计本身会占用 CPU，不能混入第一组性能比较。脚本不保存或上传采集画面和识别内容。
