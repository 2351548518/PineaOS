# 七个原生相机应用的显示托管边界

这份记录基于 MaixCAM2 的 SDK 头文件和当前板载 ELF 的只读检查。分析时只读取程序和系统库，未启动这些应用，未读取传感器或相册。独立的实测结果应记录首帧、持续帧、设备状态和退出表现。

## 结论

七个程序都动态引用同一套 Maix VO 接口，可以共用一个显示适配层。桌面独占真实 VO、面板和 PWM。子程序使用真实的 Frame、AX_SYS、相机、IVPS、用户池和私有池，在 VO::push 返回前将图像复制到桌面的共享内存。头文件显示公共池初始化涉及全局重配，子程序需要额外处理这一点。仅以同一个动态库替换 VO，仍有干扰桌面在用公共池的风险。

| 应用 | 本次板上入口权限 | 重点核验 |
| --- | --- | --- |
| camera | 0775 | 含 YVU420SP 路径、RAW 导入、IVPS 区域以及额外内存映射。分清预览层与控件层，核对预览亮度和方向。 |
| classifier | 0644 | 区分模型选择页和持续推理帧。 |
| detector | 0775 | 核对检测框能否与底图同步，以及重新进入后的池占用。 |
| find_blobs | 0644 | 检查彩色输入与标记坐标对齐。 |
| line_tracking | 0644 | 检查灰度或彩色图层与直线坐标对齐。 |
| thermal_camera | 0644 | 二进制含 MLX90640、设备缺失提示。外设不存在时，只能验证提示界面和退出。 |
| tof_camera | 0644 | 二进制含 PMOD_TOF100、SPI、设备缺失提示。外设不存在时，不能推断深度采集正常。 |

权限来自这批出厂文件，七份 SHA-256 均与 [应用清单](../app/camera_surface.py) 一致。五份 0644 文件通过受信任的动态加载器读取，需核对入口和依赖的身份、所属者以及运行环境。不要修改出厂权限。各程序的 `DT_RPATH` 为 `$ORIGIN/dl_lib`。本次七个目录里都未发现同名的 AX 或 Maix 共享库。OTA 后应重新检查应用和库，未知版本保持原有独占路径。

## 接口与内存池

- 板载七个程序均导入 VO 的构造、析构、init、deinit、get_unused_channel、add_channel、del_channel、push，未直接导入 AX_VO 系列调用。它们仍依赖真实的 VI、Frame、AX_IVPS_CropResizeTdp 和 AX_SYS_MinvalidateCache。桌面的 [设置适配层](../../../hardware/display/settings_vo.cpp) 省略了这些硬件操作，不能用于相机。
- SDK 本地副本 `build/ax/source/ax_middleware.hpp` 第 1624–1673、1770–1845 行显示，SYS 首次初始化先 AX_SYS_Init，再 AX_POOL_Exit、SetConfig、GetConfig 和 Init，最后一个引用释放时再调用 Exit、Deinit。这一计数在单个进程内有效。桌面保持运行时，由桌面负责公共池生命周期。子程序保持真正的 AX_SYS_Init 和 AX_SYS_Deinit，在本进程中阻止公共池 Exit 和重配。仍透传私有池、CreatePool、DestroyPool、分配和释放块。
- [相机适配层](../../../hardware/display/camera_vo.cpp) 应在 SetConfig 读取当前真实 GetConfig，按参数匹配且扣减可复用数量。考虑块大小排序，不能依赖数组顺序。核对 BlkSize、BlkCnt、MetaSize、CacheMode，并核对非空分区名及合并标记，防止误用不同属性的池。每个块只能计数一次。GetConfig 表明配置容量，无法证明运行时仍有足够的空闲块。SDK 对 SetConfig 失败只写日志，**必须将失败延续到 AX_POOL_Init**。不满足时退出本次启动，不得清空或重建公共池。
- 固件 `/opt/lib/libax_sys.so` 的 GetConfig 调用内核后复制 0x600 字节，与本地 16 个 96 字节 AX_POOL_CONFIG_T 一致。Init 在用户态主要执行加锁、调用内核和解锁，未见额外的进程内映射初始化。仍需实测子程序在真实 AX_SYS_Init 后能否取得配置、使用块、退出并重复进入。不得根据反汇编推断内核是否按进程登记。
- 本次核对的 `/usr/lib/libmaixcam_lib.so` SHA-256 为 `2876080212943be74da849129ee4d1ab1a3446b982f76a8c5ddcdb00cc99b379`，`/opt/lib/libax_sys.so` 为 `874b7b43ef67f4798ee093a2d925bd066ee8f4576d279d86c9b243b5cc2f09c0`。编译期建议核对 Frame 大小 48、AX_POOL_FLOORPLAN_T 大小 1536。源码路径为开发机本地构建缓存，可能不随发布包分发。

