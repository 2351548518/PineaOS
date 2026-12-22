// One process owns pipe zero only while the desktop companion holds its media lease.
// No register writes, manual exposure, changes to the IQ file, or global clocks.
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <cstring>
#include <ax_isp_api.h>

namespace {
static_assert(ISP_VERSION_MAJOR == 4 && ISP_VERSION_MINOR == 0 && ISP_VERSION_MINOR2 == 39);
AX_SNS_ATTR_T saved{};
bool active = false;

bool restore() {
    if (active) {
        if (AX_ISP_SetSnsAttr(0, &saved))
            return false;
        AX_SNS_ATTR_T check{};
        if (AX_ISP_GetSnsAttr(0, &check) || check.fFrameRate != saved.fFrameRate)
            return false;
        active = false;
    }
    return true;
}

PyObject *apply(PyObject *, PyObject *) {
    AX_ISP_VERSION_T version{};
    if (active || AX_ISP_GetVersion(&version) ||
        std::strncmp(version.szIspVersion, ISP_VERSION, sizeof(version.szIspVersion)) ||
        AX_ISP_GetSnsAttr(0, &saved) || saved.nWidth != 2560 || saved.nHeight != 1440 ||
        saved.fFrameRate != 30.f || saved.bTestPatternEnable)
        Py_RETURN_FALSE;
    auto request = saved;
    request.fFrameRate = 20.f;
    active = true;
    AX_SNS_ATTR_T check{};
    if (AX_ISP_SetSnsAttr(0, &request) || AX_ISP_GetSnsAttr(0, &check) || check.fFrameRate != 20.f ||
        check.nWidth != saved.nWidth || check.nHeight != saved.nHeight) {
        restore();
        Py_RETURN_FALSE;
    }
    Py_RETURN_TRUE;
}
PyObject *reset(PyObject *, PyObject *) {
    return PyBool_FromLong(restore());
}
PyMethodDef methods[] = {{"apply", apply, METH_NOARGS, nullptr},
                         {"reset", reset, METH_NOARGS, nullptr},
                         {nullptr, nullptr, 0, nullptr}};
PyModuleDef module = {PyModuleDef_HEAD_INIT, "_ambient_isp", nullptr, -1, methods};
} // namespace
PyMODINIT_FUNC PyInit__ambient_isp() {
    return PyModule_Create(&module);
}
