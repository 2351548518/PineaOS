#define ISP_TRIAL
// Only loaded by the OS04D10 worker after it has opened its own camera.
// Build against MaixCDK 2bfcbdb, maixcam2_msp. No register or persistent writes.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <cstring>
#include <ax_isp_api.h>

namespace {
static_assert(ISP_VERSION_MAJOR == 4 && ISP_VERSION_MINOR == 0 && ISP_VERSION_MINOR2 == 39);
struct Stats {
    AX_ISP_IQ_AE_STAT_PARAM_T ae;
    AX_ISP_IQ_AWB_STAT_PARAM_T wb;
    AX_SNS_ATTR_T sensor;
};
bool read_stats(Stats &s) {
    AX_ISP_VERSION_T ver{};
    return !AX_ISP_GetVersion(&ver) &&
           !std::strncmp(ver.szIspVersion, ISP_VERSION, sizeof(ver.szIspVersion)) &&
           !AX_ISP_GetSnsAttr(0, &s.sensor) && s.sensor.nWidth == 2560 && s.sensor.nHeight == 1440 &&
           !AX_ISP_IQ_GetAwbStatParam(0, &s.wb) && !AX_ISP_IQ_GetAeStatParam(0, &s.ae) &&
           s.wb.nEnable == 1 && s.ae.nEnable[0] == 1;
}
static Stats saved;
static unsigned active = 0;
bool restore() {
    if ((active & 1) && !AX_ISP_IQ_SetAwbStatParam(0, &saved.wb))
        active &= ~1u;
    if ((active & 2) && !AX_ISP_IQ_SetAeStatParam(0, &saved.ae))
        active &= ~2u;
#ifdef ISP_TRIAL
    if ((active & 4) && !AX_ISP_SetSnsAttr(0, &saved.sensor))
        active &= ~4u;
#endif
    return active == 0;
}
bool start(unsigned mask) {
    if (active || !read_stats(saved) || saved.sensor.fFrameRate != 30.f || saved.wb.nSkipNum ||
        saved.ae.nSkipNum)
        return false;
    auto s = saved;
#ifdef ISP_TRIAL
    if (mask >= 4) {
        s.sensor.fFrameRate = mask == 8 ? 20.f : mask == 16 ? 21.f : 22.f;
        active |= 4;
        if (AX_ISP_SetSnsAttr(0, &s.sensor))
            return false;
    }
#endif
    if (mask & 1) {
        s.wb.nSkipNum = 1;
        active |= 1;
        if (AX_ISP_IQ_SetAwbStatParam(0, &s.wb))
            return false;
    }
    if (mask & 2) {
        s.ae.nSkipNum = 1;
        active |= 2;
        if (AX_ISP_IQ_SetAeStatParam(0, &s.ae))
            return false;
    }
    Stats check{};
    return read_stats(check) && check.ae.nSkipNum == s.ae.nSkipNum &&
           check.wb.nSkipNum == s.wb.nSkipNum && check.sensor.fFrameRate == s.sensor.fFrameRate;
}
PyObject *apply(PyObject *, PyObject *args) {
    unsigned mask = 3;
#ifdef ISP_TRIAL
    if (!PyArg_ParseTuple(args, "I", &mask))
        return nullptr;
    if (mask > 7 && mask != 8 && mask != 16)
        return PyErr_Format(PyExc_ValueError, "policy");
#else
    if (!PyArg_ParseTuple(args, ""))
        return nullptr;
#endif
    if (active)
        Py_RETURN_FALSE;
    if (start(mask))
        Py_RETURN_TRUE;
    restore();
    Py_RETURN_FALSE;
}
PyObject *reset(PyObject *, PyObject *) {
    return PyBool_FromLong(restore());
}
PyMethodDef methods[] = {{"apply", apply, METH_VARARGS, nullptr},
                         {"reset", reset, METH_NOARGS, nullptr},
                         {nullptr, nullptr, 0, nullptr}};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_ambient_isp", nullptr, -1, methods};
} // namespace
PyMODINIT_FUNC PyInit__ambient_isp() {
    return PyModule_Create(&module);
}
