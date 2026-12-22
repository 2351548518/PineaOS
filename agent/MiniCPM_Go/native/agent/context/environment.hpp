#pragma once
#include "board_catalog.hpp"
#include <cerrno>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <utility>

// Shared by the prompt projection and the native window binder. Registry
// metadata, paths and arbitrary package names never enter model instructions.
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

namespace detail {
struct FD {
    int fd;
    explicit FD(int n) : fd(n) {}
    FD(const FD &) = delete;
    ~FD() {
        if (fd >= 0)
            close(fd);
    }
};
inline string strip(const string &x) {
    auto l = x.find_first_not_of(" \r\t\n");
    return l == string::npos ? string() : x.substr(l, x.find_last_not_of(" \r\t\n") - l + 1);
}
enum class Entry { verified, denied, absent };
inline Entry entry(int root, const string &id, const string &cmd) {
    FD dir(openat(root, id.c_str(), O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW));
    if (dir.fd < 0)
        return errno == EACCES ? Entry::denied : Entry::absent;
    for (const auto &name : {string("main.sh"), string("main.py"), id}) {
        if (!cmd.empty() && cmd != name)
            continue;
        struct stat st{};
        if (!fstatat(dir.fd, name.c_str(), &st, AT_SYMLINK_NOFOLLOW)) {
            if (S_ISREG(st.st_mode))
                return Entry::verified;
        } else if (errno == EACCES)
            return Entry::denied;
    }
    return Entry::absent;
}
} // namespace detail

// One immutable snapshot per worker segment. Match the desktop's app.info
// sections and actual entry points. A missing file is not an empty device.
struct Snapshot {
    bool available = false;
    Names apps;
    size_t extra = 0;
    std::set<string> registryOnly;
    static Snapshot read(const char *path = "/maixapp/apps") {
        Snapshot s;
        detail::FD root(open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW));
        if (root.fd < 0)
            return s;
        detail::FD file(openat(root.fd, "app.info", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC));
        struct stat st{};
        if (file.fd < 0 || fstat(file.fd, &st) || !S_ISREG(st.st_mode) || st.st_size <= 0 ||
            st.st_size > 262144)
            return s;
        string bytes(size_t(st.st_size), '\0');
        for (size_t n = 0; n < bytes.size();) {
            auto count = ::read(file.fd, bytes.data() + n, bytes.size() - n);
            if (count <= 0)
                return s;
            n += size_t(count);
        }
        if (bytes.find('\0') != string::npos)
            return s;
        if (bytes.rfind("\xef\xbb\xbf", 0) == 0)
            bytes.erase(0, 3);
        std::istringstream in(bytes);
        string line, id, cmd;
        std::set<string> seen;
        auto save = [&] {
            string key = id;
            for (auto &ch : key)
                if (ch >= 'A' && ch <= 'Z')
                    ch += 'a' - 'A';
            if (id.empty() || id.size() > 255 || id.front() == '-' ||
                id.find_first_not_of(
                    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") !=
                    string::npos ||
                key == "launcher" || key == "pinea_desk" || key == "basic" || !seen.insert(id).second ||
                (!cmd.empty() && cmd != "main.sh" && cmd != "main.py" && cmd != id))
                return;
            auto name = packageName(id);
            const auto entry = detail::entry(root.fd, id, cmd);
            if (entry != detail::Entry::verified) {
                // Some system packages deny enumeration by the worker UID.
                // Only admit a registered, root-owned, non-writable directory
                // as metadata. Never treat it as a verified launch candidate.
                struct stat info{};
                if (entry != detail::Entry::denied || name.empty() || cmd.empty() ||
                    fstatat(root.fd, id.c_str(), &info, AT_SYMLINK_NOFOLLOW) ||
                    !S_ISDIR(info.st_mode) || info.st_uid != 0 || (info.st_mode & 0022))
                    return;
                s.registryOnly.insert(id);
            }
            if (name.empty())
                ++s.extra;
            else
                s.apps.emplace(id, name);
        };
        while (std::getline(in, line)) {
            auto part = detail::strip(line);
            if (part.empty() || part.front() == '#' || part.front() == ';')
                continue;
            if (part.front() == '[') {
                save();
                id.clear();
                cmd.clear();
                auto end = part.find(']');
                if (end == string::npos)
                    continue;
                auto tail = detail::strip(part.substr(end + 1));
                if (tail.empty() || tail[0] == '#' || tail[0] == ';')
                    id = part.substr(1, end - 1);
            } else if (!id.empty()) {
                auto eq = part.find('=');
                if (eq == string::npos)
                    continue;
                auto key = detail::strip(part.substr(0, eq));
                for (char &c : key)
                    if (c >= 'A' && c <= 'Z')
                        c += 'a' - 'A';
                if (key == "exec")
                    cmd = detail::strip(part.substr(eq + 1));
            }
        }
        save();
        s.available = !s.apps.empty() || s.extra != 0;
        return s;
    }
    // Only explicitly reviewed, inert landing pages can be selected by
    // function alone. Photos, sensors, streaming, USB and installs are not
    // indirectly authorized. The desktop verifies the target again on open.
    Names browseCandidates() const {
        Names result;
        if (available)
            for (const auto id :
                 {"settings", "benchmark", "local_chat", "image_generation", "local_vlm", "speech",
                  "map_ocr_cam2", "map_vision_cam2", "map_omni_cam2", "map_voxcpm_cam2"}) {
                if (apps.count(id) && !registryOnly.count(id))
                    result.emplace(id, titles().at(id));
            }
        return result;
    }
    // No device is opened. Node visibility describes a driver, not device
    // readiness, actual data, network reachability or consent to observe.
    static string drivers() {
        string labels;
        for (auto node : {std::pair<const char *, const char *>{"/dev/npu", "NPU"},
                          {"/sys/class/net/wlan0", "WLAN"},
                          {"/sys/class/bluetooth/hci0", "蓝牙"},
                          {"/sys/class/sound/card0", "声卡"},
                          {"/dev/ax_mipi_rx", "MIPI 接收"}})
            if (access(node.first, F_OK) == 0)
                labels += (labels.empty() ? "" : "、") + string(node.second);
        return labels.empty() ? "" : "本轮可见驱动节点：" + labels + "。只核对节点，未测试设备。";
    }
    string facts(bool full, const Names &focus = {}) const {
        string out = "\n【本机环境，只作事实依据】";
        out += board_catalog::hardware();
        if (full) {
            static const auto nodes = drivers();
            out += nodes + "\nPineaDesk 系统桌面：" + board_catalog::purpose("pinea_desk") + "。";
        }
        if (!available)
            return out + "本次无法核实安装清单。不能凭常识断言已安装。";
        out += "桌面共登记 " + std::to_string(apps.size() + extra) + " 个应用";
        if (apps.count("minicpm_go"))
            out += "（含 MiniCPM Go 自身）";
        if (extra)
            out += "，另有 " + std::to_string(extra) + " 个未收录用途的条目已计入总数";
        out += "。目录只说明用途，不证明已打开、已执行或外设已接入。实际操作以本轮工具范围及回执为准。";
        if (full)
            out += "按功能推荐已安装应用时，优先用桌面名称。括号内为应用内标题，左侧英文为 ID。\n";
        for (const auto &p : apps)
            if (full || focus.count(p.first))
                out += "\n" + p.first + "=" + label(p.first) + " · " + board_catalog::purpose(p.first) +
                       (registryOnly.count(p.first) ? "（仅登记，启动时核验）" : "");
        return out;
    }
};
inline const Snapshot &current() {
    static const Snapshot value = Snapshot::read();
    return value;
}
} // namespace board_env
