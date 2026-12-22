# 松果 CAM 1 GiB 均衡内存配置

本记录适用于这块运行 1.1.12 和 PineaDesk 的开发板。已在桌面空闲时完成一次重启，启动参数及硬件池地址均已核对。仅修改 /boot/configs 中的 maix_memory_cmm。开机后逐字节对照原配置，其他字段均未变化。官方配置说明见 [MaixPy 内存使用说明](https://wiki.sipeed.com/maixpy/doc/zh/pro/memory.html)。

| 项目 | 原配置 | 均衡配置 |
|---|---:|---:|
| maix_memory_cmm | -1 | 320 |
| 内核启动参数 | mem=512M | mem=704M |
| Linux MemTotal | 457732 KiB | 653572 KiB |
| CMM 容量 | 512 MiB | 320 MiB |
| CMM 起始物理地址 | 0x60000000 | 0x6C000000 |
| CMM 结束物理地址 | 0x7FFFFFFF | 0x7FFFFFFF |

Linux 可见内存增加 191.25 MiB。测试完成、宠物识别恢复后，MemAvailable 为 348.7 MiB，CMM 已用 137.2 MiB。可用内存会随工作量变化，硬件池和 Linux 空闲内存不能直接合并。此次没有配置交换空间或更改桌面预热策略。

## 负载验证

在安装版本上短测 22 个应用，共打开 31 次。测试时桌面宠物临时释放摄像头，每次退出 CMM 均回到 62,688 KiB、25 块。合计 1001 次采样均有背光和有效显示层。内核日志未见 OOM 或内存分配失败。未保存或上传测试画面，未启用 USB 控制、舵机、录音或录像。

- [两轮开关测试](../../../frameworks/PineaSDK/tests/reopen.py) 的相机、分类、检测、巡线、色块共 10 次，CMM 峰值 116,772 KiB。人体姿态、自学习分类、自学习跟踪、跟踪计数共 8 次，峰值 127,008 KiB。
- 另外 13 个应用使用 [桌面托管测试](../../../frameworks/PineaSDK/tests/hosted.py) 和同样的采样逻辑。第三帧计时从预热进程收到唤醒请求开始。人脸识别的硬件池采样值最高，剩余约 160 MiB。本次只覆盖短时采样，不能据此保证高分辨率录像、多路推流或更大模型的内存余量。

| 应用 | CMM 峰值 MiB | 第三帧 ms | 显示采样 |
|---|---:|---:|---:|
| mono_depth_estimation | 141.3 | 925 | 31 |
| yolo11_seg | 116.4 | 552 | 31 |
| ocr | 117.4 | 520 | 28 |
| face_recognizer | 160.0 | 1498 | 36 |
| hand_landmarks | 98.4 | 432 | 28 |
| yolo_obb | 106.7 | 447 | 26 |
| face_landmarks | 118.9 | 529 | 28 |
| face_emotion | 101.9 | 454 | 27 |
| gesture_classifier | 98.4 | 429 | 27 |
| human_pose_classifier | 105.1 | 449 | 27 |
| face_tracking | 117.2 | 546 | 28 |
| usb_hand_ctrl | 98.4 | 516 | 28 |
| usb_pose_mario | 108.7 | 496 | 27 |

## 恢复到默认分配

原文件保存在板端 `/root/pineadesk-rollback/memory-320-<原启动标记>/configs.original`，权限 0600。包含设备设置，请勿公开。恢复脚本只还原内存字段，保留后续对其他设置的修改。脚本做过模拟恢复和模拟重启失败回滚测试，未对真板再执行一次恢复重启。

仅在需要回退时，确保板子供电稳定、SSH 可用且桌面空闲。在板端以 root 执行以下命令，成功后会立即请求重启。

```sh
python3 -IB /root/pinea-v016-72e9/desk/tools/memory_320.py restore
```

历史脚本绑定原设备的启动标记，仅留在设备和本机，不纳入公开仓库。apply 操作仅适用于最初启动的那次会话。已经完成切换，不应重复运行。
