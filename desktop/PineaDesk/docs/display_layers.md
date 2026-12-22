# PineaDesk 的硬件图层与显示线程

> 这是实施前的技术调研。已上线的控制中心使用整层独占、透明双页和硬件翻页，空闲桌面使用可唤醒等待。实际实现、测试结果、适用范围和恢复命令见[系统显示与 ISP 实测](graphics_and_isp.md)。下文的单页局部图案方案只适用于与其他内容共用图形层的场景。

基于 MaixCAM2 的 [Sipeed 头文件与源码](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L303-L347)、[爱芯 VO 示例](https://github.com/AXERA-TECH/ax620e_bsp_sdk/blob/d19bff792634541cfa927879b74a888371ca01c8/msp/sample/common/common_vo.c#L133-L150) 和项目既有实测记录。本文是接口核对和设计说明，不包含新的板测结论。实测基线见[同尺寸送显](display_scaling.md)及[感知和显示联合测试](../../../agent/MiniCPM_Go/docs/compute_and_display.md)。

## 能做到什么

MaixCDK 为这台设备配置了一个主视频通道和一个图形缓冲区。桌面可以在用户空间让 VO 显示控制器把应用画面与一个独立的透明图形层叠在一起。前台视频更新时，未变化的顶栏可以直接沿用。仅宠物、提示或状态变化时，有机会不重发底下的整张应用画面。这个目标不需要重刷系统或改内核。

这套方案有明确边界。VO 层只处理有限的画面，手势分发、窗口生命周期、遮挡规则、跨进程传帧和动画仍由桌面完成。公开资料没有证明本固件提供可供通用桌面使用的 3D GPU 图形栈。不能根据 [VO 接口的最大编号](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_vo_api.h#L18-L30) 推断有 32 个可同时使用的硬件平面。NPU 用于神经网络，和这里的显示合成分开测量。

| 路径 | 适合的任务 | 主要代价或限制 |
| --- | --- | --- |
| VO 视频层及已有 AR24 图形层 | 小面积宠物、活动指示、稳定的顶栏 | 当前页更新缺少跨层原子提交，需处理残留与覆盖冲突 |
| MaixPy 的 Display.add_channel | 在独立实验中验证完整 BGRA 图层 | SDK 要求同尺寸图像，存在额外分配、格式变动与清理问题 |
| IVPS 的 TDP、VPP 和区域叠加 | 已在媒体池中的缩放、旋转、叠图 | 要匹配像素格式、缓冲区及缓存同步。原有 TDP 部分测试校验失败 |
| 现有 Rust 合成 | 大幅滚动、切换动画、控制中心和兼容回退 | CPU 处理的像素更多，优势是统一原子画面和可预测的层序 |

## 共享图层时如何叠加局部图案

[DisplayAx](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L303-L347) 使用 DSI，逻辑桌面 640×480，主层按 90° 旋转，物理方向为 480×640。底层配置为 YUV420 半平面，图形层指定 ARGB8888。复用现成图形层时由桌面服务统一管理所有权，避免另起进程重新初始化 VO、绑定图层或重建公用媒体池。

1. 按 [exclusive_pet.py](../app/exclusive_pet.py#L266) 和[独占图层记录](EXCLUSIVE_PET.md)校验设备与格式。取得同一运行目录的非阻塞互斥锁，核对字符设备 29:0、虚拟高度 1280、行距 1920、当前偏移为零、VO 状态为 AR24 且尺寸方向一致。仅映射首个活动页 1,228,800 字节，不写模式或切页。锁只能约束项目内协作的写入者。
2. 这块板的主层还启用了 `disp_flip=1` 和 `disp_mirror=0`。控制中心直接写 AR24 时，逻辑像素 `(x,y)` 对应的字节偏移为 `x * 1920 + y * 4`，小端不透明字值为 `0xff000000 | r << 16 | g << 8 | b`。若把一列重排为连续写入，以逻辑 x 为外循环，y 递增为内循环。先校验方向、源矩形和所有边界，再生成目标指针。参见[方向校准](panel_orientation.md)。
3. [厂商样例](https://github.com/AXERA-TECH/ax620e_bsp_sdk/blob/d19bff792634541cfa927879b74a888371ca01c8/msp/sample/vo/common/sample_vo_common.c#L291-L405) 将 fb 位域的透明通道写成第 16 位偏移，而 AR24 不透明字使用最高字节。项目因此要求接管前的像素满足 `(old & 0xffff0000) == 0`。保留所覆盖像素的原始值及最后写入值。仅在仍由本实例持有时恢复，外部写入者优先。检测到其他写入、几何变化或显示设备已重建时停止使用此映射。不能把整页清零当作正常撤销。
4. [SystemBar](../status_bar/system_bar.py#L242) 已能生成前台状态条的 AR24 像素。首页与应用页胶囊位置不同，首页需用 `_spans(label, 3, True)` 的坐标。[Overlay.layers](../app/overlay.py#L263) 返回基于整屏字节偏移的图案段，RGB 和 RGBA 的每像素字节数不同。先解析为逻辑像素，再变换到物理页。若两层重叠，先合并为单个补丁，保持原有宠物在下、状态条在上的顺序。
5. 保留 [Host.scanout](../app/main.py#L333) 的干净应用缓冲。切换到硬件合成时下层必须先消除旧的内嵌图案。纯图形层变化时可以只更新差异像素。控制中心、切换动画、非托管交接、退出与错误恢复都要覆盖一次完整的图层状态变换。需要动画快照时在内存中按层序重建画面，避免读取实际屏幕。原来的 [Rust 合成器](../compositor/layers.rs) 保留为软件回退。

## 另外两条原生路径

[Display.add_channel](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/src/maix_display.cpp#L143-L159) 严格要求 BGRA8888。[DisplayAx 的第二通道](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L665-L683) 创建层 1 时会改父显示对象的格式字段。SDK 的 [OSD 送帧实现](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L934-L971) 要求图像与通道宽高完全相同，实际构造帧时使用输入图像。若用这条路径，应从一开始就提供紧密排列的 BGRA 字节，不要把 RGBA 交给通用 [Display::show](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/src/maix_display.cpp#L186-L222) 期待它保留透明度。该版本没有完整转发底层送帧错误。即使上层返回成功也要检查计数、像素和退出后主画面。

[IVPS 同步 API](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_ivps_api.h#L286-L314) 有 `AX_IVPS_AlphaBlendingTdp`、`AX_IVPS_DrawOsdTdp`、`AX_IVPS_CropResizeVpp`。另有[区域接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_ivps_api.h#L219-L284)支持创建、附着、更新和解绑。区域操作只应在本进程创建并掌握生命周期的过滤器上试验，不能猜现有相机或桌面的组号。离屏测试优先用合成色块，按当前 SDK 的 `AX_VIDEO_FRAME_T` 明确配置平面、步长和物理地址，配对 CPU 写后刷缓存、设备写后读前使缓存失效及引用释放。[早期结果](baseline_measurements.md)中 VPP 的 NV12 缩放通过校验，TDP 的独立缩放与混合曾出现返回成功但像素不对。保留[原验证程序](../tools/accel_probe.py)作为对照。

## 为什么空闲显示仍会占 CPU

[MaixCDK 的默认配置](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/vision/port/maixcam2/maix_display_maixcam2.hpp#L303-L347) 将层帧率设为 60，[VO 头文件](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_vo_api.h#L206-L250) 中调度模式 1 表示 FIFO。图像提交频率、显示控制器扫描频率和 `vo0-thread` 唤醒次数是三个指标。省掉视频帧提交不保证能消除约每秒 60 次的驱动唤醒。主线程与同进程的 VO 工作线程消耗也不能重复相加。

[爱芯示例](https://github.com/AXERA-TECH/ax620e_bsp_sdk/blob/d19bff792634541cfa927879b74a888371ca01c8/msp/sample/common/common_vo.c#L202-L243) 在启用视频层之前设置属性。[公开接口](https://github.com/sipeed/MaixCDK/blob/2bfcbdb27c5ab87e35111b2f28bdd72f641bdc2e/components/3rd_party/maixcam2_msp/msp/out/arm64_glibc/include/ax_vo_api.h#L347-L410) 可查询图层属性、通道状态与有限的显示资源，没有在此版本找到对活动层独立、安全地动态改变刷新率的约定。若要实验低刷新率，先在受控初始化阶段核验支持的时序、恢复路径、首触反馈、视频播放以及动画，不能直接暂停正在送显的线程。

## 单页局部叠加的验收要点

- 用四角红绿蓝白小块确认旋转、色序和透明范围。确认未触及第二页、原始值已恢复、前台保持可用。仅显存读回不能证明面板上显示正确。
- 对照纯视频、纯图形更新、二者同时变化。分别计数应用提交、图形补丁更新、主线程与 VO 线程 CPU、TDP 中断、帧间隔 P95、PSS 和 CMM 占用。图形层更新不一定增加视频层提交数。
- 做冲突注入、控制中心拉下与收回、悬浮位置变化、应用交接和重启恢复。硬件图层必须有可验证的清理和软件退路。单页原地写入仍需实测高速运动下的撕裂，可把高频大面积动画留在原有路径。
