#include "../context/board_catalog.hpp"
#include <cassert>
#include <set>

int main() {
    using namespace board_catalog;
    std::set<std::string> meanings;
    for (const auto &port : detail::ports) {
        const auto text = purpose(std::string(port.id));
        assert(text == port.purpose);
        assert(text.find_first_of("\n\r\t") == std::string::npos);
        assert(meanings.insert(text).second);
    }
    assert(purpose("").empty());
    assert(purpose("Camera").empty());
    assert(purpose("camera.new").empty());
    assert(purpose(std::string("camera\0copy", 11)).empty());
    assert(purpose("third_party").empty());
    assert(purpose("mono_depth_estimation").find("相对") != std::string::npos);
    assert(purpose("imu_ahrs").find("IMU") != std::string::npos);
    for (auto id : {"tof_camera", "thermal_camera", "thermal160_camera", "thermal256_camera",
                    "thermal256_night_vision"}) {
        const auto text = purpose(id);
        assert(text.find("外接") != std::string::npos);
        assert(text.find("模拟") != std::string::npos);
    }
    const auto device = hardware();
    for (auto term : {"AX630C", "1 GiB", "NPU", "摄像头", "触摸屏", "麦克风", "扬声器", "Wi-Fi", "蓝牙",
                      "IMU", "外接"}) {
        assert(device.find(term) != std::string::npos);
    }
}
