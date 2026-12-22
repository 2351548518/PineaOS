# AX630C 驱动节点核对

[probe.cpp](probe.cpp) 是按需运行的 C++17 工具。它通过文件系统元数据检查 16 个固定的公共节点。不会打开节点读取内容、枚举设备名、加载内核模块、改动系统或发起网络请求。

| 覆盖 | 节点来源 |
| --- | --- |
| 显示、触控、图层及背光 | [窗口输出](../../desktop/PineaDesk/window/window_surface.cpp)、[触控](../../desktop/PineaDesk/app/native_input.py)、[图层](../../desktop/PineaDesk/app/native_return.py)、[亮度](../../frameworks/PineaSDK/app/sdk_controls.py) |
| MIPI、NPU、声卡、Wi-Fi、蓝牙 | [Agent 设备上下文](../../agent/MiniCPM_Go/native/agent/context/environment.hpp) |
| ISP、NPU 时钟、串口 | [本地感知](../../agent/MiniCPM_Go/app/ambient/ambient_sensor.py)、[设置](../../apps/settings/src/settings.rs)、[热成像串口](../../apps/thermal160_camera/app/sensor_adapter.py) |
| 电池、温度、CPU 时钟 | [电源与传感器](../../hardware/ax630c/power.rs) |

## 主机离线测试

从仓库根执行。自测只调用模拟函数，脚本另用临时目录验证探针，支持任意已编译的主机可执行文件路径。

```sh
c++ -std=c++17 -Os system/drivers/probe.cpp -o /tmp/pinea-drivers
/tmp/pinea-drivers --self-test
python -IB system/drivers/test_probe.py /tmp/pinea-drivers
/tmp/pinea-drivers --root /path/to/local-fixture
```

模拟路径需为独立的本地目录。把模拟节点放在该目录下，例如 dev/fb0。缺少目录时立即退出，不回退到主机设备。使用普通测试目录，路径中不要有符号链接或挂载的设备目录。

## 开发板只读核对

在 Linux ARM64 上运行对应架构的可执行文件。可在板端使用上述编译命令，也可以在主机用 aarch64-linux-gnu-g++ 交叉编译后单独复制。无需开机服务或管理员权限。

```sh
/tmp/pinea-drivers
```

输出每个节点的名称、状态和公开路径。present 仅代表调用进程可以看到节点。missing 可能来自硬件选配、驱动状态或进程隔离。unknown 表示权限受限等情形，无法可靠判断。节点存在不代表硬件可操作、网络可用或应用已取得设备授权。

有选配外设缺失时默认退出码仍为 0。希望比对完整清单可加 --strict，缺项退出 1。无法确定或参数错误时退出 2。
