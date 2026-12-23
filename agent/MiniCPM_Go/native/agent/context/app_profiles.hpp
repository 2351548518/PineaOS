#pragma once
#include <map>
#include <string>
#include <utility>

// Compatibility names for reviewed ports. These are aliases, not an inventory
// or a grant. The desktop registry supplies the current display name and ID.
namespace board_env {
using std::string;
using Names = std::map<string, string>;
inline constexpr std::pair<const char *, const char *> targets[] = {

    {"settings", "设置"},
    {"benchmark", "跑分"},
    {"imu_ahrs", "姿态解算"},
    {"desktop_monitor", "桌面监视器"},
    {"camera", "相机"},
    {"classifier", "AI 分类器"},
    {"detector", "AI 检测器"},
    {"face_emotion", "人脸情绪"},
    {"face_landmarks", "人脸关键点"},
    {"face_recognizer", "人脸识别"},
    {"face_tracking", "人脸追踪"},
    {"find_blobs", "寻找色块"},
    {"gesture_classifier", "手势分类"},
    {"hand_landmarks", "手关键点"},
    {"human_pose_classifier", "人体姿态分类"},
    {"human_pose", "人体姿态"},
    {"line_tracking", "巡线"},
    {"mono_depth_estimation", "深度估计"},
    {"ocr", "文字识别"},
    {"self_learn_classifier", "自学习分类"},
    {"self_learn_tracker", "自学习追踪"},
    {"thermal_camera", "热成像仪"},
    {"tof_camera", "ToF相机"},
    {"tracker_counter", "跟踪计数"},
    {"yolo11_seg", "YOLO11 分割"},
    {"yolo_obb", "OBB 检测"},
    {"yoloworld", "YOLO-World"},
    {"local_chat", "本地聊天"},
    {"local_vlm", "本地视觉大模型"},
    {"image_generation", "图像生成"},
    {"map_vision_cam2", "MiniCPM-V 视觉理解"},
    {"map_ocr_cam2", "MiniCPM-OCR 文档识别"},
    {"map_omni_cam2", "MiniCPM-O Harness"},
    {"map_voxcpm_cam2", "语音合成"},
    {"speech", "语音识别"},
    {"app_store", "应用商店"},
    {"http_file_browser", "文件共享"},
    {"maixhub", "MaixHub"},
    {"modelbest_update", "面壁更新"},
    {"mouse", "触控板"},
    {"photos", "相册"},
    {"picoclaw", "PicoClaw"},
    {"rtmp_live", "RTMP 直播"},
    {"rtsp_stream", "RTSP 推流"},
    {"scan_qrcode", "扫码器"},
    {"thermal160_camera", "热成像 160"},
    {"thermal256_camera", "热成像 256"},
    {"thermal256_night_vision", "夜视融合"},
    {"usb_hand_ctrl", "手势触控"},
    {"usb_pose_mario", "体感按键"},
    {"webrtc_stream", "WebRTC 视频"}};
inline const Names &titles() {
    static const Names value(std::begin(targets), std::end(targets));
    return value;
}
// Public package name and native window title sometimes differ.
inline string packageName(const string &id) {
    static const Names other = {{"benchmark", "跑分测试"},
                                {"map_voxcpm_cam2", "VoxCPM 语音合成"},
                                {"http_file_browser", "HTTP 文件浏览器"},
                                {"maixhub", "MaixHub 客户端"},
                                {"mouse", "鼠标模拟"},
                                {"scan_qrcode", "扫描二维码"},
                                {"self_learn_tracker", "自学习检测器"},
                                {"thermal160_camera", "热成像仪160"},
                                {"thermal256_camera", "热成像仪256"},
                                {"thermal256_night_vision", "热融合夜视仪"},
                                {"usb_hand_ctrl", "手势控制鼠标"},
                                {"usb_pose_mario", "姿态控制键盘"},
                                {"webrtc_stream", "WebRTC 推流"},
                                {"minicpm_go", "MiniCPM Go"}};
    auto i = other.find(id);
    if (i != other.end())
        return i->second;
    auto j = titles().find(id);
    return j != titles().end() ? j->second : string{};
}
inline string windowTitle(const string &id) {
    static const Names other = {{"benchmark", "性能测试"},
                                {"local_chat", "随身问答"},
                                {"image_generation", "灵感画室"},
                                {"local_vlm", "本地视觉"},
                                {"map_vision_cam2", "视觉问答"},
                                {"map_ocr_cam2", "文档识别"},
                                {"map_omni_cam2", "实时对话"},
                                {"map_voxcpm_cam2", "语音合成"},
                                {"scan_qrcode", "本地扫描"},
                                {"desktop_monitor", "性能监视器"},
                                {"face_emotion", "表情识别"},
                                {"face_tracking", "人脸跟踪"},
                                {"find_blobs", "色块识别"},
                                {"hand_landmarks", "手部关键点"},
                                {"http_file_browser", "文件共享"},
                                {"human_pose_classifier", "姿态分类"},
                                {"line_tracking", "视觉巡线"},
                                {"maixhub", "MaixHub"},
                                {"mono_depth_estimation", "单目深度"},
                                {"mouse", "触控板"},
                                {"self_learn_tracker", "自学习跟踪"},
                                {"thermal160_camera", "热成像 160"},
                                {"thermal256_camera", "热成像 256"},
                                {"thermal256_night_vision", "夜视融合"},
                                {"thermal_camera", "热成像 32"},
                                {"tof_camera", "深度测距"},
                                {"usb_hand_ctrl", "手势触控"},
                                {"usb_pose_mario", "体感按键"},
                                {"webrtc_stream", "WebRTC 视频"},
                                {"yolo11_seg", "实例分割"},
                                {"yolo_obb", "旋转目标检测"},
                                {"yoloworld", "目标检测"}};
    auto it = other.find(id);
    return it == other.end() ? packageName(id) : it->second;
}
inline string label(const string &id) {
    auto name = packageName(id), page = windowTitle(id);
    return page == name ? name : name + "（页名" + page + "）";
}

} // namespace board_env
