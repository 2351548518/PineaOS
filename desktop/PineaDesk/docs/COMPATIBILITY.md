# 0.13.0 应用兼容清单

固件 1.1.12。统计只包括 52 个用户应用。新桌面由系统直接启动，已从应用注册表移除。

35 个 Python 入口通过校验，8 个原生入口可以托管显示和触控，2 个入口优先使用内置系统页。点击时仍会根据入口版本、内存和设备状态做检查。3 个入口走独立进程，4 个受物理内存限制。轻点直接打开，长按松手直接兼容启动。

[板端适配测试](../tests/adapter_check.py)用合成像素和触摸事件检验了 35 个 Python 入口的 494 处接口调用。没有逐一启用各应用的传感器、推流、键盘控制或联网功能。8 个原生入口均已在板上启动，验证系统手势与返回。具体测试方法和限制见 [0.13 实测](desktop_repairs.md)。

| 应用 ID | 默认路径 | 说明 |
| --- | --- | --- |
| `benchmark` | Python 托管 | 本版真机验证托管与独立选择页。正式跑分请长按兼容打开。 |
| `imu_ahrs` | Python 托管 | 真机显示姿态，未校准或记录读数。 |
| `minicpm_go` | Python 托管 | 本版真机验证聊天、后台和 AI 入口及导航。 |
| `app_store` | 原生托管 | 安装更新请长按走兼容启动。 |
| `camera` | 原生托管 | 拍照录像请长按走兼容启动。 |
| `classifier` | 原生托管 | 已测连续预览与返回，未评估识别准确率。 |
| `desktop_monitor` | Python 托管 | 容量单位换算通过，未连接电脑服务。 |
| `detector` | 原生托管 | 已测连续预览与返回，未评估识别准确率。 |
| `face_emotion` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `face_landmarks` | Python 托管 | 已测试关键点子集索引，未验证识别精度。 |
| `face_recognizer` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `face_tracking` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `find_blobs` | 原生托管 | 实测相机预览与返回。串口联动请长按兼容打开。 |
| `gesture_classifier` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `hand_landmarks` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `http_file_browser` | Python 托管 | 局域网文件共享，请核对可见范围。 |
| `human_pose` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `human_pose_classifier` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `line_tracking` | 原生托管 | 实测相机预览与返回。串口联动请长按兼容打开。 |
| `mono_depth_estimation` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `mouse` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `ocr` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `photos` | 系统相册 | 本地照片缩略图、放大、翻页。视频使用原版相册。 |
| `rtmp_live` | Python 托管 | 已测试地址解析，未实际推流。 |
| `rtsp_stream` | Python 托管 | 可能打开音视频和网络服务。 |
| `self_learn_classifier` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `self_learn_tracker` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `settings` | 系统设置 | 板况、容量和控制中心已接入。完整硬件选项在右上角。 |
| `thermal256_camera` | Python 托管 | 已测数组缩放，未验证硬件成像。 |
| `thermal256_night_vision` | Python 托管 | 已测数组缩放，未验证硬件成像。 |
| `thermal_camera` | 原生托管 | 实测首页和导航，未验证外接传感器读数。 |
| `tof_camera` | 原生托管 | 实测首页和导航，未验证外接传感器读数。 |
| `tracker_counter` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `yolo11_seg` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `yolo_obb` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `yoloworld` | Python 托管 | 已核验接口，实际功能依赖设备、模型和可用内存。 |
| `image_generation` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。模型大小仍受可用内存限制。 |
| `local_chat` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。模型大小仍受可用内存限制。 |
| `local_vlm` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。模型大小仍受可用内存限制。 |
| `maixhub` | Python 托管 | 额外校验入口模块，不允许桌面伙伴读屏。 |
| `map_ocr_cam2` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。设备和推理按需启动，保留原有授权。 |
| `map_omni_cam2` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。设备和推理按需启动，保留原有授权。 |
| `map_vision_cam2` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。设备和推理按需启动，保留原有授权。 |
| `map_voxcpm_cam2` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。设备和推理按需启动，保留原有授权。 |
| `modelbest_update` | 兼容启动 | 系统更新涉及替换文件及重启，保留厂商流程。 |
| `picoclaw` | 兼容启动 | 直接控制背光，且当前入口权限不符合托管要求。 |
| `scan_qrcode` | 托管扫码 | 本地扫码保留桌面串口监听。仅在申请串口输出时让出监听，原厂兼容入口在启动前申请。多次实际使用串口可能需要更新绘制进程。 |
| `speech` | Rust 模型窗口 | 桌面使用原生客户端，Agent 使用托管入口。设备和推理按需启动，保留原有授权。 |
| `thermal160_camera` | Python 托管 | 限定本机签名、root 组和设备翻转参数，需 UART2。 |
| `usb_hand_ctrl` | Python 托管 | 使用摄像头和 USB 输入。 |
| `usb_pose_mario` | Python 托管 | 可能向连接电脑发送键盘事件。 |
| `webrtc_stream` | Python 托管 | 可能打开音视频和网络服务。 |