## 画面与退出

SDK 本地副本 `build/ax/source/maix_display_maixcam2.hpp` 第 108–120、303–345、604–642 行中，DSI 时序使用 480×640，逻辑画布为 640×480，VO 输出通道配置旋转 90°。截取 VO::push 时仍为逻辑坐标，由桌面的真实显示输出完成旋转。避免双重旋转、镜像或翻转。用合成的彩色角标和不对称文字即可核对方向，无需保存相机照片。

1. 图层 0 接受 640×480 的 RGB、灰度、NV12 或 NV21 等帧。AX_FORMAT_BGR888 是内存顺序 RGB，AX_FORMAT_RGB888 是 BGR。NV12 交织 UV，NV21 交织 VU。紧密布局的 RGB 占 921600 字节，YUV420 占 460800 字节。检查超出范围的宽高、行距、平面起点和裁剪区域。FIT_CONTAIN 通常已完成等比缩放，FIT_COVER 和 FIT_FILL 可能继续保留原始尺寸或裁剪元数据。不能将它们强制解释为紧密的 640×480 帧。
2. 图层 1 是另一个 VO 对象，常用 AX_FORMAT_ARGB8888 的内存顺序为 BGRA。按 alpha 混合，保持控件与底图同步。若只有图层 1 先显示外设缺失提示，可以在黑底上显示首个可见控件。监测时分别统计两个图层，不能据此认定采集成功。释放图层要丢弃上一帧的覆盖内容。
3. Frame 及其数据归 SDK 管理。VO::push 返回前完成复制，禁止保存 SDK 指针或代为释放。共享内存仅传递给当前前台，私有 socket 传递状态及确认。若同一时间有两个图层提交，串行化合成与提交。同步等待桌面确认会延长帧占用，先测持续帧率再决定是否增加单个最新帧缓冲。
4. 工厂相机需要真实硬件。私有挂载隔离显示与 PWM 并不能使相机停止采集。仅在获准时启动实测。用 [启动器](../native/settings_prepare.cpp) 的隔离模式隐藏用户媒体目录和物理输入，记录耗时、层号、尺寸和帧数。验证退出后桌面的显示计数继续增长、背光未中断、设备释放、重复启动不耗尽池。启动状态不明时不要自动再次启动应用。

可在板上只读复查 ELF。以下命令不会调用相机程序。七个程序按下方过滤和排序得到的导入符号清单 SHA-256 均为 `474c2556276c5d974a8cb7b71e1ae617c997b3bcb3a5781b0b6a92cac2f1beb4`。该值只比对选定的接口，应用文件本身仍需独立校验。

```sh
cd /maixapp/apps || exit 1
for app in camera classifier detector find_blobs line_tracking thermal_camera tof_camera
do
    printf '\n%s\n' "$app"
    readelf -d "$app/$app" | grep -E 'RPATH|RUNPATH|lib(maixcam_lib|ax_sys|ax_vo)'
    sha256sum "$app/$app"
    nm -D --undefined-only "$app/$app" | awk '{print $2}' | c++filt | grep -E 'maixcam2::VO::|AX_VO_|^AX_POOL_|^AX_SYS_(Init|Deinit)$' | LC_ALL=C sort | sha256sum
done
sha256sum /usr/lib/libmaixcam_lib.so /opt/lib/libax_sys.so
```
