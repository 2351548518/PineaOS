// Private probe for the leased AX620E 4.0.39 pipe. No sensor register, lens,
// exposure, sharpness, motor or persistence APIs. Not linked into production.
#include <ax_isp_api.h>
#include <cstring>

namespace {
static_assert(ISP_VERSION_MAJOR == 4 && ISP_VERSION_MINOR == 0 && ISP_VERSION_MINOR2 == 39);
AX_ISP_IQ_AF_STAT_PARAM_T saved{};
bool touched = false;

bool valid() {
    AX_ISP_VERSION_T version{};
    AX_SNS_ATTR_T sensor{};
    return !AX_ISP_GetVersion(&version) &&
           !std::strncmp(version.szIspVersion, ISP_VERSION, sizeof(version.szIspVersion)) &&
           !AX_ISP_GetSnsAttr(0, &sensor) && sensor.nWidth == 2560 && sensor.nHeight == 1440 &&
           sensor.fFrameRate == 20.f && !sensor.bTestPatternEnable;
}
} // namespace

extern "C" int af24_read() {
    AX_ISP_IQ_AF_STAT_PARAM_T params{};
    if (!valid() || AX_ISP_IQ_GetAfStatParam(0, &params) || params.nAfEnable > 1)
        return -1;
    return params.nAfEnable;
}

extern "C" int af24_disable() {
    if (touched || !valid() || AX_ISP_IQ_GetAfStatParam(0, &saved) || saved.nAfEnable != 1)
        return -1;
    auto request = saved;
    request.nAfEnable = 0;
    touched = true;
    return AX_ISP_IQ_SetAfStatParam(0, &request);
}

extern "C" int af24_restore() {
    if (!touched)
        return 0;
    const auto rc = AX_ISP_IQ_SetAfStatParam(0, &saved);
    if (af24_read() != saved.nAfEnable)
        return rc ? rc : -1;
    touched = false;
    return rc;
}
