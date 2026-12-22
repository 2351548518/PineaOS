#pragma once
#include <algorithm>
#include <iterator>
#include <string>
#include <string_view>

// Descriptions of PineaSDK ports, keyed by their project.toml ids. An entry
// neither proves installation nor grants an action. Keep discovery and tool
// permissions in the caller, including for the desktop's non-app surfaces.
namespace board_catalog {
namespace detail {
struct Entry {
    std::string_view id;
    std::string_view purpose;
};
inline constexpr Entry ports[] = {{"app_store", "查看已装应用，从本地包或扫码安装"},
                                  {"benchmark", "跑分测试CPU、视觉、显示和NPU性能"},
                                  {"camera", "取景拍照、定时拍摄、录像和延时摄影"},
                                  {"classifier", "本地分类画面主体，显示类别和置信度"},
                                  {"desktop_monitor", "监看本机负载、温度、内存和网络趋势"},
                                  {"detector", "本地检测多类物体，标出位置和置信度"},
                                  {"face_emotion", "本地估计人脸表情类别供参考"},
                                  {"face_landmarks", "定位人脸轮廓和五官关键点"},
                                  {"face_recognizer", "本地登记人脸并比对已录入的人脸"},
                                  {"face_tracking", "追踪人脸中心偏移，可外接舵机云台"},
                                  {"find_blobs", "取色调阈值，找出色块边界和中心点"},
                                  {"gesture_classifier", "按手部关节识别静态手势类别"},
                                  {"go_desktop", "读取桌面状态，不获取屏幕图像"},
                                  {"go_pet", "轻摸桌面宠物并获取互动反馈"},
                                  {"hand_landmarks", "定位手指关节，显示手部关键点"},
                                  {"http_file_browser", "通过局域网HTTP只读共享指定目录"},
                                  {"human_pose", "从镜头画面提取人体骨骼关键点"},
                                  {"human_pose_classifier", "根据人体关节位置判断姿势类别"},
                                  {"image_generation", "离线绘制山水或照片转画，扩散模型需4GB版"},
                                  {"imu_ahrs", "用板载IMU测设备姿态和校准陀螺仪"},
                                  {"line_tracking", "检测路径线，计算方向和偏转角度"},
                                  {"local_chat", "离线查板况、时间和算式，本地大模型需4GB版"},
                                  {"local_vlm", "本地定格识物、提字，可选云端看图问答"},
                                  {"maixhub", "采集上传训练样本，扫码下载模型"},
                                  {"map_ocr_cam2", "云端解析和核验文档，也可本地提字"},
                                  {"map_omni_cam2", "云端实时语音或视频对话，支持打断"},
                                  {"map_vision_cam2", "定格图片后云端问答，可选本地物品定位"},
                                  {"map_voxcpm_cam2", "云端文字转语音，可选本人授权音色"},
                                  {"minicpm_go", "文字语音对话、调用工具执行任务与宠物互动"},
                                  {"modelbest_update", "检查设备固件版本和系统更新"},
                                  {"mono_depth_estimation", "从普通镜头估计相对远近，无绝对距离"},
                                  {"mouse", "触屏模拟USB鼠标，支持拖拽和滚动"},
                                  {"ocr", "本地识别镜头画面中的文字与位置"},
                                  {"photos", "浏览和排序照片视频、播放及回收站管理"},
                                  {"picoclaw", "通过本机PicoClaw网关对话和查看历史"},
                                  {"pinea_desk", "系统桌面、控制中心、应用切换和宠物陪伴"},
                                  {"rtmp_live", "按扫码配置向RTMP直播平台推流"},
                                  {"rtsp_stream", "向局域网播放器提供RTSP音视频流"},
                                  {"scan_qrcode", "本地扫描二维码、条形码和AprilTag"},
                                  {"self_learn_classifier", "用自采样本训练并识别自定义类别"},
                                  {"self_learn_tracker", "手动框选物体后连续追踪目标"},
                                  {"settings", "管理网络、蓝牙、亮度、音量和设备配置"},
                                  {"speech", "本地识别数字和唤醒词，可选云端听写"},
                                  {"thermal160_camera", "外接TN160串口模组测温，内置模拟样图"},
                                  {"thermal256_camera", "外接256热像模组测温和超分，提供模拟样图"},
                                  {"thermal256_night_vision", "融合外接256热像和可见光，提供模拟样图"},
                                  {"thermal_camera", "外接MLX90640阵列测温，内置模拟样图"},
                                  {"tof_camera", "外接ToF100按毫米测距，内置模拟样图"},
                                  {"tracker_counter", "跟踪行人并统计穿过计数区的人数"},
                                  {"usb_hand_ctrl", "用食指移动和捏合控制电脑USB触控"},
                                  {"usb_pose_mario", "用身体姿态模拟电脑USB键盘按键"},
                                  {"webrtc_stream", "在浏览器实时观看WebRTC视频，无音频"},
                                  {"yolo11_seg", "按物体实例标出像素级分割区域"},
                                  {"yolo_obb", "用带角度的旋转框定位倾斜物体"},
                                  {"yoloworld", "按单个类别检测目标，默认检测人"}};
constexpr bool valid() {
    std::string_view previous;
    for (const auto &row : ports) {
        if (row.id <= previous || row.purpose.empty())
            return false;
        previous = row.id;
    }
    return true;
}
static_assert(valid(), "App IDs must be unique and sorted, descriptions nonempty");
} // namespace detail

inline std::string purpose(const std::string &id) {
    const auto *end = std::end(detail::ports);
    const auto *it =
        std::lower_bound(std::begin(detail::ports), end, std::string_view(id),
                         [](const detail::Entry &row, std::string_view key) { return row.id < key; });
    if (it == end || it->id != id)
        return {};
    return std::string(it->purpose);
}

// Hardware profile for this 1 GiB board. See pineacam-docs/README.md,
// MiniCPM_Go/docs/{compute_and_display,vision_cost}.md, PineaDesk/docs/balanced_memory.md,
// PineaBluetooth/README.md and the imu_ahrs, thermal and ToF adapters.
// Live load, connectivity, permissions and peripheral presence may vary.
inline std::string hardware() {
    return "松果CAM（MaixCAM2），Ubuntu 22.04 ARM64，AX630C双核Cortex-A53，"
           "NPU峰值3.2 TOPS（INT8），总内存1 GiB，部分预留给媒体和NPU。"
           "板载摄像头、2.4英寸640×480触摸屏、双麦克风、扬声器、IMU（加速度和陀螺仪）、"
           "Wi-Fi 6、蓝牙，支持USB和PMOD扩展。"
           "热成像、ToF测距、舵机云台需外接，模拟样图不能代表实测。"
           "硬件规格不能证明当前连接、空闲或授权状态。";
}
} // namespace board_catalog
