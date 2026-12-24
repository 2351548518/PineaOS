# 松果 CAM 应用目录

这里包含 51 个 Rust 应用。每个目录名对应板端应用 ID。第 52 个应用 [MiniCPM Go](../agent/MiniCPM_Go/README.md) 独立构建。下文记录迁移前固件 1.1.12 的验收结果，不代表新版本已部署。

[PineaDesk](../desktop/PineaDesk/README.md) 管理桌面、触控和应用切换。[PineaSDK](../frameworks/PineaSDK/README.md) 提供画布、事件、硬件接口和板端构建说明。[历史测试](../frameworks/PineaSDK/docs/app_migration.md) 记录了当时的应用加载耗时。

## 构建与测试

在仓库根运行以下命令。Cargo 使用工作区锁文件，不需要第三方 crate。最后一条只在已配置 Windows 交叉编译工具链和配套链接文件时运行。

~~~powershell
cargo check --locked --offline --workspace --all-targets --target aarch64-unknown-linux-gnu
cargo check --locked --offline -p pinea-human-pose --target aarch64-unknown-linux-gnu
python -IB -X utf8 frameworks/PineaSDK/tools/check_apps.py
python -IB apps/human_pose/build.py --test --bundle
~~~

单应用构建生成 `apps/human_pose/build/` 下的 `libapp.so`、`tests` 和 `human_pose.zip`。安装包供 ABI 16 宿主使用，不会自动安装到板端。部分应用复用同级目录的 Rust 模块，单独构建时请保留仓库目录结构。

私有构建的[手势分类](gesture_classifier/README.md)可使用自己的备份生成模型。公开安装包直接使用设备上的原厂数据。原厂程序、图标及备份目录不随仓库分发。如需校验或导出原程序，将 `PINEA_BACKUP_ROOT` 指向包含 `pre-rust-016` 子目录的本地备份根目录。

新增或修改应用元数据后，在仓库根运行 `python -IB -X utf8 frameworks/PineaSDK/tools/index_projects.py --write` 更新此索引。

## 分项验收

- [桌面监视器](desktop_monitor/README.md)  真板读取 CPU、内存、温度与网络统计。以合成二维码和回环 HTTP 服务器实测配对以及显示电脑状态，未连接用户的电脑监控端。
- [HTTP 文件浏览器](http_file_browser/README.md)  只读共享选定目录。真板隔离挂载临时数据，实测配对、预览、分段下载、摘要、边界校验和关闭。真实局域网传输仍为明文。
- [应用商店](app_store/README.md)  新版管理已安装应用、本机 ZIP 和 MaixHub 下载链接。用临时目录测试安装、回滚与重复安装拒绝。尚无完整商店目录或卸载功能。
- [MaixHub 客户端](maixhub/README.md)  采集样本、二维码配对和导入模型。使用合成数据测试协议和文件导入，未上传实拍样本。
- [ModelBest 更新](modelbest_update/README.md)  Rust 更新界面调用固件的系统更新引擎。用模拟状态机测试检查、确认和恢复，未执行真实更新或重启。
- [PicoClaw](picoclaw/README.md)  本机网关的会话、语音选题和历史。协议、授权和回包在模拟网关验证，尚未连接外部智能体。
- [人脸跟踪](face_tracking/README.md)  人脸跟踪、识别、USB 手势、姿态控制验证了真正的板载镜头、模型预览、暂停与恢复。人脸注册、USB 输出和驱动舵机仍待实测。
- [鼠标模拟器](mouse/README.md)  支持试滑、调速、左右键、锁定拖拽和滚动。仅验证模拟输出，未对电脑发送输入。
- [热成像](thermal_camera/README.md)  三种分辨率的热成像、夜视与深度测距均已验证模拟数据渲染，真实模组尚待验证。
- [RTSP 推流](rtsp_stream/README.md)  RTSP、RTMP、WebRTC 使用合成设备和模拟服务器验证进程通信、预览和停止，未推送真实音视频或变更网络。
- [本地对话](local_chat/README.md)  本机 1 GiB 版本采用轻量模式，测试覆盖状态、计算、程序绘图、风格处理、目标检测与 OCR。需要 4 GiB 的模型未在本机运行。语音、绘图和视觉理解的限制见各自说明。
- [MiniCPM 视觉理解](map_vision_cam2/README.md)  四个 MAP 界面按需使用 MiniCPM Go 的个人账号传输模块，不调用原扫码登录。已验证模式切换、确认和本地生成图片的识别，未向外发送真实数据。
- [相机](camera/README.md)  双通道预览与拍摄，板上验收 JPEG、缩略图、RAW、H.264 + AAC 和延时视频。现场测试使用私有目录，未留存影像。
- [系统设置](settings/README.md)  15 个入口均做真机只读测试。支持受限 Wi-Fi 接入和保存、USB 启动配置、时区、音量、自启和电源等操作。未改真实网络与系统配置，未实现独立安装 MaixPy 和运行库。
- [跑分](benchmark/README.md)  五种独立负载。CPU、CV、NPU 和短时稳态测试使用合成数据，显示提交测试用桌面实测六种尺寸。新旧分数不可直接比较。
- [相册](photos/README.md)  实测隔离相机写入、缩略图、照片预览与返回。合成音视频在空设备和低音量扬声器通过，未读取或删除用户照片。
- [图像分类](classifier/README.md)  MobileNetV2 真机预览和分类。目标检测使用独立 detector 应用和 YOLOv5s。
- [巡线](line_tracking/README.md)  巡线和色块应用支持 320 × 240 取色、二值、阈值保存和可选串口。真机使用合成图验证报文，未连接外部接收设备。
- [YOLO-World 检测](yoloworld/README.md)  本地人体检测实测。自定义词需要另行启动录音并确认保存，真实录音和特征写入未测。
- [姿态解算](imu_ahrs/README.md)  实测读取、换轴、暂停、校准流程及退出。1147 个样本中有 704 个静止样本。校准写入和读回在内存完成，未改真实设备偏差。
- [二维码扫描](scan_qrcode/README.md)  真机三次开关镜头，用合成二维码、EAN-13 和 TAG36H11 验证解码。模拟串口验证单次和限时连续去重上报，未解析现实画面或向真实串口发送数据。

