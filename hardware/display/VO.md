# AX 视频输出适配

[settings_vo.cpp](settings_vo.cpp) 负责设置等界面程序的 640 × 480 图像提交和颜色转换。[camera_vo.cpp](camera_vo.cpp) 兼容传感器客户端，沿用 SDK 的图像处理流程，并且只回收本进程创建的私有池。[pineadesk.hpp](pineadesk.hpp) 实现两者共享的显示客户端，使用启动器传递的图像和通知描述符。

需要与目标机匹配的 AX 头文件。构建环境、原有输出与探针入口见 [surfaces.sh](../../desktop/PineaDesk/native/surfaces.sh)。旧的 native 路径只转发到本目录。项目无需保存设备头文件、硬件帧或私有库。如需制作旧版目录结构，参见 [桌面源码分层](../../desktop/PineaDesk/README.md)。

交叉编译仅能检查 ABI 和链接。传感器取流、显示时序及硬件交接仍需在获准的目标板上分别验证。具体边界见[相机接口说明](../../desktop/PineaDesk/docs/AX_CAMERA_NOTES.md)及[界面适配说明](../../desktop/PineaDesk/docs/SETTINGS_SURFACE.md)。