视觉应用验收覆盖真板取帧、暂停、恢复、托管加载和退出。自学习分类另用合成图和隔离临时目录验证训练、推理、清空和撤回。自学习跟踪测试实际框选，跟踪计数测试合成轨迹跨线。视觉识别不保存画面或结果，未评估识别准确率。相机应用验收曾短暂在板端私有内存目录保存媒体，测试结束已清理。软件版本和硬件变化后须重新验收。

## 已替换板端旧程序入口 · 24

| 应用 | 项目目录 |
|---|---|
| 跑分 | [benchmark](benchmark/README.md) |
| 相机 | [camera](camera/README.md) |
| 图像分类 | [classifier](classifier/README.md) |
| 桌面监视器 | [desktop_monitor](desktop_monitor/README.md) |
| 目标检测 | [detector](detector/README.md) |
| 表情识别 | [face_emotion](face_emotion/README.md) |
| 人脸关键点 | [face_landmarks](face_landmarks/README.md) |
| 色块检测 | [find_blobs](find_blobs/README.md) |
| 手势分类 | [gesture_classifier](gesture_classifier/README.md) |
| 手部关键点 | [hand_landmarks](hand_landmarks/README.md) |
| HTTP 文件浏览器 | [http_file_browser](http_file_browser/README.md) |
| 人体姿态 | [human_pose](human_pose/README.md) |
| 姿态分类 | [human_pose_classifier](human_pose_classifier/README.md) |
| 姿态解算 | [imu_ahrs](imu_ahrs/README.md) |
| 巡线 | [line_tracking](line_tracking/README.md) |
| 单目深度 | [mono_depth_estimation](mono_depth_estimation/README.md) |
| 文字识别 | [ocr](ocr/README.md) |
| 相册 | [photos](photos/README.md) |
| 二维码扫描 | [scan_qrcode](scan_qrcode/README.md) |
| 自学习分类 | [self_learn_classifier](self_learn_classifier/README.md) |
| 自学习跟踪 | [self_learn_tracker](self_learn_tracker/README.md) |
| 跟踪计数 | [tracker_counter](tracker_counter/README.md) |
| 实例分割 | [yolo11_seg](yolo11_seg/README.md) |
| 旋转目标检测 | [yolo_obb](yolo_obb/README.md) |

## 桌面默认使用新版，原程序待验收后移除 · 27

| 应用 | 项目目录 |
|---|---|
| 应用商店 | [app_store](app_store/README.md) |
| 人脸识别 | [face_recognizer](face_recognizer/README.md) |
| 人脸跟踪 | [face_tracking](face_tracking/README.md) |
| 图像生成 | [image_generation](image_generation/README.md) |
| 本地对话 | [local_chat](local_chat/README.md) |
| 本地视觉语言模型 | [local_vlm](local_vlm/README.md) |
| MaixHub 客户端 | [maixhub](maixhub/README.md) |
| MiniCPM 文档识别 | [map_ocr_cam2](map_ocr_cam2/README.md) |
| MiniCPM-O Harness | [map_omni_cam2](map_omni_cam2/README.md) |
| MiniCPM 视觉理解 | [map_vision_cam2](map_vision_cam2/README.md) |
| VoxCPM 语音合成 | [map_voxcpm_cam2](map_voxcpm_cam2/README.md) |
| ModelBest 更新 | [modelbest_update](modelbest_update/README.md) |
| 鼠标模拟器 | [mouse](mouse/README.md) |
| PicoClaw | [picoclaw](picoclaw/README.md) |
| RTMP 直播 | [rtmp_live](rtmp_live/README.md) |
| RTSP 推流 | [rtsp_stream](rtsp_stream/README.md) |
| 系统设置 | [settings](settings/README.md) |
| 语音识别 | [speech](speech/README.md) |
| 160 热成像 | [thermal160_camera](thermal160_camera/README.md) |
| 256 热成像 | [thermal256_camera](thermal256_camera/README.md) |
| 256 热成像夜视 | [thermal256_night_vision](thermal256_night_vision/README.md) |
| 热成像 | [thermal_camera](thermal_camera/README.md) |
| ToF 测距 | [tof_camera](tof_camera/README.md) |
| USB 手势控制 | [usb_hand_ctrl](usb_hand_ctrl/README.md) |
| USB 姿态控制 | [usb_pose_mario](usb_pose_mario/README.md) |
| WebRTC 推流 | [webrtc_stream](webrtc_stream/README.md) |
| YOLO-World 检测 | [yoloworld](yoloworld/README.md) |
